"""Bounded, read-only daily requests and source validation for public outing reports."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from hashlib import sha256
from math import isfinite
import re
import subprocess
import provider_tls
import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from readings import LOCAL

AGENT = 'FishLab/1.0'
HOSTS = {
    'kr': ('us-in.io', 'www.dinak.co.kr'),
    'season': ('m.fishingseasons.co.kr',),
    'jp': ('tsurinews.jp',),
    'park': ('minnaga.com', 'amagasaki-uoturikouen.com'),
}
SITES = {'kr': ('kr-west', 'kr-east', 'kr-south', 'kr-jeju'), 'jp': ('fukui', 'osaka', 'miyagi')}
FISH = ('yellowtail', 'jack', 'mackerel', 'bream')


def host_for(source, url):
    parts = urlsplit(url)
    if (parts.scheme != 'https' or parts.netloc not in HOSTS[source] or len(url) > 1024
            or parts.fragment or any(x.isspace() for x in url)):
        raise ValueError('허용되지 않은 조행 출처')
    return parts.netloc


def request(url):
    # No cookies, cross-host redirects, browser profile or response bodies on disk.
    # The park lists its aggregate tables over HTTP. These never train individual forecasts.
    park = re.fullmatch(r'http://amagasaki-uoturikouen\.com/fishing/[0-9]{8}\.html', url)
    res = subprocess.run(['curl', '-q', '--silent', '--globoff', '--proto', '=http' if park else '=https',
                          '--user-agent', AGENT, '--connect-timeout', '5', '--max-time', '12',
                          '--max-filesize', '4194304', '--write-out', '%{http_code}', *provider_tls.options(url), '--', url],
                         stdout=subprocess.PIPE, timeout=18, check=True)
    return int(res.stdout[-3:]), res.stdout[:-3]


class Fetch:
    def __init__(self, source):
        self.source = source
        self.rules = {}
        self.deadline = time.monotonic() + 240
        self.count = {}
        self.after = {}

    def __call__(self, url):
        host = host_for(self.source, url)
        if host not in self.rules:
            self.rules[host] = None
            code, body = request('https://' + host + '/robots.txt')
            if code not in (200, 404, 410):
                raise OSError('robots unavailable')
            rules = RobotFileParser()
            rules.parse(body.decode('utf-8-sig', 'replace').splitlines() if code == 200 else [])
            self.rules[host] = rules
        rules = self.rules[host]
        if rules is None or not rules.can_fetch(AGENT, url):
            raise PermissionError('automated access unavailable')
        wait = self.after.get(host, 0) - time.monotonic()
        if self.count.get(host, 0) >= 20 or time.monotonic()+max(0, wait) >= self.deadline:
            raise TimeoutError('daily request budget')
        if wait > 0:
            time.sleep(wait)
        self.count[host] = self.count.get(host, 0) + 1
        rate = rules.request_rate(AGENT)
        pace = rate.seconds / rate.requests if rate and rate.requests > 0 else 0
        self.after[host] = time.monotonic() + max(1, rules.crawl_delay(AGENT) or 0, pace)
        code, body = request(url)
        if code == 302 and re.fullmatch(r'https://amagasaki-uoturikouen\.com/fishing/[0-9]{8}\.html', url):
            code, body = request(url.replace('https:', 'http:', 1))
        if code in (403, 429):
            self.rules[host] = None
        if code != 200 or not body:
            raise OSError('unavailable HTTP ' + str(code))
        return body


def normalize(source, day, obj):
    country = 'kr' if source in ('kr','season') else 'jp'
    url = obj['url']
    host_for(source, url)
    when = date.fromisoformat(obj['date'])
    published = date.fromisoformat(obj['published']) if obj.get('published') else None
    if when > day or (published and not when <= published <= day):
        raise ValueError('출조일·공개일 오류')
    site, fish = obj.get('site'), obj['fish']
    caught, unit = obj['caught'], obj['unit']
    if (fish not in FISH or (site is not None and site not in SITES[country])
            or (caught is not None and type(caught) is not bool)
            or unit not in ('individual', 'party', 'facility')
            or (source == 'park' and unit != 'facility')):
        raise ValueError('조행 항목 오류')
    place = ' '.join((obj.get('place') or '').split())
    if len(place) > 120 or re.search(r'\d{2,3}-\d{3,4}-\d{4}|https?://|@', place):
        raise ValueError('장소 항목 오류')
    if not place:
        site = None
    period = obj.get('period') or obj.get('slot')
    if period not in ('오전','오후','낮','밤','저녁','야간','새벽'):
        period = None
    times = {key: obj.get(key) for key in ('start', 'end', 'time')}
    for x in times.values():
        if x is not None and not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', x):
            raise ValueError('조행 시각 오류')
    if caught is not True:
        times['time'] = None
    lo, hi = obj.get('depthM'), obj.get('depthMaxM')
    for depth in (lo, hi):
        if depth is not None and (type(depth) not in (float, int) or not isfinite(depth)
                                  or not 0 < depth <= 500):
            raise ValueError('공략 수심 오류')
    if hi is not None and (lo is None or hi < lo):
        raise ValueError('공략 범위 오류')
    # A result, outing date, time and place can all be corrected on the same post.
    identity = '\n'.join([source, url, fish, str(obj.get('slot') or '')])
    return dict(id=sha256(identity.encode()).hexdigest(), country=country, unit=unit,
                targeted=unit=='individual' and obj.get('targeted',True) is True,
                url=url, date=str(when), published=str(published) if published else None,
                place=place or None, site=site, fish=fish, caught=caught, period=period,
                depthM=lo, depthMaxM=hi, **times)


def collect(day, sources=None, fetcher=Fetch):
    if sources is None:
        import log_kr, log_jp, log_park, log_season
        sources = dict(kr=log_kr.collect, jp=log_jp.collect, park=log_park.collect, season=log_season.collect)
    rows, status = {}, {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {key: pool.submit(fn, day, fetcher(key)) for key, fn in sources.items()}
        for key, job in jobs.items():
            errors, scanned, accepted = [], 0, 0
            try:
                feed = job.result()
                scanned = int(feed['scanned'])
                errors = list(feed['errors'])
                clashes = set()
                for obj in feed['rows']:
                    try:
                        row = normalize(key, day, obj)
                    except (KeyError, TypeError, ValueError, AttributeError):
                        errors.append('bad-row')
                        continue
                    k = row['id']
                    if k in clashes or rows.get(k) == row:
                        continue
                    if k in rows:
                        clashes.add(k)
                        del rows[k]
                        accepted -= 1
                        errors.append('ambiguous')
                        continue
                    rows[k] = row
                    accepted += 1
            except Exception as exc:
                errors.append(type(exc).__name__)
            status[key] = dict(scanned=scanned, accepted=accepted, errors=errors)
    return dict(day=str(day), receivedAt=datetime.now(LOCAL).isoformat(),
                sources=status, rows=list(rows.values()))
