import csv
from collections.abc import Iterable
from dataclasses import asdict, dataclass, fields
from pathlib import Path


@dataclass(frozen=True)
class Flag:
    station_id: str
    channel: str
    start_utc: str
    end_utc: str
    issue: str
    action: str
    note: str

    def __post_init__(self) -> None:
        if self.action not in {"correct", "exclude", "keep"}:
            raise ValueError(f"Unknown action: {self.action}")


def write_flags(path: Path, flags: Iterable[Flag]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=[f.name for f in fields(Flag)])
        writer.writeheader()
        writer.writerows(asdict(flag) for flag in flags)
