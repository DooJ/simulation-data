"""NOAA GFS 0.5° 격자에서 해면기압과 10 m 바람을 추출한다."""
import base64
from datetime import datetime, timedelta
import math
import struct
if __package__:
    from .sources import get
else:
    from sources import get

CELLS = 29 * 21

def cycle(valid, run, first_lead):
    # 수집일 00 UTC 회차가 아직 공개되지 않으면 앞선 회차에서 같은 유효 시각을 읽는다.
    lead = 0 if valid < run else 24 * (valid - run).days + first_lead
    return datetime.combine(valid, datetime.min.time()) - timedelta(hours=lead), lead


def gfs_url(valid, run, first_lead):
    base, lead = cycle(valid, run, first_lead)
    return (f'https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{base:%Y%m%d}/{base:%H}/atmos/'
            f'gfs.t{base:%H}z.pgrb2.0p50.f{lead:03d}')


def first_message(data):
    if data[:4] != b'GRIB' or data[7] != 2:
        raise ValueError(f'not a GRIB2 message: {data[:30]!r}')
    n = int.from_bytes(data[8:16], 'big')
    if n > len(data) or n < 24 or data[n-4:n] != b'7777':
        raise ValueError(f'truncated message: bytes={len(data)} expected={n}')
    return data[:n]


def grid(data, valid, kind, run, first_lead):
    """Extract the target lattice from actual GFS grid nodes. No interpolation."""
    import eccodes as ec
    import numpy as np

    message = ec.codes_new_from_message(data)
    try:
        base, lead = cycle(valid, run, first_lead)
        checks = dict(dataDate=int(base.strftime('%Y%m%d')), dataTime=100*base.hour,
                      validityDate=int(valid.strftime('%Y%m%d')), validityTime=0,
                      forecastTime=lead, stepType='instant',
                      gridType='regular_ll', scanningMode=0, Ni=720, Nj=361,
                      latitudeOfFirstGridPointInDegrees=90, longitudeOfFirstGridPointInDegrees=0,
                      latitudeOfLastGridPointInDegrees=-90, longitudeOfLastGridPointInDegrees=359.5,
                      iDirectionIncrementInDegrees=.5, jDirectionIncrementInDegrees=.5,
                      numberOfMissing=0, shortName=kind, discipline=0)
        if kind == 'prmsl':
            checks.update(typeOfLevel='meanSea', units='Pa', parameterCategory=3, parameterNumber=1)
            factor, lo, hi = 100.0, 820.0, 1110.0
        elif kind in ('10u', '10v'):
            checks.update(typeOfLevel='heightAboveGround', level=10, units='m s**-1',
                          uvRelativeToGrid=0, parameterCategory=2,
                          parameterNumber=2 if kind == '10u' else 3)
            factor, lo, hi = 1.0, -120.0, 120.0
        else:
            raise ValueError(kind)
        for key, expected in checks.items():
            got = ec.codes_get(message, key)
            if got != expected:
                raise ValueError(f'{valid} {key}: {got} expected {expected}')
        # latitudes 60,...10 = indices 60,...160. longitudes 100,...170 = indices 200,...340.
        values = ec.codes_get_values(message).reshape((361, 720))[60:161:5, 200:341:5] / factor
        if values.shape != (21, 29) or not np.all((lo <= values) & (values <= hi)):
            raise ValueError(f'{valid} invalid grid')
        return [round(float(x), 1) or 0.0 for x in values.flat]
    finally:
        ec.codes_release(message)


def wind_span(idx):
    # Check that U and V are consecutive, then request both messages in one range.
    rows = idx.decode('ascii').splitlines()
    hit, = [i for i, row in enumerate(rows) if ':UGRD:10 m above ground:' in row]
    if ':VGRD:10 m above ground:' not in rows[hit+1]:
        raise ValueError('UGRD and VGRD not consecutive')
    start, mid, end = (int(row.split(':')[1]) for row in rows[hit:hit+3])
    if not (0 < start < mid < end and end-start < 900000):
        raise ValueError('unexpected U/V positions')
    return start, end-1


def split_pair(data):
    first = first_message(data)
    second = first_message(data[len(first):])
    if len(first) + len(second) != len(data):
        raise ValueError('unexpected GRIB2 messages')
    return first, second


def encode(values, wind):
    if len(values) != CELLS * (2 if wind else 1):
        raise ValueError('셀 수 오류')
    lo, hi = (-120, 120) if wind else (800, 1150)
    if not all(isinstance(x, (int, float)) and math.isfinite(x) and lo <= x <= hi for x in values):
        raise ValueError('단위, 결측 또는 유효 범위 오류')
    numbers = [round(x * 10) for x in values]
    return base64.b64encode(struct.pack(f'<{len(numbers)}h', *numbers)).decode('ascii')


def grid_day(day, as_of, first_lead):
    url = gfs_url(day, as_of, first_lead)
    idx = get(url + ".idx")
    lines = idx.splitlines()
    if b':PRMSL:mean sea level:' not in lines[0]:
        raise ValueError(f'{day} GFS 해면기압 메시지 불일치')
    end = int(lines[1].split(b':')[1]) - 1
    if not 0 < end < 600000:
        raise ValueError(f'{day} GFS 기압 길이 오류')
    pressure = get(url, (0, end))
    wind = get(url, wind_span(idx))
    u, v = split_pair(wind)
    slp = grid(first_message(pressure), day, 'prmsl', as_of, first_lead)
    east = grid(u, day, '10u', as_of, first_lead)
    north = grid(v, day, '10v', as_of, first_lead)
    wind_grid = [x for pair in zip(east, north, strict=True) for x in pair]
    return [encode(slp, False), encode(wind_grid, True)]
