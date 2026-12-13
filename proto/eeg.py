import time
import joblib
from pylsl import local_clock, StreamInlet, proc_clocksync, proc_dejitter, resolve_byprop, StreamInfo, StreamOutlet
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, NamedTuple

import numpy as np
from numpy.typing import NDArray
from scipy.signal import butter, sosfilt, sosfilt_zi, resample_poly

from sklearn.discriminant_analysis import LinearDiscriminantAnalysis
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer
from sklearn.base import clone
from sklearn.model_selection import GroupKFold, cross_val_predict
from sklearn.metrics import roc_auc_score
from pyriemann.spatialfilters import Xdawn

import settings 


class EEGBlock(NamedTuple):
    data: NDArray[np.float64]
    timestamps: NDArray[np.float64]

    @classmethod
    def empty(cls, number_of_channels: int):
        return cls(np.empty((number_of_channels, 0)), np.empty(0)) # create empty EEG array, empty timestamp array


@dataclass(frozen=True, slots=True)
class EpochSpec:
    time_min: float = settings.EPOCH_TMIN
    time_max: float = settings.EPOCH_TMAX
    output_sampling_frequency: int = settings.EPOCH_FS

    def __post_init__(self) -> None:
        if self.time_max <= self.time_min:
            raise ValueError("Maximum time has to be greater than minimum time")
        if self.output_sampling_frequency <= 0:
            raise ValueError("Output sampling frequrncy must be positive")

        
    @property
    def duration(self) -> float:
        return self.time_max - self.time_min


@dataclass(frozen=True, slots=True)
class FlashRecord:
    time: float
    selection: int = -1
    code: int = -1
    extra: dict = field(default_factory=dict) # each instance has own dict

    @classmethod
    def from_row(cls, row:dict): # TODO display.py
        extra = {k: v for k, v in row.items() if k not in ("kind", "t", "code", "selection")}
        return cls(time=row["time"], selection=row["selection"], code=row["code"], extra=extra)

@dataclass(frozen=True,slots=True)
class Epoch:
    flash: FlashRecord
    data: NDArray[np.float64] # (channels, time)


@dataclass(frozen=True, slots=True)
class ScoreStats:
    mean_a: float # average score for target flashes
    std_a: float # spread of target scores
    mean_n: float # average score for non-target flashes
    std_n: float # spread of non-target scores
    auc: float = float("nan") # out of fold


# Protocol defines an interface based on object structure 
class EEGSource(Protocol):
    sampling_frequency: float
    channel_names: list[str]

    def read(self) -> EEGBlock:
        """Return an EEGBlock, empty array if no new"""


def lsl_clock() -> float:
    return local_clock()


class LSLEEGSource:
    """Live headset through lab streaming layer"""

    def __init__(self, timeout: float = 5.0) -> None:
        streams = resolve_byprop("type", "EEG", timeout=timeout) # searches for LSL EEG stream for 5s

        if not streams:
            raise ConnectionError("No LSL EEG stream found")

        self.inlet = StreamInlet(streams[0], max_buflen=60, processing_flags=proc_clocksync | proc_dejitter) 
        # LSL connection that receives data,l corrects timestamps using clock synchronisation and reduces timing irregularities

        info = self.inlet.info()
        self.sampling_frequency = float(info.nominal_srate())

        if self.sampling_frequency <= 0:
            raise ValueError("LSL Stream did not declare sampling rate")

        self.number_of_channels = info.channel_count()
        self.channel_names = self._labels(info)


    def _labels(self, info) -> list[str]:
        """if channel names not available, create generic"""
        labels = []
        channel = info.desc().child("channels").child("channel")

        for _ in range(self.number_of_channels):
            labels.append(channel.child_value("label"))
            channel = channel.next_sibling()

        return labels if all(labels) else [f"ch{i}" for i in range(self.number_of_channels)]


    def read(self) -> EEGBlock:
        samples, timestamps = self.inlet.pull_chunk(timeout=0.05, max_samples=int(self.sampling_frequency))

        if not timestamps:
            return EEGBlock.empty(self.number_of_channels)

        data = np.asarray(samples, dtype=np.float64).T
        stamps = np.asarray(timestamps, dtype=np.float64)

        if data.shape != (self.number_of_channels, stamps.size):
            raise ValueError("LSL data and timestamps have inconsistent dimensions")

        return EEGBlock(np.asarray(samples, dtype=np.float64).T, np.asarray(timestamps, dtype=np.float64))


