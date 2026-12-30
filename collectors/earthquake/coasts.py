"""Classify land and nearby seas using Natural Earth 1:10m country boundaries."""
from collections import defaultdict
import json
from math import acos, asin, cos, hypot, radians, sin

R = 6371.0
RADIUS = 250.0
# Natural Earth 1:10m에서 생략된 남단 섬. 국토지리원의 세계측지계 극점 좌표.
OKINOTORI = (20 + 25/60 + 31/3600, 136 + 4/60 + 11/3600)


def unit(lat, lon):
    lat, lon = radians(lat), radians(lon)
    return (cos(lat)*cos(lon), cos(lat)*sin(lon), sin(lat))


def dot(a, b):
    return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]


def segment(a, b):
    normal = (a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0])
    length = hypot(*normal)
    n = tuple(x / length for x in normal) if length else None
    return a, b, dot(a, b), n


def arc_distance(p, edge):
    """대원 선분에 내린 수선이 선분 밖에 있으면 가까운 끝점을 쓴다."""
    a, b, ab, normal = edge
    pa, pb = dot(p, a), dot(p, b)
    if normal and pa >= pb * ab and pb >= pa * ab:
        return R * asin(min(1, abs(dot(p, normal))))
    return R * acos(min(1, max(-1, pa, pb)))


class LandMask:
    """행정 폴리곤으로 육지를 판정하고 해상에서 가장 가까운 육지까지 거리를 잰다."""
    def __init__(self, path):
        self.crossings = defaultdict(list)
        self.edges = defaultdict(list)
        for code, ring in json.loads(path.read_bytes()):
            self._add_ring(ring, code)
        self.south = unit(*OKINOTORI)

    def _add_ring(self, ring, code):
        for (x, y), (x2, y2) in zip(ring, ring[1:]):
            lo, hi = min(y, y2), max(y, y2)
            if hi < 14 or lo > 53 or max(x, x2) < 114:
                continue
            # 육지 포함 판정에는 동쪽으로 뻗은 반직선과 만나는 모든 변이 필요하다.
            if y != y2:
                for stripe in range(int(lo), int(hi)+1):
                    self.crossings[stripe].append((x, y, x2, y2, code))
            if min(x, x2) > 163 or (x == x2 and y == y2):
                continue
            edge = segment(unit(y, x), unit(y2, x2))
            # 49°N 이하에서 250km는 남북 2.25°, 동서 3.5° 이내다.
            # 1도 버킷은 후보 탐색에만 활용하고 실제 거리는 원 좌표로 계산한다.
            for i in range(int(lo-2.4), int(hi+2.4)+1):
                for j in range(int(min(x, x2)-3.6), int(max(x, x2)+3.6)+1):
                    self.edges[i, j].append((code, edge))

    def classify(self, lat, lon):
        if not (18 <= lat <= 49 and 119 <= lon <= 158):
            return "outOfBounds"
        inside = set()
        for x, y, x2, y2, code in self.crossings[int(lat)]:
            if (y > lat) != (y2 > lat) and x + (lat-y)*(x2-x)/(y2-y) > lon:
                inside.symmetric_difference_update((code,))
        if inside:
            return "land" if inside == {"JPN"} else "foreignLand"

        p = unit(lat, lon)
        jp = R * acos(min(1, dot(p, self.south)))
        other = float('inf')
        for code, edge in self.edges[int(lat), int(lon)]:
            distance = arc_distance(p, edge)
            if code == 'JPN':
                jp = min(jp, distance)
            else:
                other = min(other, distance)
        if jp > RADIUS:
            return "farSea"
        return "sea" if jp < other else "foreignSea"

    def accepts(self, lat, lon):
        return self.classify(lat, lon) in {"land", "sea"}
