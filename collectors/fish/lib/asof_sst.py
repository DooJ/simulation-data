from datetime import date, datetime, timedelta, timezone
import json
import math
import re
import struct
import subprocess
from yellow_sst import ROOT, POINTS, aggregate
from front_ocean import front
BASE = 'https://www.star.nesdis.noaa.gov/pub/sod/mecb/crw/data/5km/v3.1_op/nc/v1.0/daily/sst/'
URL = 'https://oceanwatch.pifsc.noaa.gov/erddap/griddap/CRW_sst_v3_1.dods?analysed_sst'
RAW = ROOT / 'raw/asof-sst'
ZONES = json.loads((ROOT / 'data/front-zones.json').read_text())['sites']
SITES = tuple(POINTS)
DAY = timedelta(days=1)

def points(site):
    if site == 'fukui':
        return (POINTS[site],)
    return tuple((z['lon'],z['lat']) for z in ZONES[site]['zones'])

def subset(site, end, days=30):
    # Snap to fixed 0.15 degree sample lattice, buffered for centered differences.
    x, y = zip(*points(site))
    def axis(coords, origin):
        return (round(origin + .15 * math.floor((min(coords) - .7 - origin) / .15), 3),
                round(origin + .15 * math.ceil((max(coords) + .7 - origin) / .15), 3))
    w,e = axis(x, 124.975)
    s,n = axis(y, 39.875)
    query = (f'%5B({end - (days-1)*DAY}T12:00:00Z):1:({end}T12:00:00Z)%5D'
             f'%5B({s}):3:({n})%5D%5B({w}):3:({e})%5D')
    return (RAW / f'{site}-{end}-{days}.dods', URL + query, w, n)

def download(pair):
    path,url = pair[:2]
    if path.exists():
        return
    tmp = path.with_suffix(path.suffix+'.part')
    subprocess.run(['curl','-fLsS','--max-time','95','--retry','2','-o',str(tmp),url],check=True)
    if path.suffix == '.dods' and b'CRW_sst_v3_1;' not in tmp.read_bytes()[:400]:
        raise ValueError(url)
    tmp.replace(path)
    print(path.name,flush=True)

def file_times(html):
    times = {}
    for d,stamp in re.findall(r'href="coraltemp_v3\.1_(\d{8})\.nc".*?lastmod">([\d: -]+)',html):
        key = date.fromisoformat(d).isoformat()
        if key in times:
            raise ValueError(key)
        # Index rounds down to minutes in UTC. Accept only after that minute ends.
        t = datetime.fromisoformat(stamp.strip()) + timedelta(minutes=1)
        times[key] = t.isoformat() + 'Z'
    if not times:
        raise ValueError('NOAA 파일 시각 없음')
    return times

def frames(raw, end, days, west, north, *, hundredths=False):
    head,body = raw.split(b'Data:\n',1)
    nt,ny,nx = map(int,re.search(rb'Float64 analysed_sst\[time = (\d+)\]\[latitude = (\d+)\]\[longitude = (\d+)\]',head).groups())
    offset = 0
    def read(n,code):
        nonlocal offset
        if struct.unpack_from('>II',body,offset) != (n,n):
            raise ValueError('잘못된 배열 길이')
        fmt = f'>{n}{code}'
        values = struct.unpack_from(fmt,body,offset+8)
        offset += 8 + struct.calcsize(fmt)
        return values
    grid = read(nt*ny*nx,'d')
    times,lat,lon = read(nt,'d'), read(ny,'f'), read(nx,'f')
    if (nt != days or offset != len(body)
        or any(abs(west+i*.15-v) > .00002 for i,v in enumerate(lon))
        or any(abs(north-i*.15-v) > .00002 for i,v in enumerate(reversed(lat)))):
        raise ValueError('NOAA 시공간 범위 불일치')
    for i,t in enumerate(times):
        day = datetime.fromtimestamp(t,timezone.utc)
        if day.date() != end - (days-1-i)*DAY or day.hour != 12:
            raise ValueError(day)
        values = [grid[(i*ny+j)*nx+x] for j in reversed(range(ny)) for x in range(nx)]
        if any(not math.isnan(v) and not -4 <= v <= 40 for v in values):
            raise ValueError('섭씨 범위 확인 필요')
        # Restore packed hundredths first to resolve binary float ties consistently.
        scaled = [round(v*100) if math.isfinite(v) else -32768 for v in values]
        if not hundredths:
            scaled = [round(v/10) if v!=-32768 else v for v in scaled]
        yield day.date().isoformat(),scaled,west,north,nx
