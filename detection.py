"""Time-integrity checks. Effective times are indexed by original source position."""
from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from evidence import clock_offsets
from flags import Flag
from readers import Observation, Station


TOLERANCE = timedelta(seconds=5)
MAX_FIX_SPACING = timedelta(hours=2)
ZERO = timedelta()


@dataclass
class Result:
    retained: tuple[Observation, ...] = ()
    times: list[datetime] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    review: list[str] = field(default_factory=list)


def gps_supports(fixes, dates, boundary, old, new):
    """Three independent dated fixes on either side, close to the proposed UTC boundary."""
    pivot = bisect_left(dates, boundary)
    if pivot < 3 or len(fixes) - pivot < 3:
        return False
    window = fixes[pivot-3:pivot+3]
    if any(b.receiver_utc - a.receiver_utc > MAX_FIX_SPACING for a, b in zip(window, window[1:])):
        return False
    for group, correction in ((window[:3], old), (window[3:], new)):
        offsets = [fix.offset for fix in group]
        if max(offsets) - min(offsets) > TOLERANCE:
            return False
        if any(abs(offset + correction) > TOLERANCE for offset in offsets):
            return False
    return True


def check_station(station: Station) -> Result:
    rows = station.weather
    result = Result()
    if not rows:
        return result
    station_id = station.metadata["station_id"]
    step = timedelta(minutes=int(station.metadata["logger_interval_min"]))
    if step <= ZERO:
        raise ValueError("Station cadence must be positive")

    def flag(start, end, issue, action, note):
        result.flags.append(Flag(station_id, "all", start.strftime("%Y-%m-%d %H:%M"),
                                 end.strftime("%Y-%m-%d %H:%M"), issue, action, note))

    fixes = clock_offsets(station.gps)
    dates = [f.receiver_utc for f in fixes]
    # Replayed or unordered GPS evidence cannot establish independent chronological fixes.
    if any(b <= a for a, b in zip(dates, dates[1:])):
        fixes, dates = [], []
        result.review.append("GPS chronology is ambiguous; automatic clock correction disabled.")

    correction = ZERO
    segment = 0
    backwards = []
    def close_segment(stop):
        if correction:
            minutes = correction.total_seconds() / 60
            flag(result.times[segment], result.times[stop], "GPS-confirmed clock offset", "correct",
                 f"Add {minutes:+g} minutes to original logger times on source lines "
                 f"{rows[segment].line}-{rows[stop].line}; dated GPS fixes bracket the transition.")

    for i, row in enumerate(rows):
        effective = row.logger_time + correction
        if i:
            expected = result.times[-1] + step
            proposed = expected - row.logger_time
            if proposed != correction and gps_supports(fixes, dates, expected, correction, proposed):
                close_segment(i - 1)
                segment, correction, effective = i, proposed, expected
            elif effective < result.times[-1]:
                backwards.append(i)
        result.times.append(effective)
    close_segment(len(rows) - 1)

    first_copy = {}
    seen_times = {}
    conflicts = set()
    copies = []
    for i, (row, stamp) in enumerate(zip(rows, result.times)):
        measurements = tuple((k, v) for k, v in sorted(row.raw.items()) if k != "timestamp_utc")
        key = stamp, measurements
        if key in first_copy:
            copies.append((i, first_copy[key]))
            continue
        first_copy[key] = i
        if stamp in seen_times:
            conflicts.add(stamp)
            result.review.append(f"Conflicting observations at {stamp} on lines "
                                 f"{rows[seen_times[stamp]].line} and {row.line}; preserve both.")
        seen_times.setdefault(stamp, i)

    copied = {i for i, _ in copies}
    result.retained = tuple(
        Observation(row, stamp, stamp in conflicts)
        for i, (row, stamp) in enumerate(zip(rows, result.times)) if i not in copied
    )
    for i in backwards:
        if i not in copied:
            result.review.append(f"Unconfirmed backward jump on line {rows[i].line}; retain logger time.")
    j = 0
    while j < len(copies):
        start, original = copies[j]
        end, last_original = start, original
        j += 1
        while (j < len(copies) and copies[j] == (end + 1, last_original + 1)
               and result.times[end + 1] == result.times[end] + step):
            end, last_original = copies[j]
            j += 1
        flag(result.times[start], result.times[end], "duplicate observations", "exclude",
             f"Exclude only source lines {rows[start].line}-{rows[end].line}; "
             f"keep identical originals on lines {rows[original].line}-{rows[last_original].line}.")

    stamps = sorted(seen_times)
    for before, after in zip(stamps, stamps[1:]):
        intervals, remainder = divmod(after - before, step)
        if remainder:
            result.review.append(f"Off-cadence interval from {before} to {after}; check timing.")
        elif intervals > 1:
            flag(before + step, after - step, "missing timestamp labels", "exclude",
                 f"{intervals - 1} expected timestamp labels are absent; measurements are unknown.")
    return result
