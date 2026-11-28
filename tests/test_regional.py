import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from regional import location_flag, pressure_check, rain_check, solar_review, wind_check

START = datetime(2034, 5, 2)
STEP = timedelta(minutes=30)
DAY = timedelta(days=1)


class RegionalChecks(unittest.TestCase):
    def test_pressure_step_vs_front_and_transient(self):
        ref = {
            START + STEP * i: 900 + (i % 48) / 10 + (8 if i >= 200 else 0)
            for i in range(600)
        }
        peers = [ref, {t: v + 20 for t, v in ref.items()}]
        for duration, expected in [(0, 0), (1, 0), (600, 1)]:
            target = {
                t: v - 12 - 4.2 * (200 <= i < 200 + duration)
                for i, (t, v) in enumerate(ref.items())
            }
            flags = list(pressure_check("Mesa", target, peers, STEP))
            self.assertEqual(len(flags), expected)
            if flags:
                self.assertIn("+4.2 hPa", flags[0].note)
                self.assertEqual(flags[0].start_utc, "2034-05-06 04:00")

    def test_wind_requires_persistent_relative_change(self):
        day = (START + 7 * DAY).date()
        ref = {START + STEP * i: 9 if i < 8 * 48 else 4 for i in range(16 * 48)}
        for factor, expected in [(1, 0), (0.3, 1)]:
            target = {t: v * (factor if t.date() > day else 1) for t, v in ref.items()}
            flags = list(wind_check("Farm", day, target, [ref, ref], STEP))
            self.assertEqual(len(flags), expected)
            if flags:
                self.assertEqual(flags[0].action, "exclude")

    def test_release_vs_local_or_regional_rain(self):
        grid = [START + i * STEP for i in range(400)]
        rain = {t: 0.2 if i < 20 else 0 for i, t in enumerate(grid)}
        peers = [
            {t: 1 if 200 <= i < 210 else 0 for i, t in enumerate(grid)}
            for _ in range(2)
        ]
        burst = grid[300:303]
        rain.update(dict.fromkeys(burst, 7))
        day = burst[0].date()

        def run(rh):
            return list(
                rain_check(
                    "School",
                    day,
                    rain,
                    dict.fromkeys(grid, rh),
                    dict.fromkeys(grid, 700),
                    peers,
                    STEP,
                )
            )

        self.assertEqual(
            {f.issue for f in run(35)},
            {"probable gauge release", "suspected blocked gauge"},
        )
        self.assertFalse(run(90))
        peers[0].update(dict.fromkeys(burst, 0.2))
        self.assertFalse(run(35))

    def test_daytime_review_ignores_uniform_warming(self):
        grid = [START + i * STEP for i in range(16 * 48)]
        day = grid[7 * 48].date()
        sunlight = {t: 800 if 9 <= t.hour <= 15 else 0 for t in grid}
        base = {t: float(t.hour) for t in grid}
        for daytime_only, expected in [(False, False), (True, True)]:
            target = {
                t: v + 4 * (t.date() > day and (not daytime_only or sunlight[t] > 0))
                for t, v in base.items()
            }
            msg = solar_review("Garden", day, target, sunlight, [base, base])
            self.assertEqual(bool(msg), expected)

    def test_location_discrepancy_needs_repeated_consistent_fixes(self):
        site = SimpleNamespace(metadata={"station_id": "X", "lat": 40, "lon": -105})

        def fix(i, latitude, valid=True):
            return SimpleNamespace(
                checksum_valid=valid,
                receiver_utc=START + i * DAY,
                position=(latitude, -105),
            )

        for gps, expected in [
            ([fix(i, 40) for i in range(15)], False),
            ([fix(0, 41)] * 20, False),
            ([fix(i, 41, False) for i in range(15)], False),
            ([fix(i, 41) for i in range(15)], True),
        ]:
            site.gps = gps
            self.assertEqual(bool(location_flag(site, site)), expected)

    def test_synthetic_pack_through_pipeline(self):
        from pipeline import analyze_pack
        from readers import Pack, Station, WeatherRow

        stations = []
        day = (START + 7 * DAY).date()
        for index, name in enumerate(("Alder", "Elm", "Birch", "Ash")):
            rows = []
            for i in range(16 * 48):
                t = START + STEP * i
                bright = 9 <= t.hour <= 15
                raw = {
                    "timestamp_utc": str(t),
                    "temp_c": str(
                        t.hour + (3 if index == 0 and t.date() > day and bright else 0)
                    ),
                    "pressure_hpa": str(
                        900
                        + index * 4
                        + i % 48 / 10
                        + 8 * (i >= 200)
                        - 4.2 * (index == 0 and i >= 200)
                    ),
                    "wind_kmh": str(3 if index == 0 and t.date() > day else 10),
                    "ghi_wm2": "800" if bright else "0",
                    "rain_mm": "0",
                    "rh_pct": "65",
                }
                rows.append(WeatherRow(i + 2, t, raw))
            metadata = {
                "station_id": name,
                "lat": str(38 + index * 0.02),
                "lon": "-104",
                "logger_interval_min": "30",
            }
            stations.append(Station(metadata, rows, []))
        notes = f"{day} Alder replaced anemometer and repainted shield."
        flags, review = analyze_pack(Pack(stations, notes))
        self.assertEqual(
            [(f.station_id, f.channel, f.action) for f in flags],
            [("Alder", "pressure_hpa", "correct"), ("Alder", "wind_kmh", "exclude")],
        )
        self.assertTrue(any("bright-minus-dark" in message for message in review))
