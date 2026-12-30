"""Open-Meteo ECMWF SEAS5 월전망."""
import math
from datetime import date
from urllib.parse import urlencode

SOURCE = 'https://seasonal-api.open-meteo.com/v1/seasonal'
MODEL = 'ecmwf_seas5_ensemble_mean'
# Open-Meteo converts the SEAS5 precipitation rate to mm over the month.
FIELDS = {
    'temperature_2m_mean': ('temp', '°C'),
    'precipitation_mean': ('precip', 'mm'),
    'temperature_2m_anomaly': ('tempAnomaly', 'K'),
    'precipitation_anomaly': ('precipAnomaly', 'mm'),
}


def url(cities):
    return SOURCE + '?' + urlencode({
        'latitude': ','.join(str(c['lat']) for c in cities),
        'longitude': ','.join(str(c['lon']) for c in cities),
        'monthly': ','.join(FIELDS),
        'forecast_days': 217,
        'models': MODEL,
    }, safe=',')


def monthly_values(response, asof):
    months = response['monthly']
    units = response['monthly_units']
    times = months['time']
    if (response['utc_offset_seconds'] != 0 or units['time'] != 'iso8601'
            or times != sorted(set(times))):
        raise ValueError('Unexpected SEAS5 calendar')
    for key, (_, unit) in FIELDS.items():
        if units[key] != unit or len(months[key]) != len(times):
            raise ValueError('Unexpected monthly units or length for ' + key)
    values = {}
    for i, label in enumerate(times):
        when = date.fromisoformat(label)
        lead = (when.year - asof.year) * 12 + when.month - asof.month
        key = when.strftime('%Y-%m')
        # 한일 시각 월초 00~08시의 UTC 응답은 전월부터 시작할 수 있다.
        if asof.day == 1 and i == 0 and when.day == 1 and lead == -1:
            continue
        # 월말에 217일을 요청하면 빈 여덟 번째 달이 응답 끝에 포함될 수 있다.
        if (when.day == 1 and lead == 7 and i == len(times) - 1
                and all(months[field][i] is None for field in FIELDS)):
            continue
        if when.day != 1 or lead < 0 or lead >= 7:
            raise ValueError('Unexpected monthly target ' + label)
        record = {field: months[name][i] for name, (field, _) in FIELDS.items()}
        # Skip a month if either main field is missing. Null anomalies stay null.
        if record['temp'] is None or record['precip'] is None:
            continue
        if any(type(v) not in (float, int) or not math.isfinite(v)
               for v in record.values() if v is not None) or record['precip'] < 0:
            raise ValueError('Invalid monthly weather values on ' + label)
        values[key] = record
    return values


def convert(cities, response, asof):
    rows = [response] if isinstance(response, dict) else response
    if len(rows) != len(cities):
        raise ValueError('Missing or extra locations in the SEAS5 response')
    data = {}
    for i, (city, row) in enumerate(zip(cities, rows)):
        # A grid point need not be at the exact coordinates of the city.
        if (row.get('location_id', 0) != i or city['id'] in data
                or not abs(row['latitude'] - city['lat']) <= 0.6
                or not abs(row['longitude'] - city['lon']) <= 0.6):
            raise ValueError('Unexpected grid point for ' + city['id'])
        data[city['id']] = monthly_values(row, asof)
    if not any(data.values()):
        raise ValueError('SEAS5 has no usable months')
    return {'model': 'ECMWF SEAS5', 'asOf': asof.isoformat(), 'cities': data}
