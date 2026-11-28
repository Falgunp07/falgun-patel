import unittest
from datetime import datetime, timedelta

from detection import check_station
from readers import GPSRow, Station, WeatherRow


BASE = datetime(2031, 8, 10, 11)
STEP = timedelta(minutes=15)


def station(slots, shifts=None, gps_indices=range(8)):
    shifts = shifts or [0] * len(slots)
    weather = []
    for index, (slot, shift) in enumerate(zip(slots, shifts)):
        utc = BASE + STEP * slot
        logger = utc + timedelta(minutes=shift)
        weather.append(WeatherRow(index + 2, logger, {"timestamp_utc": str(logger), "temp_c": str(slot)}))
    gps = []
    for index in gps_indices:
        utc = BASE + index * STEP
        logger = utc + timedelta(minutes=shifts[index] if index < len(shifts) else 0)
        body = f"GPRMC,{utc:%H%M%S},A,0000,N,00000,E,0,0,{utc:%d%m%y},,,A"
        checksum = 0
        for c in body:
            checksum ^= ord(c)
        gps.append(GPSRow(index + 1, logger, f"${body}*{checksum:02X}"))
    return Station({"station_id": "Example", "logger_interval_min": "15"}, weather, gps)


class TestDetection(unittest.TestCase):
    def test_clock_forward_and_backward(self):
        for minutes in (90, -45):
            with self.subTest(minutes=minutes):
                s = station(range(8), [0]*4 + [minutes]*4)
                result = check_station(s)
                self.assertEqual([f.action for f in result.flags], ["correct"])
                self.assertEqual(result.times, [BASE + i*STEP for i in range(8)])
                self.assertNotEqual(result.times[4], s.weather[4].logger_time)

    def test_reject_insufficient_evidence(self):
        for indices in ([], [0,1,2,4,5], [2,3,4,5,6], [0,1,2,4,4,4]):
            s = station(range(8), [0]*4 + [-45]*4, indices)
            result = check_station(s)
            self.assertEqual(result.times, [r.logger_time for r in s.weather])
            self.assertTrue(result.review)
        s = station(range(8), [0]*4 + [-45]*4)
        s.gps = station(range(8)).gps
        self.assertFalse(any(f.action == "correct" for f in check_station(s).flags))

    def test_stale_and_inconsistent_fixes(self):
        s = station(range(80), [0]*40 + [-45]*40, [0,1,2,75,76,77])
        self.assertFalse(any(f.action == "correct" for f in check_station(s).flags))
        s = station(range(8), [0]*4 + [-45]*4)
        fix = s.gps[5]
        s.gps[5] = GPSRow(fix.line, fix.logger_time + timedelta(seconds=20), fix.sentence)
        self.assertFalse(any(f.action == "correct" for f in check_station(s).flags))

    def test_replay_and_internal_gap(self):
        s = station([2,3,6,7,2,3], gps_indices=[])
        result = check_station(s)
        self.assertEqual([f.issue for f in result.flags], ["duplicate observations", "missing timestamp labels"])
        self.assertEqual(result.flags[1].start_utc, "2031-08-10 12:00")
        self.assertEqual(result.flags[1].end_utc, "2031-08-10 12:15")
        self.assertEqual(result.review, [])

    def test_return_to_correct_time(self):
        s = station(range(12), [0]*4 + [-45]*4 + [0]*4, range(12))
        result = check_station(s)
        self.assertEqual(result.times, [BASE+i*STEP for i in range(12)])
        self.assertEqual(len(result.flags), 1)
        self.assertEqual(result.flags[0].end_utc, "2031-08-10 12:45")

    def test_sensor_input_and_contiguous_runs(self):
        from evidence import constant_readings
        from pipeline import analyze_pack
        from readers import Pack

        shifted = station(range(8), [0]*4 + [-45]*4)
        for row in shifted.weather:
            row.raw["temp_c"] = "2"
        replay = station([0,1,1,3,4,4], gps_indices=[])
        replay.metadata["station_id"] = "Other"
        for row in replay.weather[:-1]:
            row.raw["temp_c"] = "2"
        def inspect(network):
            observations = network["Example"].observations
            self.assertEqual([r.effective_time for r in observations], [BASE+i*STEP for i in range(8)])
            self.assertIs(observations[4].source, shifted.weather[4])
            self.assertEqual(constant_readings(observations, "temp_c", STEP)[0].count, 8)
            retained = network["Other"].observations
            self.assertEqual([r.source.line for r in retained], [2,3,5,6,7])
            self.assertEqual([r.conflicting_time for r in retained], [False,False,False,True,True])
            self.assertEqual([r.count for r in constant_readings(retained, "temp_c", STEP)], [2])
            return []

        analyze_pack(Pack([shifted, replay], ""), [inspect])
