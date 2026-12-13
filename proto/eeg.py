import time
import joblib
from pylsl import local_clock, StreamInlet, proc_clocksync, proc_dejitter, resolve_byprop, StreamInfo, StreamOutlet
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, NamedTuple

import numpy as np
from numpy.typing import NDArray
from scipy.signal import butter, sosfilt, sosfilt_zi

from sklearn.discriminant_analysis import LinearDiscriminantAnalysis
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer
from sklearn.base import clone
from sklearn.model_selection import GroupKFold, cross_val_predict

import settings 


class EEGBlock(NamedTuple):
    data: NDArray[np.float64]
    timestamps: NDArray[np.float64]

    @classmethod
    def empty(chunk, number_of_channels: int):
        return chunk(np.empty((number_of_channels, 0)), np.empty(0)) # create empty EEG array, empty timestamp array


@dataclass(frozen=True, slots=True)
class EpochSpec:
    time_min: float = settings.EPOCH_TMIN
    time_max: float = settings.EPOCH_TMAX
    output_sampling_frequency: int = settings.EPOCH_FS

    @property
    def duration(self) -> float:
        return self.time_max - self.time_min


@dataclass(frozen=True, slots=True)
class FlashRecord:
    time: float
    selection: int = -1
    code: int = -1
    extra: dict = field(default_factory=dict) # each instance has own dict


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
        
        if data.shape[1] != timestamps.shape[0]:
            raise ValueError("Data and timestamps must have same number of samples")

        self.data, self.timestamps, self.sampling_frequency = data, timestamps, sampling_frequency
        self.block = max(1, int(sampling_frequency * block_duration_s)) # how many samples in each block
        self.playback_speed, self.pos, self.finished = playback_speed, 0, False
        self.channel_names = channel_names or [f"ch{i}" for i in range(data.shape[0])]


    def read(self) -> EEGBlock:
        """Returns next block of EEG dara, advances current position in recorded data. with playback speed of 0, fastest replay"""
        if self.pos >= self.data.shape[1]:
            self.finished = True
            return EEGBlock.empty(self.data.shape[0])

        if self.playback_speed:
            time.sleep(self.block/self.sampling_frequency/self.playback_speed)

        end = self.pos + self.chunk
        out = EEGBlock(self.data[:, self.pos:end], self.timestamps[self.pos:end])
        self.pos = end
        return out


class MarkerOutlet:
    "Sends stimulus markers through LSL"
    def __init__(self, name: str = "P300Markers") -> None:
        self.outlet = StreamOutlet(StreamInfo(name, "Markers", 1, 0, "int32", "BCI Speller"))

    def push(self, code: int) -> None:
        self.outlet.push_sample([(code)])


class StreamFilter:
    """Removes frequencies outside of frequency bands defined"""

    def __init__(self, sampling_frequency: float, number_of_channels: int, band: tuple[float, float] = settings.BAND_HZ, order: int = 4) -> None:
        self.sos = butter(order, band, btype="bandpass", fs=sampling_frequency, output="sos") # second order section
        self.zi = np.stack([sosfilt_zi(self.sos)] * number_of_channels, axis = 1) # intial filter conditions, (sections, ch, 2)
        self.primed = False # filter data block received state


    def __call__(self, data: NDArray[np.float64]) -> NDArray[np.float64]:
        if data.shape[1] == 0:
            return data
        if not self.primed:
            self.zi = self.zi * data[:, 0][None, : None]
            self.primed = True
        out, self.zi = sosfilt(self.sos, data, axis=1, zi=self.zi)
        return out


@dataclass
class EEGBuffer:
    number_of_channels: int
    sampling_frequency: float
    seconds: float = 120.0
    data: NDArray[np.float64] = field(init=False, repr=False)
    timestamp: NDArray[np.float64] = field(init=False, repr=False)


    def __post_init__(self) -> None:
        self.data = np.empty((self.number_of_channels, 0))
        self.timestamp = np.empty(0)


    @property
    def cap(self) -> int: # max number of samples buffer can store
        return int(self.seconds * self.sampling_frequency)


    def append(self, data:NDArray[np.float64], timestamp: NDArray[np.float64]) -> None:
        """Adds newly received EEG data to existing buffer"""
        if timestamp.size: 
            self.data = np.concatenate([self.data, data], axis=1)[:, -self.cap:]
            self.timestamp = np.concatenate([self.timestamp, timestamp])[-self.cap:]


DEFAULT_SPEC = EpochSpec()


def extract_epoch(
    buffer: EEGBuffer, 
    event_time: float, 
    epoch_spec: EpochSpec = DEFAULT_SPEC
    ) -> NDArray[np.float64]:


    # chech whether EEG data available
    if (
        buffer.timestamp.size == 0 # is empty
        or buffer.timestamp[-1] < event_time + epoch_spec.time_max # recording reached end of epoch
        or buffer.timestamp[0] > event_time + epoch_spec.time_min # beginning of epoch missing from buffer
    ): 
        return None


    initial_sample_index = int(np.searchsorted(buffer.timestamp, event_time + epoch_spec.time_min)) # find index of >= epoch start time
    number_of_samples = int(round(epoch_spec.duration * buffer.sampling_frequency))

    if initial_sample_index + number_of_samples > buffer.data.shape[1]: # check if enough samples
        return None

    # check for missing samples
    if number_of_samples > 1 and np.diff(buffer.timestamp[initial_sample_index: initial_sample_index + number_of_samples].max() > 2.0) / buffer.sampling_frequency:
        return None

    downsampling_step = max(1, int(round(buffer.sampling_frequency/epoch_spec.output_sampling_frequency)))
    epoch = buffer.data[:, initial_sample_index:initial_sample_index + number_of_samples:downsampling_step] # extract EEG epoch
    return epoch - epoch.mean(axis=1, keepdims=True) # TODO full resample? 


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
        latest = self.buffer.timestamp[-1] if self.buffer.timestamp.size else - np.inf # most recent EEG timestamp

        for record in self.pending:
            data = extract_epoch(self.buffer, record.time, self.spec)

            if data is not None:
                ready.append(Epoch(record, data))
            elif latest > record.time + self.spec.tmax + self.missing_wait_duration_s: # gap
                self.dropped.append(record)
            else:
                still.append(record)
        self.pending = still
        return ready


def _flatten(X: NDArray[np.float64]) -> NDArray[np.float64]:
    """converts EEG epoch collection (epochs, channels, time) to (epoch, total samples) via concatenation of last 2 dimensions"""
    return X.reshape(len(X), -1)


class P300Classifier:
    pass