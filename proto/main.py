from psychopy import core
from display import SpellerDisplay, make_window
from grid import active_lines, create_lines, repetitions, show_predictions
from log import EventLog


def main() -> None:
    log = EventLog()
    window = make_window(fullscreen=False)
    refresh_hz = window.getActualFrameRate(nIdentical=15) or 60.0
    speller_display = SpellerDisplay(
        window=window,
        log=log,
        refresh_rate_hz=float(refresh_hz),
        clock=core.getTime,
    )

    shown = show_predictions([("hello", 0.95), ("help", 0.02), ("heater", 0.02), ("hey", 0.01)])
    speller_display.set_state(target="hello", typed="he", shown=shown)

    lines = active_lines(create_lines(), shown)

    try:
        speller_display.cue(cell="TOP", selection=0)
        for rep_num, block in enumerate(repetitions(lines, max_repetitions=3), start=1):
            speller_display.flash_repetition(block, selection=0, repetition=rep_num)
        speller_display.display_feedback(selection=0, selected_cell="TOP")
    finally:
        if not getattr(window, "_closed", False):
            speller_display.close()
        log.save("logs/event_log.csv")


if __name__ == "__main__":
    main()
