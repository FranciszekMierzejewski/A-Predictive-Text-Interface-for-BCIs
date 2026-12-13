import csv
from pathlib import Path


def cell(value):
    if isinstance(value, (tuple, list, set)):
        return ";".join(map(str, value))
    return value


class EventLog:
    def __init__(self):
        self.rows: list[dict] = [] # store all recorded events

    def add(self, kind:str, **info) -> dict:
        row = {"kind" : kind, **info}
        self.rows.append(row)
        return row

    def save(self, path: str | Path):
        """Take all recorded rows, save to CSV file"""
        if not self.rows:
            return
        
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        keys = sorted({key for row in self.rows for key in row} - {"kind"}) # find every unique key

        try:
            with open(path, "w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=["kind", *keys], restval = "")
                writer.writeheader()
                writer.writerows({key: cell(value) for key, value in row.items()} for row in self.rows)
        except (OSError, csv.Error) as e:
            raise RuntimeError(f"Failed to save log to {path}: {e}") from e
