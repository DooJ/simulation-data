from functools import lru_cache
import math
from statistics import fmean, quantiles
RADIUS = 40
STEP = .15
MISSING = -32768

def distance(lon, lat, x, y):
    lon, lat, x, y = map(math.radians, (lon, lat, x, y))
    h = math.sin((lat-y)/2)**2 + math.cos(lat)*math.cos(y)*math.sin((lon-x)/2)**2
    return 12742*math.asin(math.sqrt(h))


@lru_cache(maxsize=None)
def stencil(west, north, nx, ny, lon, lat, centers=()):
    """중심에서 40km 안에 들어오는 격자만 고른다. 차분의 양옆 표본은 밖에 있을 수 있다."""
    cells = []
    for j in range(ny):
        y = round(north - j * STEP, 6)
        dy = distance(lon, y - STEP, lon, y + STEP)
        if abs(y - lat) > .4:
            continue
        for i in range(nx):
            x = round(west + i * STEP, 6)
            if distance(lon, lat, x, y) > RADIUS:
                continue
            # 중첩된 반경에서는 중앙 격자를 가장 가까운 구간에만 배정한다.
            if centers and min(centers, key=lambda p: distance(*p, x, y)) != (lon, lat):
                continue
            if not (0 < i < nx - 1 and 0 < j < ny - 1):
                raise ValueError(f'격자 경계에 걸리는 해역 {lon}, {lat}')
            dx = distance(x - STEP, y, x + STEP, y)
            cells.append((j * nx + i, x, y, dx, dy))
    if not cells:
        raise ValueError(f'격자 범위 밖의 해역 {lon}, {lat}')
    return cells

def front(frame, lon, lat, centers=()):
    ym, grid, west, north, nx = frame
    if len(grid) % nx:
        raise ValueError('수온 격자 크기 확인 필요')
    points = []
    for k, x, y, dx, dy in stencil(west, north, nx, len(grid) // nx, lon, lat, centers):
        values = (grid[k], grid[k-1], grid[k+1], grid[k+nx], grid[k-nx])
        if MISSING in values:
            continue
        if not all(-40 <= temp <= 400 for temp in values):
            raise ValueError(f'{ym} 수온 단위 확인 필요')
        _, w, e, s, n = values
        # 원자료는 0.1°C 정수다. 양단의 실제 거리(km)로 나눈 뒤 100km로 환산한다.
        gradient = 10 * math.hypot((e - w) / dx, (n - s) / dy)
        points.append((gradient, x, y))
    count = len(points)
    if count < 4:
        return dict(gradient=None, lon=None, lat=None, n=count)
    q75 = quantiles([p[0] for p in points], n=4, method='inclusive')[2]
    top = [p for p in points if p[0] >= q75]
    weight = sum(p[0] for p in top)

    def center(index):
        if not weight:
            return None
        return round(sum(p[0] * p[index] for p in top) / weight, 5)

    return dict(gradient=round(q75, 6), lon=center(1), lat=center(2), n=count)
