"""발행 전과 오프라인 재검사 시 공통으로 점검할 항목."""
from base64 import b64decode
from datetime import date, timedelta


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(data, cities):
    key = data['asOf']
    today = date.fromisoformat(key)
    ids = {c['id'] for c in cities}
    size = (today - date(2026, 12, 1)).days + 14
    next_month = (today.replace(day=28) + timedelta(days=4)).strftime('%Y-%m')
    require(data['schema'] == 1 and data['start'] == '2026-12-01' and size >= 14, '날씨 형식 오류')
    require(data['seasonal']['asOf'] == key and data['tracks']['asOf'] <= key, '회차 오류')
    require(ids == data['cities'].keys() == data['stations'].keys(), '도시 수 오류')
    for city, values in data['cities'].items():
        require(len(values['rows']) == size and 1 <= (today-date.fromisoformat(values['until'])).days <= 11,
                f'{city} 날짜 오류')
        for row in values['rows']:
            require(len(row) in (10, 12) and -80 <= row[0] <= row[2] <= row[1] <= 65 and
                    min(row[3:7]) >= 0 and 0 <= row[7] <= 360 and 800 < row[8] < 1150, f'{city} 일자료 오류')
        for row in values['rows'][-14:]:
            require(0 <= row[10] <= 100 and 0 <= row[11] <= 99, f'{city} 공개 예보 오류')
        require(next_month in data['seasonal']['cities'][city], f'{city} 월 전망 누락')
        mean = data['ifs']['runs'][key][city]
        bounds = data['ifs']['dailyRange'][key][city]
        require(len(mean) == len(bounds) == 14 and
                all(b and -80 <= b[0] <= v <= b[1] <= 65 for b, v in zip(bounds, mean)), f'{city} IFS 누락')
        for d, (low, high, avg, rain) in data['stations'][city].items():
            require(d < key and -80 <= low <= avg <= high <= 65 and (rain is None or 0 <= rain <= 3000),
                    f'{city} 지상 관측 오류')
    require(data['grid']['firstLeadHours'] in (0, 6, 12, 18) and len(data['grid']['days']) == size, 'GFS 날짜 오류')
    for pressure, wind in data['grid']['days']:
        require(len(b64decode(pressure, validate=True)) == 1218 and
                len(b64decode(wind, validate=True)) == 2436, '격자 크기 오류')
    ids = set(ids)
    storms = data['tracks']['storms']
    require(storms and len(storms) == len({s['id'] for s in storms}) and
            all(s['points'] for s in storms) and data['tracks']['index'], '태풍·RONI 자료 오류')
    require(key in data['forecasts'], '발행일 자료 누락')
    for d, cities in data['forecasts'].items():
        require(data['start'] <= d <= key and ids == cities.keys() == data['ifs']['runs'][d].keys(), '발행 회차 오류')
        for city, row in cities.items():
            require(1 <= (date.fromisoformat(d)-date.fromisoformat(row['until'])).days <= 11 and
                    len(row['days']) == 13 and -80 <= row['month'][0] <= 65 and row['month'][1] >= 0 and
                    all(-80 <= lo <= temp <= hi <= 65 and rain >= 0 for lo, hi, temp, rain in row['days']),
                    f'{city} 발행 이력 오류')
