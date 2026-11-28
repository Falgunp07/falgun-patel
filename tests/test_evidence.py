import unittest
from datetime import datetime, timedelta

from evidence import Gap, clock_offsets, constant_readings, duplicate_records, missing_records
from readers import GPSRow, WeatherRow


START = datetime(2025, 3, 1)
STEP = timedelta(minutes=10)


def weather(line, slot, value):
    stamp = START + slot * STEP
    return WeatherRow(line, stamp, {"timestamp_utc": str(stamp), "temp_c": value})


def gps(body, stamp=START):
    checksum = 0
    for char in body:
        checksum ^= ord(char)
    return GPSRow(1, stamp, f"${body}*{checksum:02X}")


class TestEvidence(unittest.TestCase):
    def test_gaps_include_edges_ignore_replays(self):
        rows = [weather(n, slot, "1") for n, slot in enumerate([4, 1, 4], 2)]
        self.assertEqual(missing_records(rows, STEP, START, START + 5 * STEP), [
            Gap(START, START, 1), Gap(START + 2 * STEP, START + 3 * STEP, 2),
            Gap(START + 5 * STEP, START + 5 * STEP, 1)])
        self.assertEqual(missing_records([], STEP, START, START), [Gap(START, START, 1)])
        with self.assertRaises(ValueError):
            missing_records([], timedelta(0), START, START)

    def test_duplicate_identity_includes_measurements(self):
        rows = [weather(n, 0, v) for n, v in enumerate(["1", "2", "1"], 2)]
        groups = duplicate_records(rows)
        self.assertEqual(groups.repeated_timestamps, [[2, 3, 4]])
        self.assertEqual(groups.exact_duplicates, [[2, 4]])

    def test_constant_runs_break_on_gaps_replays_and_missing_values(self):
        samples = [(0,"0"), (1,"0.0"), (3,"0"), (3,"0"), (4,""), (5,"nan"), (6,"1"), (7,"1")]
        rows = [weather(n, slot, v) for n, (slot, v) in enumerate(samples, 2)]
        runs = constant_readings(rows, "temp_c", STEP)
        self.assertEqual([(r.first.line, r.last.line, r.value) for r in runs], [(2,3,0), (8,9,1)])

    def test_nmea_fix_types_checksum_and_midnight_offset(self):
        body = "GPRMC,000000.25,A,3953.6752,N,10533.8904,W,0,0,010325,,,A"
        fix = gps(body, START - timedelta(hours=6))
        gga = gps("GPGGA,000000,3953.6752,N,10533.8904,W,1,5,1.9,2910.6,M,-17,M,,")
        self.assertEqual(gga.fix_quality, 1)
        self.assertEqual(fix.position, gga.position)
        self.assertAlmostEqual(fix.position[1], -105.56484, places=5)
        bad = GPSRow(2, START, fix.sentence[:-2] + "ZZ")
        unchecked = GPSRow(3, START, fix.sentence.split("*")[0])
        void = gps(body.replace(",A,", ",V,", 1))
        malformed = gps(body.replace("000000.25", "256099"))
        self.assertFalse(bad.checksum_valid)
        self.assertIsNone(unchecked.checksum_valid)
        self.assertIsNone(void.position)
        offsets = clock_offsets([void, gga, bad, unchecked, malformed, fix])
        self.assertEqual([o.offset for o in offsets], [-timedelta(hours=6, milliseconds=250)])
