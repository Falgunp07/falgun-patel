"""Cross-check station records against GPS fixes, nearby stations, and service notes."""
import re
from collections import defaultdict
from datetime import date, timedelta
from math import ceil, radians
from statistics import median, quantiles

from flags import Flag
from humidity import numeric
from temperature import coordinates, distance_km

DAY = timedelta(days=1)


def flag(name, channel, start, end, issue, action, note):
    return Flag(
        name,
        channel,
        f"{start:%Y-%m-%d %H:%M}",
        f"{end:%Y-%m-%d %H:%M}",
        issue,
        action,
        note,
    )


def location_flag(station, series):
    # Count independent receiver times only; the same fix may appear in multiple messages.
    fixes = {
        g.receiver_utc: g.position
        for g in station.gps
        if g.checksum_valid and g.receiver_utc and g.position
    }
    installed = coordinates(series)
    if not installed or len(fixes) < 12 or max(fixes) - min(fixes) < DAY:
        return None
    center = tuple(radians(median(axis)) for axis in zip(*fixes.values()))
    scatter = sorted(
        distance_km(center, tuple(map(radians, p))) for p in fixes.values()
    )
    radius = scatter[ceil(0.95 * len(scatter)) - 1]
    separation = distance_km(installed, center)
    if separation > max(1, 10 * radius):
        return flag(
            station.metadata["station_id"],
            "metadata",
            min(fixes),
            max(fixes),
            "installation coordinates disputed",
            "exclude",
            f"Withhold the listed position from distance comparisons: {len(fixes)} GPS fixes "
            f"cluster {separation:.1f} km away (95% radius {radius:.3f} km); verify site coordinates.",
        )


def service_dates(notes, station):
    for line in notes.splitlines():
        parts = line.split(maxsplit=2)
        if len(parts) == 3 and parts[1] == station:
            try:
                day = date.fromisoformat(parts[0])
            except ValueError:
                continue
            yield day, parts[2].lower()


def series_values(series, channel):
    return {
        r.effective_time: v
        for r in series.observations
        if not r.conflicting_time and (v := numeric(r, channel)) is not None
    }


def pressure_check(name, values, peers, step):
    delta = {}
    for t, v in values.items():
        if t - step not in values:
            continue
        changes = [p[t] - p[t - step] for p in peers if t in p and t - step in p]
        if len(changes) >= 2:
            delta[t] = v - values[t - step] - median(changes)
    if len(delta) < 20:
        return
    center = median(delta.values())
    noise = median(abs(v - center) for v in delta.values())
    for t, jump in delta.items():
        if abs(jump - center) < max(2, 10 * noise):
            continue
        support = []
        for p in peers:

            def baseline(lo, hi):
                sample = [
                    v - p[s] for s, v in values.items() if lo <= s < hi and s in p
                ]
                if len(sample) >= max(8, 0.6 * ((hi - lo) / step)):
                    return median(sample)

            before = baseline(t - 3 * DAY, t)
            early = baseline(t, t + 2 * DAY)
            later = baseline(t + 2 * DAY, t + 5 * DAY)
            if None not in (before, early, later) and all(
                abs(x - before - jump) <= max(1, 0.2 * abs(jump))
                for x in (early, later)
            ):
                support.append(p)
        if len(support) >= 2:
            # Segment ends if the verified offset ceases to fit subsequent daily residuals.
            stop = max(values)
            anchors = [
                median(
                    v - p[s]
                    for s, v in values.items()
                    if t - 3 * DAY <= s < t and s in p
                )
                for p in support
            ]
            day = t + 5 * DAY
            while day <= stop:
                valid = 0
                for p, anchor in zip(support, anchors):
                    sample = [
                        v - p[s]
                        for s, v in values.items()
                        if day <= s < day + DAY and s in p
                    ]
                    if sample and abs(median(sample) - anchor - jump) <= max(
                        1.5, 0.25 * abs(jump)
                    ):
                        valid += 1
                if valid < 2:
                    stop = day - step
                    break
                day += DAY
            raw_step = values[t] - values[t - step]
            estimate = raw_step if abs(raw_step - jump) <= max(0.15, noise) else jump
            yield flag(
                name,
                "pressure_hpa",
                t,
                stop,
                "pressure baseline step",
                "correct",
                f"Apply {-estimate:+.1f} hPa for continuity with the earlier board; {len(support)} "
                "peer baselines support the step in independent post-change windows.",
            )


def daily_ratios(values, peers, step):
    pairs = defaultdict(list)
    for t, v in values.items():
        others = [p[t] for p in peers if t in p]
        if len(others) >= 2:
            pairs[t.date()].append((v, median(others)))
    return {
        d: sum(v for v, _ in xs) / sum(p for _, p in xs)
        for d, xs in pairs.items()
        if len(xs) >= 0.75 * (DAY / step) and sum(p for _, p in xs) > 0
    }


def wind_check(name, day, values, peers, step):
    ratios = daily_ratios(values, peers, step)
    pre = [v for d, v in ratios.items() if d < day]
    post = sorted((d, v) for d, v in ratios.items() if d > day)
    if len(pre) < 5 or len(post) < 6 or not median(pre):
        return
    typical = median(pre)
    spread = median(abs(v - typical) for v in pre)
    sign = 1 if median(v for _, v in post) > typical else -1

    def shifted(v):
        return sign * (v - typical) > max(0.45 * typical, 2.5 * spread)

    if not all(shifted(median(v for _, v in part)) for part in (post[:3], post[3:6])):
        return
    end = post[-1][0]
    for d, v in post:
        if not shifted(v):
            end = d - DAY
            break
    stamps = [t for t in values if day < t.date() <= end]
    if stamps:
        yield flag(
            name,
            "wind_kmh",
            min(stamps),
            max(stamps),
            "wind scale change",
            "exclude",
            f"After anemometer service the station/peer daily wind ratio changed from "
            f"{typical:.2f} to {median(ratios[t] for t in ratios if day<t<=end):.2f}; "
            "verify calibration before using these speeds.",
        )


