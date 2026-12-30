from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
import subprocess
ROOT = Path(__file__).resolve().parents[1]
DAP = 'https://tds.hycom.org/thredds/dodsC/'
ARCHIVE = 'https://data.hycom.org/datasets/'
GOFS = 'GLBy0.08/expt_93.0'
ESPC = 'ESPC-D-V02'
UTC = timezone.utc
LOCAL = timezone(timedelta(hours=9))
ORIGIN = datetime(2000, 1, 1, tzinfo=UTC)
POINTS = {'west': (32.36, 125.04), 'tsushima': (33.52, 128.48), 'kuroshio': (32.52, 137.04)}
GATES = {k: v['gate'] for k, v in json.loads((ROOT / 'data/front-zones.json').read_text())['sites'].items()}
GATES['fukui'] = 'tsushima'

def files(day):
    if day <= date(2024, 9, 4):
        return {'uv': f'{ARCHIVE}{GOFS}/data/hindcasts/{day.year}/hycom_glby_930_{day:%Y%m%d}12_t000_uv3z.nc'}
    base = f'{ARCHIVE}{ESPC}/data/archive/{day.year}/US058GCOM-OPSnce.espc-d-031-hycom_fcst_glby008_'
    return {c: f'{base}{day:%Y%m%d}12_t0000_{c}3z.nc' for c in 'uv'}

def modified(headers, day):
    times = []
    for url in files(day).values():
        h = headers.get(url, '')
        stamp = re.search(r'^last-modified: (.+)$', h, re.I | re.M)
        if not re.match(r'HTTP/\S+ 200\b', h) or not stamp or 'application/x-netcdf' not in h:
            return None
        t = parsedate_to_datetime(stamp[1].strip())
        if t.tzinfo is None or t < datetime(day.year, day.month, day.day, 12, tzinfo=UTC):
            return None
        times.append(t.astimezone(UTC))
    return max(times)  # ESPC는 동향·북향의 두 파일이 모두 있어야 한다.

def index_range(coords):
    a, *others = sorted(set(coords))
    if not others:
        return str(a)
    step = others[0] - a if len(others) == 1 else 1
    return f'{a}:{step}:{others[-1]}'

def requests(plan):
    for _, sites, days in plan:
        lat = index_range(round((POINTS[GATES[s]][0] + 80) / .04) for s in sites)
        lon = index_range(round(POINTS[GATES[s]][1] / .08) for s in sites)
        for day in days:
            for channels, url in files(day).items():
                query = ','.join(f'water_{c}[0][0][{lat}][{lon}]' for c in channels)
                # 집계 시계열 대신 수정 시각을 확인한 개별 t000 원파일에서 바로 읽는다.
                dataset = url.removeprefix('https://data.hycom.org/')
                yield day, sites, channels, url, DAP + dataset + '.ascii?' + query

def fetch(plan):
    raw, headers = {}, {}
    rows = list(requests(plan))
    # 전지구 파일은 한 개당 1 GB 이상이다. 원서버에서 본문 대신 수정 날짜 헤더만 받는다.
    urls = [url for _, _, _, url, _ in rows]
    for start in range(0, len(urls), 16):
        batch = urls[start:start+16]
        result = subprocess.check_output(['curl', '-sSI', '--max-time', '25', '--write-out',
                                          '%{url_effective}\n---\n', *batch]).decode()
        for record, url in zip(result.split('\n---\n'), batch):
            if not record.endswith(url):
                raise ValueError('원자료 헤더와 요청 주소 불일치')
            headers[url] = record[:-len(url)].strip()
            if not re.match(r'HTTP/\S+ 200\b', headers[url]):
                raise SystemExit(f'해류 원파일을 아직 조회할 수 없습니다. {url}')

    def get(url):
        body = subprocess.check_output(['curl', '-fgLsS', '--max-time', '95', '--retry', '2', url])
        return url, body.decode()

    urls = [q for _, _, _, _, q in rows]
    urls += [q.split('.ascii?')[0] + '.das' for q in urls]
    with ThreadPoolExecutor(max_workers=3) as pool:
        raw.update(pool.map(get, urls))
    return raw, headers

def parse(body, desc, c, day, sites):
    if 'hours since 2000-01-01 00:00:00' not in desc:
        raise ValueError('시간 단위 확인 필요')
    attr = desc.split(f'    water_{c} {{')[1].split('}')[0]
    if not all(x in attr for x in ('units "m/s";', 'scale_factor 0.001;',
                                   'missing_value -30000;', 'add_offset 0.0;')):
        raise ValueError('유속 단위 확인 필요')

    def field(name):
        line = re.search(rf'^water_{c}\.{name}\[(\d+)\]\n(.*)$', body, re.M)
        values = [round(float(v), 4) for v in line[2].split(', ')]
        if len(values) != int(line[1]):
            raise ValueError('HYCOM 좌표 길이 불일치')
        return values

    if field('depth') != [0] or field('time') != [(day - ORIGIN.date()).days*24+12]:
        raise ValueError('HYCOM 수심 또는 시각 불일치')
    block = body.split(f'water_{c}.water_{c}[')[1].split('\n\n')[0]
    values = {int(j): list(map(int, vs.split(', ')))
              for j, vs in re.findall(r'^\[0\]\[0\]\[(\d+)\], (.*)$', block, re.M)}
    lat, lon = field('lat'), field('lon')
    for site in sites:
        y, x = POINTS[GATES[site]]
        value = values[lat.index(y)][lon.index(x)]
        if abs(value) < 10000:
            yield site, value / 1000

def build(raw, headers, plan):
    vectors, averaged = {}, set()
    for day, sites, channels, url, query in requests(plan):
        desc = raw[query.split('.ascii?')[0] + '.das']
        body = raw[query]
        if '} ' + url.removeprefix('https://data.hycom.org/') + ';' not in body:
            raise ValueError('응답의 원파일 불일치')
        for c in channels:
            # 일부 결측일은 전후 자료를 평균한 Float32 파일이다. 정시 표본과 섞지 않는다.
            if 'cell_methods "time: mean"' in desc:
                averaged.add(day)
                continue
            if f'Int16 water_{c}[' not in body:
                raise ValueError('유속 자료형 확인 필요')
            for site, value in parse(body, desc, c, day, sites):
                vectors.setdefault((site, day), {})[c] = value
    data, rejected = {}, []
    for issue, sites, days in plan:
        cutoff = datetime.combine(issue, datetime.min.time(), LOCAL) if issue else datetime.now(UTC)
        for site in sites:
            rows = data.setdefault(site, {})
            for day in days:
                vector = vectors.get((site, day), {})
                stamp = modified(headers, day)
                updated = stamp.isoformat().replace('+00:00', 'Z') if stamp else None
                if not stamp or stamp >= cutoff or len(vector) != 2:
                    reason = ('no timestamp' if not stamp else 'late' if stamp >= cutoff else
                              'time mean' if day in averaged else 'missing')
                    rejected.append(dict(site=site, day=str(day), updated=updated, reason=reason))
                    continue
                rows[str(day)] = dict(updated=updated, **vector)
    return dict(source='HYCOM GOFS 3.1 / ESPC-D-V02', unit='m/s', depthM=0, hourUTC=12,
                note='updated는 원파일별 HTTP 최종 수정 시각 중 가장 늦은 시각이며, 최초 공개나 실제 수신 기록은 아니다.',
                pointLatLon=POINTS, gate=GATES, sites=data, rejected=rejected)
