import time
from typing import Callable
from psychopy import core, event, visual

import settings 
from grid import GRID, PREDICTION_CELLS, Line
from log import EventLog


def make_window(fullscreen: bool = settings.FULLSCREEN):
    return visual.Window(size=(1500, 750), fullscr=fullscreen, color=(-1, -1, -1), units = "height", allowGUI=False) #colorSpace


def to_frames(duration_ms: float, refresh_rate_hz: float) -> int:
    """Convert duration to number of display frames"""
    return max(1, round(duration_ms / 1000 * refresh_rate_hz))


class SpellerDisplay:
    def __init__(self, window, log, refresh_rate_hz: float, markers=None, clock: Callable[[], float] = time.monotonic):
        self.window, self.log, self.markers, self.clock = window, log, markers, clock
        self.refresh_rate_hz = refresh_rate_hz or 60.0

        self.flash_frames = to_frames(settings.FLASH_MS, refresh_rate_hz)
        self.isi_frames = to_frames(settings.ISI_MS, refresh_rate_hz)
        self.cue_frames = to_frames(settings.CUE_MS, refresh_rate_hz)
        self.feedback_frames = to_frames(settings.FEEDBACK_MS, refresh_rate_hz)

        window.recordFrameIntervals = True

        first_col_x = (0 - (len(GRID[0]) - 1) / 2) * settings.DX
        left_x = first_col_x + (1.5 * settings.DX)

        self.cells = self.build_cells()
        self.target = visual.TextStim(window, text="", pos=(left_x, settings.TARGET_Y), height=0.035, color="white")
        self.result = visual.TextStim(window, text="", pos=(left_x, settings.TYPED_Y), height=0.035, color="white")

        log.add(
            "timing",
            refresh_rate_hz=self.refresh_rate_hz,
            flash_frames=self.flash_frames,
            isi_frames=self.isi_frames,
            flash_ms_effective=self.flash_frames * 1000 / self.refresh_rate_hz,
            soa_ms_effective=(self.flash_frames + self.isi_frames) * 1000 / self.refresh_rate_hz
        )

    
    def build_cells(self) -> dict[str, visual.TextStim]:
        number_of_rows, number_of_cols = len(GRID), len(GRID[0])
        cells = {}

        for row_number, row in enumerate(GRID):
            for col_number, name in enumerate(row):
                if not name:
                    continue

                x = (col_number - (number_of_cols - 1)/2) * settings.DX
                y = settings.GRID_Y - (row_number - (number_of_rows - 1)/2) * settings.DY

                is_word = name in PREDICTION_CELLS
                cells[name] = visual.TextStim(
                    self.window, 
                    text="" if is_word else name, 
                    pos = (x,y), 
                    color=settings.DEFAULT_COLOUR, 
                    height=settings.WORD_HEIGHT if is_word else settings.CHAR_HEIGHT,
                    wrapWidth = settings.DX * 0.95
                )

        return cells


    def set_state(self, target: str, typed: str, shown: dict[str, str]):
        self.target.text = f"Target: {target}"
        self.result.text = f"Typed: {typed}_"

        for name in PREDICTION_CELLS:
            self.cells[name].text = shown.get(name, "")


    def draw(self, cued: str = "", flashed=()):
        for name, stimulus in self.cells.items():
            if name in flashed:
                stimulus.color = settings.FLASH_COLOUR
            elif name == cued:
                stimulus.color = settings.CUE_COLOUR
            else:
                stimulus.color = settings.DEFAULT_COLOUR

            stimulus.draw()

        self.target.draw()
        self.result.draw()


    def record_event(self, code: int, kind: str, selection: int, **info) -> dict:
        """Handles experiment event"""
        current_time = self.clock()

        if self.markers is not None:
            self.markers.push(code)

        return self.log.add(kind, time=current_time, code=code, frame=getattr(self.window, "frameN", None), selection=selection, **info)

    
    def record_onset(self, records: list, line: Line, selection: int, repetition_number, pos: int):
        records.append(self.record_event(line.code, "flash", selection, label=line.label, cells=line.names, repetition_number=repetition_number, pos=pos))


    def abort(self):
        if event.getKeys(["escape"]):
            self.close()
            core.quit()


    def cue(self, cell: str, selection: int):
        for frame in range(self.cue_frames):
            self.draw(cued=cell)

            if frame == 0: # schedules func to execute after next screen flip
                self.window.callOnFlip(self.record_event, settings.EVENT_CUE, "cue", selection, cell=cell)

            self.window.flip()


    def flash_repetition(self, block: list[Line], selection: int, repetition: int) -> list[dict]:
        """Flash every group in a block, one record per flash"""

        records: list[dict] = []

        for pos, line in enumerate(block):
            flashed = set(line.names)

            for frame in range(self.flash_frames + self.isi_frames):
                self.draw(flashed=flashed if frame < self.flash_frames else ())

                if frame == 0:
                    self.window.callOnFlip(self.record_onset, records, line, selection, repetition, pos)

                self.window.flip()
                self.abort() # verify at each flash
        return records


    def display_feedback(self, selection: int, **info):
        for frame in range(self.feedback_frames):
            self.draw()

            if frame == 0:
                self.window.callOnFlip(self.record_event, settings.EVENT_FEEDBACK, "feedback", selection, **info)

            self.window.flip()


    def close(self):
        self.log.add("frames", dropped=getattr(self.window, "number of dropped frames", None))
        self.window.close()






