"""Read the pack in source order. Row numbers are one-based file line numbers."""
import csv
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class WeatherRow:
    line: int
    logger_time: datetime
    raw: dict[str, str]


    @property
    def effective_time(self) -> datetime:
        """Before time-integrity checks, use the recorded logger time."""
        return self.logger_time


@dataclass(frozen=True)
class Observation:
    source: WeatherRow
    effective_time: datetime
    conflicting_time: bool

    @property
    def raw(self) -> dict[str, str]:
        return self.source.raw


@dataclass(frozen=True)
class GPSRow:
    line: int
    logger_time: datetime
    sentence: str

    @property
    def fields(self) -> tuple[str, ...]:
        return tuple(self.sentence.partition("*")[0].split(","))

    @property
    def checksum_valid(self) -> bool | None:
        """None denotes an absent checksum. False denotes a malformed or wrong one."""
        body, marker, checksum = self.sentence.partition("*")
        if not marker:
            return None
        if not body.startswith("$") or not body.isascii() or not re.fullmatch("[0-9A-Fa-f]{2}", checksum):
            return False
        value = 0
        for char in body[1:]:
            value ^= ord(char)
        return value == int(checksum, 16)

    @property
    def fix_quality(self) -> int | None:
        fields = self.fields
        if len(fields) > 6 and fields[0] == "$GPGGA" and fields[6].isascii() and fields[6].isdigit():
            return int(fields[6])
        return None

    @property
    def position(self) -> tuple[float, float] | None:
        """Signed decimal degrees from a valid fix; checksum status is independent."""
        fields = self.fields
        if fields[0] == "$GPRMC" and len(fields) >= 7 and fields[2] == "A":
            coords = fields[3:7]
        elif self.fix_quality:
            coords = fields[2:6]
        else:
            return None
        result = []
        for raw, hemisphere, width, directions, limit in (
            (*coords[:2], 2, "NS", 90), (*coords[2:], 3, "EW", 180)
        ):
            if hemisphere not in tuple(directions) or not re.fullmatch(rf"[0-9]{{{width + 2}}}(?:\.[0-9]+)?", raw):
                return None
            minutes = float(raw[width:])
            value = int(raw[:width]) + minutes / 60
            if minutes >= 60 or value > limit:
                return None
            result.append(-value if hemisphere in ("S", "W") else value)
        return result[0], result[1]

    @property
    def receiver_utc(self) -> datetime | None:
        fields = self.fields
        if len(fields) <= 9 or fields[0] != "$GPRMC" or fields[2] != "A":
            return None
        time, _, fraction = fields[1].partition(".")
        if not re.fullmatch(r"[0-9]{6}(?:\.[0-9]+)?", fields[1]) or not re.fullmatch(r"[0-9]{6}", fields[9]):
            return None
        try:
            return datetime.strptime(fields[9] + time, "%d%m%y%H%M%S").replace(
                microsecond=int((fraction + "000000")[:6])
            )
        except ValueError:
            return None


@dataclass
class Station:
    metadata: dict[str, str]
    weather: list[WeatherRow]
    gps: list[GPSRow]


@dataclass
class Pack:
    stations: list[Station]
    maintenance: str


def read_weather(path: Path) -> list[WeatherRow]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return [
            WeatherRow(line, datetime.fromisoformat(row["timestamp_utc"]), row)
            for line, row in enumerate(csv.DictReader(stream), start=2)
        ]


def read_gps(path: Path) -> list[GPSRow]:
    rows = []
    with path.open(encoding="utf-8-sig") as stream:
        for line, record in enumerate(stream, start=1):
            stamp, sentence = record.rstrip("\r\n").split(",", 1)
            rows.append(GPSRow(line, datetime.fromisoformat(stamp), sentence))
    return rows


def read_pack(folder: Path) -> Pack:
    stations = []
    with (folder / "stations.csv").open(encoding="utf-8-sig", newline="") as stream:
        for metadata in csv.DictReader(stream):
            station_id = metadata["station_id"]
            stations.append(Station(
                metadata,
                read_weather(folder / "data" / f"{station_id}.csv"),
                read_gps(folder / "gps" / f"{station_id}.nmea"),
            ))
    return Pack(stations, (folder / "maintenance_log.md").read_text(encoding="utf-8"))