class ArraySource:
    "Replay recorded arrays through interface"

    def __init__(
            self, 
            data: NDArray[np.float64], 
            timestamps: NDArray[np.float64], 
            sampling_frequency: float, 
            block_duration_s: float = 0.25, 
            playback_speed: float = 0.0, 
            channel_names: list[str] = None
        ) -> None:

        data = np.asarray(data, dtype=np.float64)
        timestamps = np.asarray(timestamps, dtype=np.float64)

        if data.ndim != 2:
            raise ValueError("Data must have shape (channels, samples)")
        if timestamps.ndim != 1 or data.shape[1] != timestamps.size:
            raise ValueError("Data and timestamps must have the same sample count")
        if sampling_frequency <= 0 or block_duration_s <= 0:
            raise ValueError("Sampling frequency and block duration must be positive")
        if playback_speed < 0:
            raise ValueError("Playback speed cannot be negative")
        if not np.all(np.isfinite(data)) or not np.all(np.isfinite(timestamps)):
            raise ValueError("Data and timestamps must be finite")
        if timestamps.size > 1 and np.any(np.diff(timestamps) <= 0):
            raise ValueError("Timestamps must be strictly increasing")

        self.data, self.timestamps, self.sampling_frequency = data, timestamps, sampling_frequency
        self.block = max(1, int(sampling_frequency * block_duration_s)) # how many samples in each block
        self.playback_speed, self.pos, self.finished = playback_speed, 0, False
        self.channel_names = channel_names or [f"ch{i}" for i in range(data.shape[0])]

        if len(self.channel_names) != data.shape[0]:
            raise ValueError("channel_names var must contain one name per channel")


    def read(self) -> EEGBlock:
        """Returns next block of EEG dara, advances current position in recorded data. with playback speed of 0, fastest replay"""
        if self.pos >= self.data.shape[1]:
            self.finished = True
            return EEGBlock.empty(self.data.shape[0])

        if self.playback_speed:
            time.sleep(self.block/self.sampling_frequency/self.playback_speed)

        end = self.pos + self.block
        out = EEGBlock(self.data[:, self.pos:end], self.timestamps[self.pos:end])
        self.pos = end
        return out


class MarkerOutlet:
    "Sends stimulus markers through LSL"
    def __init__(self, name: str = "P300Markers") -> None:
        self.outlet = StreamOutlet(StreamInfo(name, "Markers", 1, 0, "int32", "BCI Speller"))

    def push(self, code: int) -> None:
        self.outlet.push_sample([int(code)])


class StreamFilter:
    """Removes frequencies outside of frequency bands defined"""

    def __init__(self, sampling_frequency: float, number_of_channels: int, band: tuple[float, float] = settings.BAND_HZ, order: int = 4) -> None:
        if sampling_frequency <= 0 or number_of_channels <= 0:
            raise ValueError("Sampling frequency and number of channels must be positive")
        if not (0 < band[0] < band[1] < sampling_frequency/2):
            raise ValueError("Band must be between 0 Hz and Nyquist frequency") # highest freq captured without distortion
        if order < 1:
            raise ValueError("Filter order must be at least 1")
        
        
        self.sos = butter(order, band, btype="bandpass", fs=sampling_frequency, output="sos") # second order section
        self.zi = np.stack([sosfilt_zi(self.sos)] * number_of_channels, axis = 1) # intial filter conditions, (sections, ch, 2)
        self.primed = False # filter data block received state
        self.number_of_channels = number_of_channels


    def __call__(self, data: NDArray[np.float64]) -> NDArray[np.float64]:
        if data.shape[1] == 0:
            return data
        if not self.primed:
            self.zi = self.zi * data[:, 0][None, :, None]
            self.primed = True
        out, self.zi = sosfilt(self.sos, data, axis=1, zi=self.zi)
        return out


