"""한일 기상청의 월별 지상관측 일자료."""
from datetime import date, timedelta
from html import unescape
import re

STATION = {'seoul': '47108', 'tokyo': '47662', 'busan': '47159', 'sapporo': '47412', 'jeju': '47184', 'fukuoka': '47807', 'gangneung': '47105', 'osaka': '47772', 'sendai': '47590', 'daejeon': '47133', 'naha': '47936', 'niigata': '47604', 'chuncheon': '47101', 'kagoshima': '47827', 'nagoya': '47636', 'hiroshima': '47765', 'gwangju': '47156', 'daegu': '47143'}
JAPAN = {'47662': (44, '東京'), '47412': (14, '札幌'), '47807': (82, '福岡'), '47772': (62, '大阪'), '47590': (34, '仙台'), '47936': (91, '那覇'), '47604': (54, '新潟'), '47827': (88, '鹿児島'), '47636': (51, '名古屋'), '47765': (67, '広島')}
KMA = 'https://www.weather.go.kr/w/weather/land/past-obs/obs-by-day.do'
JMA = 'https://www.data.jma.go.jp/stats/etrn/view/daily_s1.php'
DAY = timedelta(days=1)


def source(code, year, month):
    if code in JAPAN:
        return f'{JMA}?prec_no={JAPAN[code][0]}&block_no={code}&year={year}&month={month}&day=&view='
    return f'{KMA}?stn={int(code[-3:])}&yy={year}&mm={month}&obs=1'


def numeric(text):
    if re.fullmatch(r'[+-]?\d+(?:\.\d+)?', text):
        return float(text)


def parse(text, code, year, month):
    japan = code in JAPAN
    if japan:
        valid = (re.search(rf'{year}年0?{month}月（日ごとの値）', text) and
                 f'block_no={code}&' in text and '気温(℃)' in text and '降水量(mm)' in text)
    else:
        valid = (re.search(rf'{year}년\s+0?{month}월', text) and
                 f'value="{int(code[-3:])}" selected="selected"' in text and '평균기온:' in text)
    if not valid:
        raise ValueError(f'{code} 관측소, 대상 월 또는 표 형식 불일치')
    values, labels = {}, []
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', text, re.S | re.I):
        cells = [unescape(re.sub(r'<[^>]*>', ' ', cell)).strip()
                 for cell in re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.S | re.I)]
        if japan:
            if len(cells) < 9 or not cells[0].isdigit() or not cells[6]:
                continue
            daily = [(int(cells[0]), [cells[8], cells[7], cells[6], cells[3]])]
        elif len(cells) == 7 and any(re.fullmatch(r'\d+일', c) for c in cells):
            labels = [int(c[:-1]) if re.fullmatch(r'\d+일', c) else None for c in cells]
            continue
        elif labels and len(cells) == 7:
            daily = []
            for d, cell in zip(labels, cells):
                if not d or '평균기온:' not in cell:
                    continue
                fields = dict(re.findall(r'(최저기온|최고기온|평균기온|일강수량):\s*([^\s℃]+)', cell))
                daily.append((d, [fields.get(key, '').removesuffix('mm')
                                  for key in ('최저기온', '최고기온', '평균기온', '일강수량')]))
            labels = []
        else:
            continue
        for d, fields in daily:
            low, high, mean, rain = map(numeric, fields)
            if mean is None:
                continue
            if fields[3] == ('--' if japan else '-'):
                rain = 0
            if low is None or high is None or not -80 <= low <= mean <= high <= 65:
                continue
            if rain is not None and not 0 <= rain <= 3000:
                rain = None
            values[str(date(year, month, d))] = [low, high, mean, rain]
    if not values:
        raise ValueError('유효 관측값 없음')
    return values
