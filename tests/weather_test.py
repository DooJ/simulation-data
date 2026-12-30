"""공개 수집기의 증분 범위와 실패 시 보존 동작. 네트워크를 사용하지 않는다."""
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from collectors.weather import collect as feed


class Weather(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((feed.OUT / 'latest.json').read_bytes())
        self.today = date.fromisoformat(self.data['asOf'])

    def test_published_feed_matches_original_forecasts(self):
        feed.validate(self.data, feed.CITIES)
        feed.verify_history(self.data)
        self.assertEqual(self.data['forecasts'][str(self.today)], feed.forecast_inputs(self.data))

    def test_invalid_city_grid_or_observation_rejected(self):
        data = self.data
        temp = data['cities']['seoul']['rows'][-1]
        temp[2], original = 999, temp[2]
        with self.assertRaises(ValueError):
            feed.validate(data, feed.CITIES)
        temp[2] = original
        data['stations']['seoul'][str(self.today)] = [0, 10, 5, 0]
        with self.assertRaises(ValueError):
            feed.validate(data, feed.CITIES)
        del data['stations']['seoul'][str(self.today)]
        data['grid']['days'][-1][1] = 'abcd'
        with self.assertRaises(ValueError):
            feed.validate(data, feed.CITIES)

    def test_same_day_is_immutable_and_clock_cannot_go_back(self):
        with patch.object(feed, 'get', side_effect=AssertionError), patch.object(feed, 'write', side_effect=AssertionError):
            feed.run(True, self.today + feed.DAY)
            feed.run(False, self.today)
            with self.assertRaises(ValueError):
                feed.run(False, self.today - feed.DAY)

    def test_network_failure_keeps_last_publication(self):
        with patch.object(feed, 'get', side_effect=OSError), patch.object(feed, 'write', side_effect=AssertionError):
            with self.assertRaises(OSError):
                feed.run(False, self.today + feed.DAY)

    def test_storm_source_failure_keeps_its_original_date(self):
        old = self.data['tracks']
        with patch.object(feed, 'get', side_effect=OSError):
            self.assertEqual(feed.storms(old, self.today + feed.DAY), old)

    def test_late_gfs_cycle_and_incremental_analysis(self):
        old = self.data['grid']
        dates = []
        def fake(day, issue, lead):
            dates.append(day)
            return [str(day), lead]
        with patch.object(feed, 'get', side_effect=[OSError(), b'index']), \
                patch.object(feed.atmosphere, 'wind_span'), patch.object(feed.atmosphere, 'grid_day', fake):
            result = feed.grids(old, self.today, self.today + feed.DAY)
        self.assertEqual(result['firstLeadHours'], 6)
        self.assertEqual(result['days'][:-15], old['days'][:-14])
        self.assertEqual(sorted(dates), [self.today + i * feed.DAY for i in range(15)])

    def test_invalid_json_does_not_replace_published_file(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'latest.json'
            feed.write(path, self.data)
            with self.assertRaises(ValueError):
                feed.write(path, {'value': float('nan')})
            self.assertEqual(json.loads(path.read_text()), self.data)


if __name__ == '__main__':
    unittest.main()
