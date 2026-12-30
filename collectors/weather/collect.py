"""한국·일본 18개 도시의 현지 일자료, 기상장과 공개 예보를 수집한다."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import time
import zipfile

if __package__:
    from . import atmosphere, ifs, observations, seasonal, tracks, weather
    from .sources import get
    from .validation import validate
else:
    sys.dont_write_bytecode = True
    import atmosphere, ifs, observations, seasonal, tracks, weather
    from sources import get
    from validation import validate


HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / 'public/weather'
CITIES = json.loads((HERE / 'cities.json').read_text())
FIRST = date(2026, 12, 1)
DAY = timedelta(days=1)
KST = timezone(timedelta(hours=9))
NETWORK = (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError, IndexError)


def cities(old, previous, today):
    # 매월 경계와 ERA5의 발표 지연을 고려해 끝부분을 다시 받는다.
    start, end = max(FIRST, previous - 14 * DAY), today + 13 * DAY
    fc_start = today - 10 * DAY
    raw = get(weather.url_for(CITIES, fc_start, end, True))
    forecasts = weather.validate(CITIES, fc_start, end, json.loads(raw), True)
    archive = {c['id']: {} for c in CITIES}
    cursor = start
    while cursor < today:
        last = min(today - DAY, cursor + 26 * DAY)
        raw = get(weather.url_for(CITIES, cursor, last))
        blocks = weather.validate(CITIES, cursor, last, json.loads(raw))
        for city, block in zip(CITIES, blocks, strict=True):
            archive[city['id']].update(weather.rows(block))
        cursor = last  # 경계일 야간 최저를 다음 묶음에서 완성한다.
        if last == today - DAY:
            break
        time.sleep(3)
    result = {}
    for c, block in zip(CITIES, forecasts, strict=True):
        key = c['id']
        history = archive[key]
        until = max(d for d, v in history.items() if None not in v[:9])
        if until < max(old[key]['until'], str(today - 11 * DAY)):
            raise ValueError(f'{key} ERA5 갱신 지연')
        fc = dict(weather.rows(block, True))
        rows = old[key]['rows'][:(start - FIRST).days]
        rows.extend(history[d] if d <= until else fc[d] for d in weather.dates(start, end))
        result[key] = dict(until=until, rows=rows)
    return result


def grids(old, previous, today):
    for lead in (0, 6, 12, 18):
        try:
            url = atmosphere.gfs_url(today + 13 * DAY, today, lead)
            atmosphere.wind_span(get(url + '.idx'))
            break
        except NETWORK:
            continue
    else:
        raise ValueError('공개된 GFS 회차 없음')
    days = old['days'][:(previous - FIRST).days]
    dates = [previous + i * DAY for i in range((today - previous).days + 14)]
    with ThreadPoolExecutor(max_workers=3) as pool:
        days.extend(pool.map(lambda d: atmosphere.grid_day(d, today, lead), dates))
    return dict(firstLeadHours=lead, days=days)


def stations(old, previous, today):
    # 관측 발표가 늦어지거나 공휴일에 일부 지점이 누락되면 다음 수집 때 재시도한다.
    month = max(FIRST, previous - 7 * DAY).replace(day=1)
    while month < today:
        for key, code in observations.STATION.items():
            time.sleep(.4)
            try:
                raw = get(observations.source(code, month.year, month.month))
                readings = observations.parse(raw.decode(), code, month.year, month.month)
                old[key].update({d: v for d, v in readings.items() if '2026-12-17' <= d < str(today)})
            except NETWORK:
                print(f'관측 대기 {month:%Y-%m} {key}', flush=True)
        month = (month + 32 * DAY).replace(day=1)
    return old


def storms(old, today):
    try:
        raw = {key: get(url) for key, url in tracks.URLS.items()}
        result = tracks.build(raw)
        recent = [s for s in result['storms'] if s['points'][-1][0] >= 1767225600]
        index = {k: v for k, v in result['index'].items() if k >= '2026-01'}
        if max(index) < max(old['index']) or recent[-1]['points'][-1][0] < old['storms'][-1]['points'][-1][0]:
            raise ValueError('태풍 또는 RONI 지수의 수록 기간 축소')
        return dict(asOf=str(today), index=index, storms=recent)
    except NETWORK + (zipfile.BadZipFile,):
        print('태풍·RONI는 이전 수집본 유지', old['asOf'], flush=True)
        return old


def forecast_inputs(data):
    """기온·강수와 그날 공개된 재분석 경계를 고정해 중복 집계를 피한다."""
    today = date.fromisoformat(data['asOf'])
    month = (today.replace(day=28) + 4 * DAY).strftime('%Y-%m')
    result = {}
    for city, values in data['cities'].items():
        public = data['seasonal']['cities'][city][month]
        result[city] = dict(days=[v[:4] for v in values['rows'][-13:]],
                            until=values['until'], month=[public['temp'], public['precip']])
    return result


def refresh(old, today):
    previous = date.fromisoformat(old['asOf'])
    if previous >= today:
        if previous == today:
            return old
        raise ValueError('과거 예보로 돌아갈 수 없습니다.')
    return download(old, previous, today)


def download(old, previous, today):
    result = dict(schema=1, asOf=str(today), start=str(FIRST))
    print('도시 일예보 · ERA5 · ECMWF', today, flush=True)
    result['cities'] = cities(old['cities'], previous, today)
    raw = get(ifs.url(today, CITIES))
    means, ranges = ifs.parse(today, json.loads(raw), CITIES)
    result['ifs'] = dict(runs={**old['ifs']['runs'], str(today): means}, dailyRange={str(today): ranges})
    raw = get(seasonal.url(CITIES))
    result['seasonal'] = seasonal.convert(CITIES, json.loads(raw), today)
    print('GFS 바람·기압 · 지상 관측 · JMA 태풍 · NOAA RONI', flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        grid = pool.submit(grids, old['grid'], previous, today)
        actual = pool.submit(stations, old['stations'], previous, today)
        result['tracks'] = storms(old['tracks'], today)
        result['grid'], result['stations'] = grid.result(), actual.result()
    result['forecasts'] = old['forecasts'] | {str(today): forecast_inputs(result)}
    return result


def write(path, obj):
    encoded = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n'
    if len(encoded.encode()) > 25 * 1024**2:
        raise ValueError('발행 자료 크기 초과')
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(encoded)
    temp.replace(path)


def archive_entry(data):
    key = data['asOf']
    return {
        'daily': {k: c['rows'][-14:] for k, c in data['cities'].items()},
        'seasonal': data['seasonal']['cities'],
        'ifs': data['ifs']['runs'][key],
        'dailyRange': data['ifs']['dailyRange'][key],
    }


def verify_history(data):
    saved = {}
    for path in sorted((OUT / 'history').glob('????-??.json')):
        records = json.loads(path.read_text())
        for key, entry in records.items():
            if key[:7] != path.stem or key not in data['forecasts'] or entry['ifs'] != data['ifs']['runs'][key]:
                raise ValueError(f'{key} 보관 회차 불일치')
            for city, values in data['forecasts'][key].items():
                if values['days'] != [v[:4] for v in entry['daily'][city][1:]]:
                    raise ValueError(f'{key} {city} 최초 일예보 변경')
        saved.update(records)
    if saved.keys() != data['forecasts'].keys() or saved[data['asOf']] != archive_entry(data):
        raise ValueError('월별 자료와 발행본 불일치')


def run(check, today):
    path = OUT / 'latest.json'
    current = json.loads(path.read_text())
    validate(current, CITIES)
    verify_history(current)
    data = current if check else refresh(current, today)
    if data is not current:
        validate(data, CITIES)
        key = data['asOf']
        archive = OUT / 'history' / (key[:7] + '.json')
        records = json.loads(archive.read_text()) if archive.exists() else {}
        if key in records or data['forecasts'][key] != forecast_inputs(data):
            raise ValueError('발행 이력 불일치')
        records[key] = archive_entry(data)
        write(archive, records)
        write(path, data)
    print('weather', data['asOf'], len(data['cities']), 'cities', len(data['grid']['days']), 'days')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='저장되어 있는 자료만 검사')
    run(parser.parse_args().check, datetime.now(KST).date())
