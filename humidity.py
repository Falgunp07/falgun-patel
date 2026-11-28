"""Detect sustained high-biased humidity using the retained station timeline."""
from datetime import timedelta
from math import isfinite

from flags import Flag


def numeric(row, channel):
    try:
        value = float(row.raw.get(channel))
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) else None


def humidity_flag(name, rows, values, first, last, interval):
    # Include at most one saturated shoulder sample. A preceding rainy plateau
    # can also be genuine, even when it ends immediately before the fault.
    if first and values[first - 1] == 100 and numeric(rows[first - 1], "rain_mm") == 0:
        first -= 1
    if last + 1 < len(rows) and values[last + 1] == 100 and numeric(rows[last + 1], "rain_mm") == 0:
        last += 1
    start = rows[first].effective_time
    end = rows[last].effective_time
    if end - start < timedelta(hours=6):
        return None
    episode = values[first:last + 1]
    excess = sum(v > 100 for v in episode)
    if excess < 3 or excess * 2 < len(episode):
        return None
    dry_count = 0
    longest_dry = 0
    for i in range(first, last + 1):
        if values[i] >= 102 and numeric(rows[i], "rain_mm") == 0:
            dry_count += 1
            longest_dry = max(longest_dry, dry_count)
        else:
            dry_count = 0
    if longest_dry < 3 or (longest_dry - 1) * interval < timedelta(hours=1):
        return None
    return Flag(name, "rh_pct", f"{start:%Y-%m-%d %H:%M}", f"{end:%Y-%m-%d %H:%M}",
                "sustained high humidity bias", "exclude",
                f"{excess}/{len(episode)} readings exceeded 100% RH (peak {max(episode):g}%), "
                "including a sustained period at or above 102% with zero recorded rain.")


def assess_run(name, rows, values, interval):
    # Separate bursts of over-range readings across long periods of valid saturation.
    first = last = None
    for i, value in enumerate(values):
        if value <= 100:
            continue
        if last is not None and rows[i].effective_time - rows[last].effective_time > timedelta(hours=2):
            flag = humidity_flag(name, rows, values, first, last, interval)
            if flag:
                yield flag
            first = None
        if first is None:
            first = i
        last = i
    if first is not None:
        flag = humidity_flag(name, rows, values, first, last, interval)
        if flag:
            yield flag


def check_humidity(network):
    for name, series in network.items():
        rows, values = [], []
        for row in series.observations:
            value = numeric(row, "rh_pct")
            eligible = value is not None and value >= 99 and not row.conflicting_time
            if rows and (not eligible or row.effective_time - rows[-1].effective_time != series.interval):
                yield from assess_run(name, rows, values, series.interval)
                rows, values = [], []
            if eligible:
                rows.append(row)
                values.append(value)
        yield from assess_run(name, rows, values, series.interval)

