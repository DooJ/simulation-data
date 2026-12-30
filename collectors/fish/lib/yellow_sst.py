import math
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
POINTS = {'kr-west': (125.8, 36.2), 'kr-south': (128.3, 34.25),
          'kr-east': (129.9, 36.5), 'kr-jeju': (126.6, 33.0),
          'fukui': (135.7, 35.95), 'miyagi': (141.9, 38.0)}

def aggregate(frame, lon, lat, *, allow_sparse=False):
    ym, grid, west, north, nx = frame
    x, y = math.floor((lon-west)/.15+.5000001), math.floor((north-lat)/.15+.5000001)
    assert 0 < x < nx-1 and 0 < y < len(grid)//nx-1
    cells = [grid[nx*j+i] for j in range(y-1,y+2) for i in range(x-1,x+2)]
    wet = [v for v in cells if v != -32768]
    if allow_sparse and len(wet) < 3:
        return dict(temp=None, n=len(wet))
    assert len(wet) >= 3 and all(-40 <= v <= 400 for v in wet), (ym, lon, lat, cells)
    return dict(temp=round(sum(wet)/(10*len(wet)), 4), n=len(wet))
