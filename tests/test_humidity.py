import unittest
from datetime import datetime, timedelta

from humidity import check_humidity
from pipeline import SensorSeries
from readers import Observation, WeatherRow


def detect(values, rain, minutes=10, gap=None, conflict=None):
    interval = timedelta(minutes=minutes)
    observations = []
    for i, (value, amount) in enumerate(zip(values, rain)):
        t = datetime(2031, 8, 1) + i * interval
        if i != gap:
            source = WeatherRow(i+2, t, {"rh_pct": value, "rain_mm": amount})
            observations.append(Observation(source, t, i == conflict))
    series = SensorSeries({}, interval, tuple(observations))
    return list(check_humidity({"Test": series}))


class TestHumidity(unittest.TestCase):
    def test_genuine_saturation_and_small_overshoots(self):
        for values, rain in [([100]*90, [0.2]*90), ([100]*90,[0]*90),
                             ([100,100,101]*30, [0.2,0,0]*30),
                             ([101]*90,[0]*90), ([102]*90,[None]*90)]:
            self.assertFalse(detect(values, rain))

    def test_duration_and_continuity(self):
        self.assertFalse(detect([103]*36,[0]*36))
        self.assertEqual(len(detect([103]*37,[0]*37)),1)
        self.assertEqual(len(detect([103]*25,[0]*25,minutes=15)),1)
        self.assertFalse(detect([103]*37,[0]*37,gap=18))
        self.assertFalse(detect([103]*37,[0]*37,conflict=18))

    def test_dry_corroboration_and_rainy_shoulders(self):
        values = [100]*60 + [103]*37 + [100]*60
        rain = [0.2]*len(values)
        self.assertFalse(detect(values,rain))
        rain[70:77] = [0]*7
        flag, = detect(values,rain)
        self.assertEqual(flag.start_utc,"2031-08-01 10:00")
        self.assertEqual(flag.end_utc,"2031-08-01 16:00")

