"""Exercise live sources without updating any published snapshot or private app."""
from datetime import date, datetime
import json
import sys


def weather():
    from collectors.weather import collect as feed
    old = json.loads((feed.OUT / 'latest.json').read_bytes())
    today = datetime.now(feed.KST).date()
    data = feed.download(old, date.fromisoformat(old['asOf']), today)
    feed.validate(data, feed.CITIES)
    print('weather', data['asOf'], len(data['cities']), 'cities, GFS lead', data['grid']['firstLeadHours'])


def fish():
    from collectors.fish import collect as feed
    old = json.loads(feed.OUT.read_bytes())
    today = datetime.now(feed.LOCAL).date()
    data = feed.collect(old, today)
    feed.validate(data)
    print('fish', data['day'], data['status']['observations'], 'missing',
          data['status']['inputs'], data['status']['actual'], data['trip']['errors'])
    print('reports', data['trip']['logs']['sources'])


def earthquake():
    from collectors.earthquake import collect as feed
    data = json.loads(feed.LATEST.read_bytes())
    today = datetime.now(feed.KST).date()
    last = today - feed.DAY
    first = max(feed.START, today - 32*feed.DAY)
    query = feed.urlencode(dict(startTm=first, endTm=last, startSize='', dpType='a', xls=1))
    rows = feed.parse_catalog(feed.fetch(f'{feed.KMA}?{query}'), first, last)
    jp = last - feed.DAY
    lines = feed.daily_lines(feed.fetch(f'{feed.JMA}/{jp:%Y%m%d}.html'), jp)
    events = sum(feed.daily_record(line, jp) is not None for line in lines)
    print('earthquake', today, 'KMA last 32 days', len(rows), 'JMA', jp, events)
    for country in ('kr', 'jp'):
        feed.update_gnss(next(site for site in data['gnss'] if site['country']==country), last)


if __name__=='__main__':
    {'weather':weather, 'fish':fish, 'earthquake':earthquake}[sys.argv[1]]()
