"""Offline checks for the public observations and the weekly incremental update."""
from datetime import date
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from collectors.earthquake import collect as feed


def kma(stamp, location="경주"):
    cells = ["1", stamp, "2.1", "8", "", "35.8 N", "129.3 E", location, "", ""]
    return ("<tbody><tr>" + "".join(f"<td>{s}</td>" for s in cells) + "</tr></tbody>").encode()


def jma(day, magnitude="5.2"):
    return f"{day:%Y %m %d} 09:00 12.0 38° 6.0'N 142° 51.6'E 23 {magnitude}"


class Earthquake(unittest.TestCase):
    def setUp(self):
        self.pkg = json.loads(feed.LATEST.read_bytes())

    def test_committed_feed_and_history(self):
        with patch.object(feed, "fetch", side_effect=AssertionError("network")), \
                patch("sys.argv", ["collect.py", "--check"]):
            feed.main()

    def test_reject_bad_catalogue_and_date(self):
        when = date(2026, 12, 27)
        rows = feed.parse_catalog(kma("2026/12/27 09:00:00"), when, when)
        self.assertEqual(rows[0][0], feed.midnight(when) + 32400)
        with self.assertRaises(ValueError):
            feed.parse_catalog(b"<tbody></tbody>", when, when)
        with self.assertRaises(ValueError):
            feed.parse_catalog(kma("2026/12/28 09:00:00"), when, when)
        with self.assertRaises(ValueError):
            feed.daily_record(jma(when), when + feed.DAY)
        with self.assertRaises(ValueError):
            feed.daily_lines(b"<pre>missing", when)

    def test_japan_territory_and_thresholds(self):
        when = date(2026, 12, 27)
        self.assertIsNone(feed.daily_record(jma(when, "2.9"), when))
        record = feed.daily_record(jma(when), when)
        self.assertEqual(record, [feed.midnight(when) + 32412, 38.1, 142.86, 5.2, 23])
        land = feed.LandMask(feed.HERE / "coasts.json")
        self.assertTrue(land.accepts(*record[1:3]))
        self.assertTrue(land.accepts(35.68, 139.69))
        self.assertFalse(land.accepts(35, 129.2))
        self.assertFalse(land.accepts(36, 150))

    def test_january_rollover_and_same_day_retry(self):
        # No KMA reports in early January. The December row must not be counted twice.
        previous = [feed.midnight(date(2026, 12, 31)) + 32400, 35.8, 129.3, 2.1, 8., "경주"]
        data = dict(kr=[previous], jp=[], near=[], gnss=self.pkg["gnss"],
                    krThrough="2026-12-31", jpThrough="2026-12-30")
        def fetch(url):
            if url.startswith(feed.KMA):
                return kma("2026/12/31 09:00:00")
            self.assertTrue(url.endswith("/20261231.html"))
            return f"<pre>{jma(date(2026, 12, 31))}</pre>".encode()
        with patch.object(feed, "fetch", side_effect=fetch) as get, patch.object(feed, "update_gnss"):
            feed.refresh(data, date(2027, 1, 2))
            feed.refresh(data, date(2027, 1, 2))
            self.assertEqual(get.call_count, 3)
        self.assertEqual(data["kr"], [previous])
        self.assertEqual(len(data["jp"]), 1)
        self.assertEqual(data["jp"], data["near"])

    def test_gnss_missing_measurements_are_not_interpolated(self):
        points = {n: (n * .001, n * -.002) for n in range(34)}
        self.assertEqual(feed.movements(points)[-1], [33*86400, 7., -14., 14., -28., 30., -60.])
        del points[3]
        self.assertEqual(feed.movements(points)[-1][-2:], [None, None])
        dates = feed.gnss_dates(self.pkg["gnss"])
        with patch("builtins.print"), patch.object(feed, "fetch", side_effect=subprocess.CalledProcessError(22, "curl")):
            feed.refresh(self.pkg, date.fromisoformat(self.pkg["asOf"]))
        self.assertEqual(self.pkg["gnssByCountry"], dates)

    def test_partial_failure_does_not_replace_public_data(self):
        with TemporaryDirectory() as folder:
            dst = Path(folder) / "latest.json"
            initial = feed.LATEST.read_bytes()
            dst.write_bytes(initial)
            def broken(pkg, _):
                pkg["jp"].pop()
            with patch.object(feed, "LATEST", dst), patch.object(feed, "refresh", side_effect=broken), \
                    patch("sys.argv", ["collect.py"]), self.assertRaises(ValueError):
                feed.main()
            self.assertEqual(dst.read_bytes(), initial)

    def test_wrong_country_date_and_out_of_bounds_rows(self):
        self.pkg["gnssByCountry"]["kr"] = "2020-01-01"
        with self.assertRaises(ValueError):
            feed.validate(self.pkg)
        self.pkg["gnssByCountry"] = feed.gnss_dates(self.pkg["gnss"])
        self.pkg["jp"][-1][1] = 99
        with self.assertRaises(ValueError):
            feed.validate(self.pkg)


if __name__ == "__main__":
    unittest.main()
