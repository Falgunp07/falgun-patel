"""Descriptive measurements for one station at a time, in the original logger time base."""
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite

from readers import GPSRow, Observation, WeatherRow


@dataclass(frozen=True)
class Gap:
    start: datetime
    end: datetime
    count: int


def missing_records(rows: Iterable[WeatherRow], interval: timedelta,
                    start: datetime, end: datetime) -> list[Gap]:
    """Missing labels on an explicit inclusive grid, independent of file order."""
    if interval <= timedelta(0) or end < start or (end - start) % interval:
        raise ValueError("Expected ordered bounds aligned to a positive interval")
    present = {row.logger_time for row in rows}
    gaps = []
    first = None
    stamp = start
    while stamp <= end:
        if stamp not in present:
            if first is None:
                first = stamp
        elif first is not None:
            gaps.append(Gap(first, stamp - interval, (stamp - first) // interval))
            first = None
        stamp += interval
    if first is not None:
        gaps.append(Gap(first, end, (end - first) // interval + 1))
    return gaps


@dataclass(frozen=True)
class Repetitions:
    repeated_timestamps: list[list[int]]
    exact_duplicates: list[list[int]]


def duplicate_records(rows: Iterable[WeatherRow]) -> Repetitions:
    """Groups contain original and subsequent source lines in encounter order."""
    by_time = defaultdict(list)
    by_content = defaultdict(list)
    for row in rows:
        by_time[row.logger_time].append(row.line)
        by_content[tuple(sorted(row.raw.items()))].append(row.line)
    return Repetitions([v for v in by_time.values() if len(v) > 1],
                       [v for v in by_content.values() if len(v) > 1])


@dataclass(frozen=True)
class ClockOffset:
    line: int
    receiver_utc: datetime
    logger_time: datetime
    offset: timedelta


def clock_offsets(rows: Iterable[GPSRow]) -> list[ClockOffset]:
    """Logger minus receiver UTC, using only checksum-verified dated fixes."""
    offsets = []
    for row in rows:
        utc = row.receiver_utc
        if utc is not None and row.checksum_valid is True:
            offsets.append(ClockOffset(row.line, utc, row.logger_time, row.logger_time - utc))
    return offsets


@dataclass(frozen=True)
class ConstantRun:
    first: WeatherRow | Observation
    last: WeatherRow | Observation
    value: float
    count: int


def constant_readings(rows: Iterable[WeatherRow | Observation], channel: str, interval: timedelta) -> list[ConstantRun]:
    """Return every multi-sample equal numeric run at the specified cadence."""
    if interval <= timedelta(0):
        raise ValueError("Expected a positive interval")
    runs = []
    first = last = None
    value = None
    count = 0
    for row in rows:
        try:
            current = (None if isinstance(row, Observation) and row.conflicting_time
                       else float(row.raw[channel]))
        except (TypeError, ValueError):
            current = None
        if last is not None and current == value and row.effective_time - last.effective_time == interval:
            count += 1
            last = row
            continue
        if count >= 2:
            runs.append(ConstantRun(first, last, value, count))
        first = last = None
        count = 0
        if current is not None and isfinite(current):
            first = last = row
            value = current
            count = 1
    if count >= 2:
        runs.append(ConstantRun(first, last, value, count))
    return runs
