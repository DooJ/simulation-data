import json
import unittest
from collectors.fish import collect as feed


class PublicFish(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(feed.OUT.read_bytes())

    def test_archive(self):
        self.assertEqual(json.loads(feed.validate(self.data)), self.data)

    def test_pre_evening_upgrade_only_for_legacy_marine_rows(self):
        from datetime import datetime, timedelta
        noon = datetime.fromisoformat('2026-12-30T12:51:00+09:00')
        early, evening = noon.replace(hour=16), noon.replace(hour=17, minute=0)
        row = {'temp':[14]*25}
        sites = {'kr-west':{'marine':{str(noon.date()):row}}, 'osaka':{'marine':{}}}
        record = dict(issuedAt=noon.isoformat(), trip={'sites':sites})
        self.assertTrue(feed.due(record, early))
        self.assertFalse(feed.due(record, noon))
        self.assertFalse(feed.due(record, early - timedelta(days=1)))
        sites['osaka']['marine'][str(noon.date())] = dict(row, wave=[None]*25)
        self.assertFalse(feed.due(record, early))
        self.assertTrue(feed.due(record, evening))
        record['issuedAt'] = evening.isoformat()
        self.assertFalse(feed.due(record, evening + timedelta(hours=1)))
        self.assertTrue(feed.due(record, early + timedelta(days=1)))
        sites['osaka']['marine'].clear()
        self.assertFalse(feed.due(record, evening + timedelta(hours=1)))
        sites['kr-west']['marine'].clear()
        record['issuedAt'] = noon.isoformat()
        self.assertFalse(feed.due(record, early))

    def test_wave_days_excludes_gaps_but_accepts_zero_and_optional_midnight(self):
        days = {'2026-12-30': {'wave': [0]*24+[None]}, '2026-12-31': {'wave': [None]+[1]*24},
                '2027-01-01': {'temp': [10]*25}}
        data = {'trip': {'sites': {'kr-west': {'marine': days}}}}
        self.assertEqual(feed.wave_days(data), {('kr-west', '2026-12-30')})

    def test_no_raw_reports(self):
        private = 'private-record-123'
        row = dict(id=private, place=private, url=private, fish='yellowtail', site='kr-east',
                   unit='individual', targeted=True, start=None, end=None, time=None, depthM=None)
        batch = dict(rows=[dict(row, caught=x) for x in (True, False, None)] +
                          [dict(row, unit='party', caught=True)],
                     sources={'kr':dict(accepted=4, scanned=4, errors=[private])}, day=self.data['day'])
        result = feed.aggregate(batch)
        self.assertNotIn(private, json.dumps(result))
        self.assertTrue(result['partial'])
        self.assertEqual([result['targets'][x] for x in ('yes','no','unknown')], [1,1,1])
        self.assertEqual(result['areas']['kr-east/yellowtail']['party']['yes'], 1)

    def test_reject_unexpected_payload(self):
        for key in ('forecasts','active','rows','author'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                feed.validate(dict(self.data, **{key: []}))
        self.data['trip']['logs']['targets']['url']='source'
        with self.assertRaises(ValueError):
            feed.validate(self.data)

    def test_annual_not_downgraded(self):
        def sample(q,kg):
            return dict(unit='kg',sites={'fukui':{'2025-11':kg}},quality={'fukui':{'2025-11':q}})
        out = feed.monthly(sample('annual', 1),sample('provisional', 0),'2026-01-01')
        self.assertEqual(out['sites']['fukui']['2025-11'], 1)
        with self.assertRaises(ValueError):
            feed.monthly({'sites':{}},sample('annual', 1),'2025-11-10')

    def test_hourly_waves(self):
        from datetime import datetime, timedelta
        marine = feed.trip_daily.trip_marine
        self.assertIn('wave_height', marine.source_url())
        start = datetime.fromisoformat('2026-12-30')
        times = [(start+timedelta(hours=h)).isoformat(timespec='minutes') for h in range(192)]
        blocks = [dict(location_id=i, latitude=y, longitude=x, timezone='Asia/Seoul',
                       utc_offset_seconds=32400, hourly_units={'time':'iso8601',
                       **{k:u for k,u,*_ in marine.FIELDS.values()}},
                       hourly={'time':times, **{k:[1]*192 for k,*_ in marine.FIELDS.values()}})
                  for i,(x,y) in enumerate(marine.SITES.values())]
        blocks[0]['hourly']['wave_height'][:4] = [0, None, -1, 1.75]
        blocks[1]['hourly_units']['wave_height'] = 'ft'
        blocks[2]['hourly'].pop('wave_height')
        result = marine.normalize(start.date(), blocks)
        self.assertEqual(result['kr-west']['2026-12-30']['wave'][:4], [0,None,None,1.75])
        for name in ('kr-east','kr-south'):
            self.assertEqual(result[name]['2026-12-30']['wave'], [None]*25)
            self.assertEqual(result[name]['2026-12-30']['temp'], [1]*25)
        self.assertEqual(result['osaka']['2027-01-05']['wave'], [1]*25)

    def test_public_wave_contract(self):
        site = self.data['trip']['sites']['osaka']
        row = {k:[1]*25 for k in ('temp','speed','level','direction')}
        site['marine'] = {self.data['day']:row}
        feed.validate(self.data)
        row['wave'] = [None, 0, .5] + [1]*22
        feed.validate(self.data)
        for bad in ([1]*24, [-1]*25, [False]*25, [100]*25):
            row['wave'] = bad
            with self.assertRaises(ValueError):
                feed.validate(self.data)

    def test_bad_marine(self):
        site = self.data['trip']['sites']['osaka']
        site['marine']={self.data['day']:{'temp':[55]*25}}
        with self.assertRaises(ValueError):
            feed.validate(self.data)

    def test_total_failure_keeps_old(self):
        with self.assertRaisesRegex(ValueError, 'no new'):
            feed.build(self.data, {}, {}, {}, dict(day=self.data['day'], receivedAt=self.data['issuedAt']),
                       feed.local(self.data['issuedAt']))

    def test_public_issuers_are_host_scoped(self):
        from unittest.mock import patch
        tls = feed.provider_tls
        for host, (name, fingerprint) in tls.ISSUERS.items():
            pem = (tls.DATA/name).read_text()
            self.assertEqual(tls.sha256(tls.ssl.PEM_cert_to_DER_cert(pem)).hexdigest(), fingerprint)
            with patch.dict(tls._bundles, {host:name}):
                self.assertIn('--cacert',tls.options('https://'+host+'/'))
                self.assertEqual(tls.options('https://'+host+'.example/'), [])
                self.assertEqual(tls.options('http://'+host+'/'), [])

    def test_fukui_reuses_only_complete_annual_releases(self):
        from datetime import date
        from unittest.mock import patch
        src = feed.live_actual
        index = ('href="gyokaikyou_12.pdf"><b>2025年 年報'
                 'href="gyokaikyou_13.html"><b>2026年2月号').encode()
        months = {f'2025-{m:02}' for m in range(1,13)}
        cached = dict(quality={'fukui':dict.fromkeys(months,'annual')},
                      sites={'fukui':dict.fromkeys(months, 0)})
        def run(day):
            with patch.object(src,'request',return_value=index) as get, \
                 patch.object(src,'fukui_month',return_value=13), \
                 patch.object(src,'fukui_year',return_value=[1]*12):
                rows = list(src.fukui(day, lambda *args: None, cached))
                self.assertEqual(rows[-1], ('fukui','2026-01',13,'provisional'))
                return get.call_count
        self.assertEqual(run(date(2026,2,2)), 2)
        self.assertEqual(run(date(2026,3,1)), 3)
        cached['quality']['fukui']['2025-01']='partial'
        self.assertEqual(run(date(2026,2,2)), 3)
