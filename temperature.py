"""Temperature checks on retained, time-aligned observations."""
from datetime import timedelta
from itertools import combinations
from math import asin, cos, isfinite, radians, sin, sqrt
from statistics import median

from evidence import constant_readings
from flags import Flag


def temperature(row):
    if row.conflicting_time:
        return None
    try:
        value = float(row.raw.get("temp_c"))
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) else None


def coordinates(series):
    try:
        lat, lon = (float(series.metadata[k]) for k in ("lat", "lon"))
    except (KeyError, TypeError, ValueError):
        return None
    if abs(lat) <= 90 and abs(lon) <= 180:
        return radians(lat), radians(lon)
    return None


def distance_km(a, b):
    lat, lon = a
    other_lat, other_lon = b
    h = sin((other_lat-lat)/2)**2 + cos(lat)*cos(other_lat)*sin((other_lon-lon)/2)**2
    return 12742 * asin(sqrt(min(1, h)))


def corroboration(station_id, network, stamps, indexed):
    origin = coordinates(network[station_id])
    if origin is None:
        return None
    nearby = []
    for name, series in network.items():
        location = coordinates(series)
        if name != station_id and location is not None:
            distance = distance_km(origin, location)
            if distance <= 50:
                nearby.append((distance, name))
    for (_, a), (_, b) in combinations(sorted(nearby), 2):
        paired = [(indexed[a][t], indexed[b][t]) for t in stamps
                  if t in indexed[a] and t in indexed[b]]
        if len(paired) < max(8, 0.75 * len(stamps)):
            continue
        # Compare both peers at the same times; a single outlier cannot define a swing.
        paired.sort()
        n = len(paired) // 4
        cool, warm = paired[:n], paired[-n:]
        swings = [median(p[i] for p in warm) - median(p[i] for p in cool) for i in (0, 1)]
        if min(swings) >= 3:
            return f"{a} and {b} varied together by {swings[0]:.1f} and {swings[1]:.1f} °C"
    return None


def check_temperatures(network):
    flags, review = [], []
    indexed = {}
    for name, series in network.items():
        indexed[name] = {row.effective_time: v for row in series.observations
                         if (v := temperature(row)) is not None}
    for name, series in network.items():
        rows = series.observations
        for run in constant_readings(rows, "temp_c", series.interval):
            start, end = run.first.effective_time, run.last.effective_time
            if end - start < timedelta(hours=6):
                continue
            stamps = [start + i * series.interval for i in range(run.count)]
            peers = corroboration(name, network, stamps, indexed)
            if peers is None:
                review.append(f"{name} temp_c {start} through {end}: constant at {run.value:g} °C; "
                              "insufficient nearby evidence for exclusion.")
                continue
            flags.append(Flag(name, "temp_c", f"{start:%Y-%m-%d %H:%M}", f"{end:%Y-%m-%d %H:%M}",
                              "frozen temperature", "exclude",
                              f"{run.count} consecutive readings were {run.value:g} °C while {peers}."))
        if series.interval != timedelta(minutes=10):
            continue
        for left, middle, right in zip(rows, rows[1:], rows[2:]):
            stamp = middle.effective_time
            if stamp - left.effective_time != series.interval or right.effective_time - stamp != series.interval:
                continue
            a, b, c = map(temperature, (left, middle, right))
            if None in (a, b, c) or abs(a-c) > 2:
                continue
            if b >= max(a,c) + 8 or b <= min(a,c) - 8:
                label = f"{stamp:%Y-%m-%d %H:%M}"
                flags.append(Flag(name, "temp_c", label, label, "isolated temperature spike", "exclude",
                                  f"Three successive ten-minute readings were {a:g}, {b:g}, {c:g} °C."))
    return flags, review