@dataclass
class EEGBuffer:
    number_of_channels: int
    sampling_frequency: float
    seconds: float = 120.0
    data: NDArray[np.float64] = field(init=False, repr=False)
    timestamps: NDArray[np.float64] = field(init=False, repr=False)
    dropped_samples: int = field(default=0, init=False)


    def __post_init__(self) -> None:
        if self.number_of_channels <= 0 or self.sampling_frequency <= 0 or self.seconds <= 0:
            raise ValueError("number of channels, sampling frequency, and seconds must be positive")

        self.data = np.empty((self.number_of_channels, 0), dtype=np.float64)
        self.timestamps = np.empty(0, dtype=np.float64)


    @property
    def cap(self) -> int: # max number of samples buffer can store
        return int(self.seconds * self.sampling_frequency)


    def append(self, data:NDArray[np.float64], timestamps: NDArray[np.float64]) -> None:
        """Adds newly received EEG data to existing buffer"""

        data = np.asarray(data, dtype=np.float64)
        timestamps = np.asarray(timestamps, dtype=np.float64)

        if data.ndim != 2 or data.shape[0] != self.number_of_channels:
            raise ValueError("Data must have shape (number of channels, samples)")
        if timestamps.ndim != 1 or data.shape[1] != timestamps.size:
            raise ValueError("Data and timestamps must have matching sample counts")
        if not np.all(np.isfinite(data)) or not np.all(np.isfinite(timestamps)):
            raise ValueError("Data and timestamps must be finite")
        if timestamps.size == 0:
            return
        if timestamps.size > 1 and np.any(np.diff(timestamps) <= 0):
            raise ValueError("Timestamps within a block must increase")
        if self.timestamps.size:
            newer = timestamps > self.timestamps[-1]
            self.dropped_samples += int((~newer).sum())
            data, timestamps = data[:, newer], timestamps[newer] 

            if timestamps.size == 0:
                return     

        self.data = np.concatenate([self.data, data], axis=1)[:, -self.cap:]
        self.timestamps = np.concatenate([self.timestamps, timestamps])[-self.cap:]


DEFAULT_SPEC = EpochSpec()


def extract_epoch(
    buffer: EEGBuffer, 
    event_time: float, 
    epoch_spec: EpochSpec = DEFAULT_SPEC
    ) -> NDArray[np.float64]:


    if buffer.timestamps.size == 0:
        return None

    start_time = event_time + epoch_spec.time_min
    end_time = event_time + epoch_spec.time_max

    if buffer.timestamps[0] > start_time + 1.0 / buffer.sampling_frequency:
        return None
    
    initial_sample_index = int(np.searchsorted(buffer.timestamps, start_time)) # find index of >= epoch start time
    number_of_samples = int(round(epoch_spec.duration * buffer.sampling_frequency))
    final_sample_index = initial_sample_index + number_of_samples

    if final_sample_index > buffer.timestamps.size: # check if enough samples
        return None

    epoch_timestamps = buffer.timestamps[initial_sample_index:final_sample_index]
    epoch = buffer.data[:, initial_sample_index:final_sample_index]

    if epoch.shape[1] != number_of_samples:
        return None

    if number_of_samples > 1:
        max_gap = 2.0 / buffer.sampling_frequency

        if np.max(np.diff(epoch_timestamps)) > max_gap:
            return None

    # reject epochs with sampled time range too far from requested range
    tolerance = 1.5 / buffer.sampling_frequency

    if epoch_timestamps[0] > start_time + tolerance:
        return None
    if epoch_timestamps[-1] < end_time - 1.5 / buffer.sampling_frequency:
        return None

    # remove each channel mean
    epoch = epoch - epoch.mean(axis=1, keepdims=True)

    # resample with polyphase anti-aliasing filter, i.e. if headsets sample at different frequencies, make consistent

    input_sampling_frequency = int(round(buffer.sampling_frequency))
    output_sampling_frequency = int(epoch_spec.output_sampling_frequency)

    common_divisor = np.gcd(input_sampling_frequency, output_sampling_frequency)

    up = output_sampling_frequency // common_divisor
    down = input_sampling_frequency // common_divisor

    epoch = resample_poly(epoch, up=up, down=down, axis=1) # resample along time axis

    return np.asarray(epoch, dtype=np.float64)


