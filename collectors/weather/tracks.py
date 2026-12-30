"""JMA 최적경로와 NOAA CPC RONI."""
import io
import re
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser

URLS = {
    'bst_all.zip': 'https://www.jma.go.jp/jma/jma-eng/jma-center/rsmc-hp-pub-eg/Besttracks/bst_all.zip',
    'roni.html': 'https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/enso/roni/',
}
SEASONS = 'DJF JFM FMA MAM AMJ MJJ JJA JAS ASO SON OND NDJ'.split()


def best_tracks(raw):
    """경로와 행을 원문 순으로 보존한다. 1951~2049년 자료용."""
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        lines = archive.read('bst_all.txt').decode('ascii').splitlines()
    storms, seen = [], set()
    i = 0
    while i < len(lines):
        header = lines[i]
        i += 1
        code, name = header[6:10], header[30:50].strip()
        if (not header.startswith('66666 ') or code != header[21:25] or
                not re.fullmatch(r'\d{4}', code) or code in seen or
                not re.fullmatch(r"[A-Z0-9 /.'-]*", name)):
            raise ValueError(f'JMA {i}행의 국제번호 또는 이름 오류')
        seen.add(code)
        count = int(header[12:15])
        if count < 1 or i + count > len(lines):
            raise ValueError(f'{code} 경로 행 수 오류')
        points = []
        for line in lines[i:i + count]:
            if line[9:12] != '002' or not line[:8].isdigit():
                raise ValueError(f'{code}의 분석 행 형식 오류')
            # datetime의 %y 기본 경계(1969)를 쓰면 1950~1968년이 미래로 바뀐다.
            year = int(line[:2])
            year += 1900 if year >= 50 else 2000
            time = datetime(year, int(line[2:4]), int(line[4:6]), int(line[6:8]), tzinfo=timezone.utc)
            t = int(time.timestamp())
            grade = int(line[13])
            lat, lon = int(line[15:18]) / 10, int(line[19:23]) / 10
            pressure = int(line[24:28].strip() or 0) or None
            knots = int(line[33:36].strip() or 0) or None
            if (grade not in {2, 3, 4, 5, 6, 7, 9} or not 0 <= lat <= 90 or
                    not 0 <= lon <= 360 or (points and t <= points[-1][0]) or
                    (pressure is not None and not 800 <= pressure <= 1100) or
                    (knots is not None and not 0 < knots <= 250)):
                raise ValueError(f'{code} {time} 시각 또는 값 오류')
            points.append([t, lat, lon, pressure, knots, grade])
        storms.append({'id': code, 'name': name, 'points': points})
        i += count
    if not storms or storms[0]['id'] != '5101':
        raise ValueError('JMA의 첫 국제번호 5101을 찾을 수 없음')
    return storms


class SeasonTable(HTMLParser):
    """중앙월 순서를 검사한다. 미완료 연도는 뒤쪽 열이 없고 마지막 </tr>도 생략된다."""

    def __init__(self):
        super().__init__()
        self.cell = None
        self.rows = []
        self.seasons = []

    def handle_starttag(self, tag, attrs):
        if tag == 'th' and dict(attrs).get('scope') == 'row':
            self.cell = 'year'
        elif tag == 'abbr':
            self.cell = 'season'
        elif tag == 'td' and self.rows:
            self.cell = 'value'
        else:
            return
        self.parts = []

    def handle_data(self, data):
        if self.cell:
            self.parts.append(data.strip())

    def handle_endtag(self, tag):
        if tag == 'table':
            self.cell = None
        elif tag == 'th' and self.cell == 'year':
            self.rows.append([int(''.join(self.parts))])
            self.cell = None
        elif tag == 'abbr' and self.cell == 'season':
            self.seasons.append(self.parts[0])
            self.cell = None
        elif tag == 'td' and self.cell == 'value':
            value = ''.join(self.parts)
            if not re.fullmatch(r'-?\d\.\d', value):
                raise ValueError(f'RONI 값 오류 {value!r}')
            self.rows[-1].append(float(value))
            self.cell = None


def roni(raw):
    html = raw.decode('utf-8')
    # 원문 표의 HTML id는 ERSSTv6에서도 v5가 들어간다. 보이는 설명과 열 머리글로 검증한다.
    start = html.index('<div id="roni-table-container"')
    end = html.index('</div>', start)
    if 'ERSST.v6' not in html or 'Relative Oceanic' not in html:
        raise ValueError('NOAA의 ERSST.v6 RONI 설명을 찾지 못함')
    table = SeasonTable()
    table.feed(html[start:end])
    table.close()
    if not table.rows or not table.seasons or table.seasons != SEASONS * (len(table.seasons) // 12):
        raise ValueError('RONI 표의 중앙월 순서 오류')
    index = {}
    for i, (year, *values) in enumerate(table.rows):
        if year != 1950 + i or not 1 <= len(values) <= 12 or (i < len(table.rows) - 1 and len(values) != 12):
            raise ValueError(f'RONI {year}년의 계절 자료 누락 또는 중복')
        for month, value in enumerate(values, 1):
            index[f'{year}-{month:02d}'] = value
    return index


def build(raw):
    return {'storms': best_tracks(raw['bst_all.zip']), 'indexName': 'RONI', 'index': roni(raw['roni.html'])}
