import csv
import io
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from flags import Flag, write_flags
from evidence import (
    Gap,
    clock_offsets,
    constant_readings,
    duplicate_records,
    missing_records,
)
from readers import read_pack


class TestWriter(unittest.TestCase):
    def test_note_round_trip(self):
        flag = Flag(
            "example",
            "all",
            "2025-01-01 00:00",
            "2025-01-01 00:00",
            "example issue",
            "keep",
            'Contains a comma, and a quotation mark ".',
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "flags.csv"
            write_flags(path, [flag])
            with path.open(newline="", encoding="utf-8") as stream:
                self.assertEqual(list(csv.DictReader(stream)), [vars(flag)])


@unittest.skipUnless(
    os.environ.get("RIDGELINE_PACK"),
    "set RIDGELINE_PACK to the extracted assessment pack",
)
class TestOriginalPack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(os.environ["RIDGELINE_PACK"]).resolve()
        pack = read_pack(cls.folder)
        cls.stations = {s.metadata["station_id"]: s for s in pack.stations}

    def test_s06_repeated_clock_labels_remain_in_source_order(self):
        rows = self.stations["S06"].weather
        stamps = [r.logger_time for r in rows]
        self.assertEqual((len(rows), len(set(stamps))), (6048, 6012))
        matches = [r for r in rows if r.raw["timestamp_utc"] == "2025-03-24 10:10"]
        self.assertEqual(len(matches), 2)
        first, second = matches
        self.assertEqual(second.line - first.line, 36)
        self.assertNotEqual(first.raw, second.raw)
        self.assertEqual(rows[second.line - 3].raw["timestamp_utc"], "2025-03-24 16:00")

    def test_s08_replay_remains_after_april_11(self):
        rows = self.stations["S08"].weather
        self.assertEqual(len(rows), 5978)
        originals = [
            r.raw
            for r in rows[:-144]
            if r.raw["timestamp_utc"].startswith("2025-04-05")
        ]
        self.assertEqual([r.raw for r in rows[-144:]], originals)
        self.assertEqual(rows[-145].raw["timestamp_utc"], "2025-04-11 23:50")
        self.assertEqual(rows[-1].line, 5979)

    def test_cli_writes_time_integrity_flags_in_working_directory(self):
        script = Path(__file__).resolve().parents[1] / "checker.py"
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                [sys.executable, str(script), str(self.folder)],
                cwd=tmp,
                capture_output=True,
                check=True,
            )
            content = (Path(tmp) / "flags.csv").read_text(encoding="utf-8")
            flags = list(csv.DictReader(io.StringIO(content)))
            temps = [f for f in flags if f["channel"] == "temp_c"]
            self.assertEqual(len(temps), 5)
            self.assertTrue(
                all(
                    f["station_id"] == "S03" and f["action"] == "exclude" for f in temps
                )
            )
            self.assertEqual(
                [
                    (f["start_utc"], f["end_utc"])
                    for f in temps
                    if f["issue"] == "frozen temperature"
                ],
                [("2025-03-18 06:00", "2025-03-21 14:00")],
            )
            self.assertEqual(
                [
                    f["start_utc"]
                    for f in temps
                    if f["issue"] == "isolated temperature spike"
                ],
                [
                    "2025-03-05 14:20",
                    "2025-03-12 03:40",
                    "2025-04-02 22:10",
                    "2025-04-08 09:50",
                ],
            )
            humidity = [f for f in flags if f["channel"] == "rh_pct"]
            self.assertEqual(
                [
                    (f["station_id"], f["start_utc"], f["end_utc"], f["action"])
                    for f in humidity
                ],
                [("S05", "2025-03-07 12:00", "2025-03-11 00:00", "exclude")],
            )
            self.assertIn("451/505", humidity[0]["note"])
            regional = [
                f
                for f in flags
                if f["channel"] in ("pressure_hpa", "wind_kmh", "rain_mm", "metadata")
            ]
            expected = {
                (
                    "S02",
                    "pressure_hpa",
                    "2025-03-21 17:20",
                    "2025-04-11 23:50",
                    "correct",
                ),
                ("S05", "metadata", "2025-03-01 00:00", "2025-04-11 23:00", "exclude"),
                ("S07", "wind_kmh", "2025-03-27 00:00", "2025-04-11 23:50", "exclude"),
                ("S04", "rain_mm", "2025-03-29 02:50", "2025-04-02 16:00", "exclude"),
                ("S04", "rain_mm", "2025-04-02 16:10", "2025-04-02 16:30", "exclude"),
            }
            self.assertEqual(
                {
                    tuple(
                        f[k]
                        for k in (
                            "station_id",
                            "channel",
                            "start_utc",
                            "end_utc",
                            "action",
                        )
                    )
                    for f in regional
                },
                expected,
            )
            self.assertEqual(len(flags), 14)
            self.assertIn(
                "-6.5 hPa",
                next(f["note"] for f in regional if f["channel"] == "pressure_hpa"),
            )
            self.assertEqual(
                flags,
                list(
                    csv.DictReader(
                        (script.parent / "flags.csv")
                        .read_text(encoding="utf-8")
                        .splitlines()
                    )
                ),
            )
            flags = [f for f in flags if f["channel"] == "all"]
            self.assertEqual(
                [
                    (f["station_id"], f["issue"], f["start_utc"], f["end_utc"])
                    for f in flags
                ],
                [
                    (
                        "S06",
                        "GPS-confirmed clock offset",
                        "2025-03-24 16:10",
                        "2025-04-11 23:50",
                    ),
                    (
                        "S08",
                        "duplicate observations",
                        "2025-04-05 00:00",
                        "2025-04-05 23:50",
                    ),
                    (
                        "S08",
                        "missing timestamp labels",
                        "2025-03-16 14:00",
                        "2025-03-18 01:30",
                    ),
                ],
            )
            self.assertIn("214 expected", flags[2]["note"])

    def test_evidence_against_original_pack(self):
        step = timedelta(minutes=10)
        s08 = self.stations["S08"].weather
        gaps = missing_records(
            s08, step, datetime(2025, 3, 1), datetime(2025, 4, 11, 23, 50)
        )
        self.assertEqual(
            gaps, [Gap(datetime(2025, 3, 16, 14), datetime(2025, 3, 18, 1, 30), 214)]
        )
        self.assertEqual(len(duplicate_records(s08).exact_duplicates), 144)
        s06 = self.stations["S06"]
        groups = duplicate_records(s06.weather)
        self.assertEqual(len(groups.repeated_timestamps), 36)
        self.assertEqual(groups.exact_duplicates, [])
        offsets = clock_offsets(s06.gps)
        shifted = [o for o in offsets if o.offset < -timedelta(hours=5)]
        self.assertEqual(shifted[0].receiver_utc, datetime(2025, 3, 24, 17))
        self.assertTrue(
            all(
                abs(o.offset + timedelta(hours=6)) <= timedelta(seconds=2)
                for o in shifted
            )
        )
        runs = constant_readings(self.stations["S03"].weather, "temp_c", step)
        longest = max(runs, key=lambda run: run.count)
        self.assertEqual((longest.value, longest.count), (6.5, 481))