class EpochCollector:
    """Holds flash records until EEG covering relevant epoch comes"""

    def __init__(self, buffer:EEGBuffer, spec: EpochSpec = DEFAULT_SPEC, missing_wait_duration_s: float = 2.0) -> None:
        self.buffer, self.spec, self.missing_wait_duration_s = buffer, spec, missing_wait_duration_s
        self.pending: list[FlashRecord] = [] 
        self.dropped: list[FlashRecord] = [] # could not be processed


    def add_flashes(self, records: list[FlashRecord]) -> None:
        """Add visual flash record to waiting list"""
        self.pending.extend(records)


    def poll(self) -> list[Epoch]:
        """Verify if enough EEG data has arrived to extract each pending epoch"""
        ready, still = [], [] # extracted, waiting
        latest = self.buffer.timestamps[-1] if self.buffer.timestamps.size else - np.inf # most recent EEG timestamp

        for record in self.pending:
            data = extract_epoch(self.buffer, record.time, self.spec)

            if data is not None:
                ready.append(Epoch(record, data))
            elif latest > record.time + self.spec.time_max + self.missing_wait_duration_s: # gap
                self.dropped.append(record)
            else:
                still.append(record)
        self.pending = still
        return ready


def _flatten(X: NDArray[np.float64]) -> NDArray[np.float64]:
    """converts EEG epoch collection (epochs, channels, time) to (epoch, total samples) via concatenation of last 2 dimensions"""
    return X.reshape(len(X), -1)


class P300Classifier:
    """Flattened epochs -> shrinkage LDA, optionally preceded by xDAWN."""

    def __init__(self, use_xdawn: bool = False, nfilter: int = 4) -> None:
        steps = []
        if use_xdawn:
            steps.append(Xdawn(nfilter=nfilter, classes=[1]))
        steps += [FunctionTransformer(_flatten),
                  LinearDiscriminantAnalysis(solver="lsqr", shrinkage="auto")]
        self.model = make_pipeline(*steps)
        self.stats: ScoreStats | None = None

    def fit(self, X, y, groups) -> "P300Classifier":
        n_splits = min(5, len(np.unique(groups)))
        if n_splits < 2:
            raise ValueError("Need at least 2 selections to cross-validate")
        oof = cross_val_predict(clone(self.model), X, y, groups=groups,
                                cv=GroupKFold(n_splits=n_splits), method="decision_function")
        self.model.fit(X, y)
        a, n = oof[y == 1], oof[y == 0]
        self.stats = ScoreStats(float(a.mean()), float(a.std() + 1e-9),
                                float(n.mean()), float(n.std() + 1e-9),
                                float(roc_auc_score(y, oof)))
        return self

    def scores(self, X):
        return self.model.decision_function(X)

    def save(self, path: str | Path) -> None:
        joblib.dump({"model": self.model, "stats": self.stats}, path)

    @classmethod
    def load(cls, path: str | Path) -> "P300Classifier":
        blob = joblib.load(path)
        obj = cls.__new__(cls)
        obj.model, obj.stats = blob["model"], blob["stats"]
        return obj