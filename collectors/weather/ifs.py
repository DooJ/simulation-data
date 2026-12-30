"""Open-Meteo 고정 ECMWF IFS 회차의 기온."""
import datetime as dt
import math
from urllib.parse import urlencode

DAY = dt.timedelta(days=1)
HOUR = dt.timedelta(hours=1)
MODEL = 'ecmwf_ifs'
ENDPOINT = 'https://single-runs-api.open-meteo.com/v1/forecast'
def url(issue, cities):
    params = {
        'latitude': ','.join(str(c['lat']) for c in cities),
        'longitude': ','.join(str(c['lon']) for c in cities),
        'models': MODEL, 'hourly': 'temperature_2m',
        'run': f'{issue - DAY}T00:00', 'timezone': 'Asia/Seoul', 'forecast_days': 15,
    }
    return ENDPOINT + '?' + urlencode(params, safe=',:')


def parse(issue, blocks, cities):
    if not isinstance(blocks, list) or len(blocks) != len(cities):
        raise ValueError('도시 수 불일치')
    # 00 UTC 회차는 KST 자정부터 시작하지 않아 daily를 직접 요청할 수 없다.
    # 총 360개 정시 자료에서 첫 15시간과 마지막 9시간을 제외한다.
    origin = dt.datetime.combine(issue - DAY, dt.time(9))
    expected = [(origin + i * HOUR).isoformat(timespec='minutes') for i in range(360)]
    result, ranges = {}, {}
    for i, (city, block) in enumerate(zip(cities, blocks, strict=True)):
        if (block.get('location_id', 0) != i or abs(block['latitude'] - city['lat']) >= .2
                or abs(block['longitude'] - city['lon']) >= .2):
            raise ValueError(f"{city['id']} 좌표 불일치")
        hourly = block['hourly']
        temps = hourly['temperature_2m']
        if (block['utc_offset_seconds'] != 32400 or block['hourly_units']['temperature_2m'] != '°C'
                or hourly['time'] != expected or len(temps) != len(expected)):
            raise ValueError(f"{city['id']} 시각 또는 단위 불일치")
        means, bounds = [], []
        for start in range(15, 15 + 14 * 24, 24):
            values = temps[start:start + 24]
            complete = all(v is not None and math.isfinite(v) for v in values)
            means.append(round(math.fsum(values) / 24, 2) if complete else None)
            bounds.append([min(values), max(values)] if complete else None)
        result[city['id']] = means
        ranges[city['id']] = bounds
    if not any(v is not None for row in result.values() for v in row):
        raise ValueError('전체 기온 결측')
    return result, ranges