def solar_review(name, day, temps, sunlight, peers):
    # Summarize separate daily bright/dark residuals; days carry equal weight.
    windows = defaultdict(list)
    for t, v in temps.items():
        others = [p[t] for p in peers if t in p]
        light = sunlight.get(t)
        if (
            len(others) >= 2
            and light is not None
            and (light == 0 or light >= 600)
            and t.date() != day
        ):
            windows[t.date(), light > 0].append(v - median(others))
    days = sorted({d for d, _ in windows})
    contrast = {
        d: median(windows[d, True]) - median(windows[d, False])
        for d in days
        if len(windows[d, True]) >= 4 and len(windows[d, False]) >= 4
    }
    pre = [v for d, v in contrast.items() if d < day]
    post = [v for d, v in contrast.items() if d > day]
    if min(len(pre), len(post)) >= 6:
        shift = median(post) - median(pre)
        mad = median(abs(v - median(pre)) for v in pre)
        if abs(shift) >= max(1, 2 * mad):
            return (
                f"{name} temp_c after {day}: bright-minus-dark peer residual changed by "
                f"{shift:+.1f} °C after site work; inspect exposure, especially daytime maxima."
            )


def rain_check(name, day, rain, humidity, light, peers, step):
    wet = [v for t, v in rain.items() if v > 0 and t.date() < day]
    if len(wet) < 8:
        return
    limit = max(3, 5 * quantiles(wet, n=10)[8])
    burst = []
    for t in sorted(t for t in rain if t.date() == day and rain[t] >= limit):
        others = [p[t] for p in peers if t in p]
        if (
            len(others) < 2
            or any(others)
            or humidity.get(t, 100) > 60
            or light.get(t, 0) < 300
        ):
            continue
        if burst and t - burst[-1] != step:
            break
        burst.append(t)
    if len(burst) < 2:
        return
    start = burst[0]
    yield flag(
        name,
        "rain_mm",
        start,
        burst[-1],
        "probable gauge release",
        "exclude",
        f"{sum(rain[t] for t in burst):g} mm during gauge cleaning day in bright, dry air "
        "with no concurrent peer rain; the original rainfall timing is unknown.",
    )
    # Require a continuously observed zero run; gaps cannot supply evidence of dryness.
    t = start - step
    dry = []
    while rain.get(t) == 0:
        dry.append(t)
        t -= step
    wet_days = defaultdict(list)
    for t in reversed(dry):
        if sum(p.get(t, 0) > 0 for p in peers) >= 2:
            wet_days[t.date()].append(t)
    for d, times in sorted(wet_days.items()):
        if (
            len(times) >= 3
            and sum(sum(p.get(t, 0) for t in times) >= 2 for p in peers) >= 2
        ):
            yield flag(
                name,
                "rain_mm",
                times[0],
                start - step,
                "suspected blocked gauge",
                "exclude",
                "Zero readings persisted through corroborated regional precipitation before "
                "gauge cleaning; treat rainfall as unknown through the release.",
            )
            break


def regional_checks(network, notes):
    flags, review = [], []
    channels = ("pressure_hpa", "wind_kmh", "rain_mm", "temp_c", "ghi_wm2", "rh_pct")
    data = {
        name: {k: series_values(series, k) for k in channels}
        for name, series in network.items()
    }
    for name, series in network.items():
        origin = coordinates(series)
        if origin is None:
            continue
        distances = sorted(
            (distance_km(origin, loc), other)
            for other, s in network.items()
            if other != name and (loc := coordinates(s)) is not None
        )
        near = [other for dist, other in distances if dist <= 100][:4]
        if len(near) < 2:
            continue
        local = data[name]

        def peers(k):
            return [data[n][k] for n in near]

        steps = list(
            pressure_check(
                name, local["pressure_hpa"], peers("pressure_hpa"), series.interval
            )
        )
        if len(steps) > 1:
            review.append(
                f"{name} pressure_hpa: multiple supported steps; verify successive baselines before correction."
            )
        else:
            flags.extend(steps)
        for day, note in service_dates(notes, name):
            if "anemometer" in note and re.search(r"fitted|replac|swap|install", note):
                additions = list(
                    wind_check(
                        name, day, local["wind_kmh"], peers("wind_kmh"), series.interval
                    )
                )
                flags.extend(additions)
                if additions:
                    review.append(
                        f"{name} wind_kmh {day}: installation hour uncertain; review service day."
                    )
            if "gauge" in note and re.search(r"clean|clear|unblock", note):
                flags.extend(
                    rain_check(
                        name,
                        day,
                        local["rain_mm"],
                        local["rh_pct"],
                        local["ghi_wm2"],
                        peers("rain_mm"),
                        series.interval,
                    )
                )
            if re.search(r"paint|shield|relocat", note):
                message = solar_review(
                    name, day, local["temp_c"], local["ghi_wm2"], peers("temp_c")
                )
                if message:
                    review.append(message)
    return flags, review
