import unittest
from datetime import datetime, timedelta

from pipeline import SensorSeries
from readers import Observation, WeatherRow
from temperature import check_temperatures


def series(values, lat=40, minutes=10, gap=None, conflict=None):
    interval = timedelta(minutes=minutes)
    rows = []
    for i, value in enumerate(values):
        time = datetime(2032, 4, 1) + interval * i
        if i != gap:
            source = WeatherRow(i+2, time, {"temp_c": str(value)})
            rows.append(Observation(source, time, i == conflict))
    return SensorSeries({"lat": lat, "lon": -105}, interval, tuple(rows))


class TestTemperature(unittest.TestCase):
    def test_spike_boundaries_and_false_positives(self):
        for values, kwargs, expected in [
            ([10,20,12], {}, 1), ([12,2,10], {}, 1),
            ([10,19.9,12], {}, 0), ([10,22,12.1], {}, 0),
            ([10,19,20], {}, 0), ([10,20,10], {"minutes":15}, 0),
            ([10,10,20,10], {"gap":1}, 0), ([10,20,10], {"conflict":0}, 0),
            ([10,None,10], {}, 0)]:
            with self.subTest(values=values, kwargs=kwargs):
                flags, _ = check_temperatures({"X":series(values, **kwargs)})
                self.assertEqual(len(flags), expected)

    def test_freeze_requires_corroboration(self):
        ramp = [i/3 for i in range(37)]
        for other, expected in [
            (series(ramp,40.2),1), (series(ramp,43),0), (series(ramp[:20]),0),
            (series(list(reversed(ramp))),0), (series([2]*36+[12]),0)]:
            network = {"X":series([1]*37),"A":series(ramp,40.1),"B":other}
            flags, review = check_temperatures(network)
            self.assertEqual(sum(f.station_id=="X" for f in flags),expected)
            self.assertEqual(any(msg.startswith("X ") for msg in review),not expected)

    def test_freeze_boundaries(self):
        for target, expected in [(series([2]*36),False), (series([2]*37),True),
                                 (series([2]*25,minutes=15),True),
                                 (series([2]*38,gap=19),False),
                                 (series([2]*38,conflict=19),False)]:
            flags, review = check_temperatures({"X":target})
            self.assertFalse(flags)
            self.assertEqual(bool(review),expected)
