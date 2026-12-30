"""Seven local days of hourly marine forecasts for the FishLab trip planner."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
from urllib.parse import urlencode

# Same (longitude, latitude) and sequence as trip.js. The API returns sea cells
# near these points; the raw response preserves the actual grid coordinates.
SITES = {
    'kr-west': (126.08, 35.79), 'kr-east': (129.53, 36.12),
    'kr-south': (128.52, 34.58), 'kr-jeju': (126.19, 33.40),
    'fukui': (135.63, 35.65), 'miyagi': (141.38, 38.29), 'osaka': (135.12, 34.44),
}
# Broad validation bounds, not species preferences.
FIELDS = {
    'temp': ('sea_surface_temperature', '°C', -3, 45),
    'speed': ('ocean_current_velocity', 'm/s', 0, 12),
    'direction': ('ocean_current_direction', '°', 0, 360),
    'level': ('sea_level_height_msl', 'm', -15, 15),
    'wave': ('wave_height', 'm', 0, 40),
}


def source_url(waves=True):
    query = {
        'latitude': ','.join(str(lat) for lon, lat in SITES.values()),
        'longitude': ','.join(str(lon) for lon, lat in SITES.values()),
        'hourly': ','.join(name for k, (name, *_) in FIELDS.items() if waves or k!='wave'),
        'forecast_days': 8, 'timezone': 'Asia/Seoul', 'cell_selection': 'sea',
        'wind_speed_unit': 'ms',
    }
    return 'https://marine-api.open-meteo.com/v1/marine?' + urlencode(query, safe=',')


def within(value, low, high):
    return type(value) in (int, float) and low <= value <= high


def wave_samples(values, count, unit='m'):
    """Significant wave height is optional. Do not turn missing samples into calm seas."""
    _, expected, low, high = FIELDS['wave']
    if unit != expected or not isinstance(values, list) or len(values) != count:
        return [None]*count
    return [v if within(v, low, high) else None for v in values]


def normalize(day: date, blocks):
    """Keep missing samples as null. Day 8 supplies day 7's closing midnight."""
    if not isinstance(blocks, list) or len(blocks) != len(SITES):
        raise ValueError('출조 예보 지점 수 오류')
    start = datetime.combine(day, datetime.min.time())
    hours = [(start + timedelta(hours=i)).isoformat(timespec='minutes') for i in range(8*24)]
    result = {}
    for i, (site, (lon, lat)) in enumerate(SITES.items()):
        block = blocks[i]
        if (not isinstance(block, dict) or block.get('location_id', 0) != i
                or not within(block.get('longitude'), lon-.1, lon+.1)
                or not within(block.get('latitude'), lat-.1, lat+.1)):
            raise ValueError(f'{site} 출조 예보 격자 위치 오류')
        hourly, units = block.get('hourly'), block.get('hourly_units')
        if (block.get('utc_offset_seconds') != 32400 or block.get('timezone') != 'Asia/Seoul'
                or not isinstance(hourly, dict) or hourly.get('time') != hours
                or not isinstance(units, dict) or units.get('time') != 'iso8601'):
            raise ValueError(f'{site} 출조 예보 날짜 또는 현지 시각 오류')
        series = {}
        for key, (var, unit, low, high) in FIELDS.items():
            values = hourly.get(var)
            if key == 'wave':
                series[key] = wave_samples(values, len(hours), units.get(var))
                continue
            if (units.get(var) != unit or not isinstance(values, list) or len(values) != len(hours)
                    or any(v is not None and not within(v, low, high) for v in values)):
                raise ValueError(f'{site} {var} 출조 예보 단위·길이·범위 오류')
            series[key] = values
        result[site] = {
            hours[j][:10]: {key: values[j:j+25] for key, values in series.items()}
            for j in range(0, 7*24, 24)
        }
    if not any(v is not None for days in result.values() for row in days.values()
               for key, values in row.items() if key!='wave' for v in values):
        raise ValueError('출조 해양 예보 전부 결측')
    return result


def collect(day: date, dest: Path):
    """Persist the original response in the caller's new daily archive."""
    url = source_url()
    args = ['curl', '-fsS', '--max-time', '30', '--retry', '2']
    try:
        raw = subprocess.check_output([*args, url])
    except subprocess.CalledProcessError as exc:
        # If the provider rejects the combined request, retain the legacy feed.
        if exc.returncode != 22:
            raise
        url = source_url(waves=False)
        raw = subprocess.check_output(['curl', '-fsS', '--max-time', '30', url])
    captured = datetime.now(timezone.utc).isoformat()
    with (dest / 'trip-marine.json').open('xb') as f:
        f.write(raw)
    with (dest / 'trip-marine-source.json').open('x', encoding='utf-8') as f:
        json.dump(dict(url=url, captured=captured, day=str(day)), f)
    return normalize(day, json.loads(raw))
