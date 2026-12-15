from display import SpellerDisplay, make_window
from grid import apply_cell, show_predictions
from log import EventLog


def main() -> None:
    log = EventLog()
    window = make_window(fullscreen=False)
    refresh_hz = window.getActualFrameRate(nIdentical=15) or 60.0
    speller_display = SpellerDisplay(window=window, log=log, refresh_rate_hz=float(refresh_hz))

    shown = show_predictions([("hello", 0.97), ("help", 0.40), ("home", 0.20)])
    #typed, _ = apply_cell("hel", "TOP", shown)
    #speller_display.set_state(target="hello", typed=typed, shown=shown)

    speller_display.set_state(target="hello", typed="hel", shown=shown)

    try:
        while True:
            speller_display.draw()
            window.flip()
            speller_display.abort()
    finally:
        if not getattr(window, "_closed", False):
            speller_display.close()
        log.save("logs/grid_preview.csv")


if __name__ == "__main__":
    main()

