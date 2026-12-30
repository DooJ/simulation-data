import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode
ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://ext.fips.go.kr/pubc/getFishSale'
SOURCE = BASE + 'Init.do'
KST = timezone(timedelta(hours=9))
FISH = {'610820': '고등어류(냉장/신선)', '614420': '멸치류(냉장/신선)', '619320': '전갱이류(냉장/신선)'}
CATALOG = {**FISH, '615610': '방어류(활)', '615620': '방어류(냉장/신선)'}
HEADER = ['어종', '일자', '조합', '위판장', '총 거래량(Kg)', '총 거래금액(원)']

def request(url, params=None):
    cmd = ['curl', '--disable', '--fail', '--silent', '--show-error', '--max-time', '40']
    if params:
        cmd += ['--data', urlencode(params, doseq=True)]
    blob = subprocess.check_output(cmd + [url])
    return blob, dict(collectedAt=datetime.now(KST).isoformat(), sha256=sha256(blob).hexdigest())

def parse_csv(blob, coop_name, days, codes):
    """각 위판장에 실제로 보고된 kg만 더한다. 보고가 없으면 null을 유지한다."""
    reader = csv.reader(io.StringIO(blob.decode('cp949'), newline=''), strict=True)
    if next(reader, None) != HEADER:
        raise ValueError('FIPS 위판량 단위 또는 CSV 열 확인 필요')
    labels = {CATALOG[code]: code for code in codes}
    dates = {day.replace('-', ''): day for day in days}
    rows = {day: dict.fromkeys(codes) for day in days}
    seen = set()
    for label, stamp, name, market, weight, _ in reader:
        if name.strip() != coop_name or label not in labels or stamp not in dates:
            raise ValueError('FIPS 요청 범위 밖의 조합·어종·일자')
        code = labels[label]
        key = stamp, market.strip(), code
        if key in seen or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', weight):
            raise ValueError(f'FIPS 위판량 누락·오류 또는 중복 {key}')
        seen.add(key)
        cell = rows[dates[stamp]]
        cell[code] = (cell[code] or Decimal(0)) + Decimal(weight)
    return rows

def check_chart(blob, coop_name, rows, codes):
    # 비페이지 방식의 CSV를 같은 조건으로 조회한 공식 그래프의 코드·일수·합계와 대조한다.
    chart = json.loads(blob, parse_float=Decimal)['responseJson']
    if chart['basePrice'] != 'H' or chart['dataRowCount'] != len(rows):
        raise ValueError('FIPS 그래프 조회 기준·일수 불일치')
    expected = {day: dict.fromkeys(codes) for day in rows}
    for item in chart['records']:
        code = item['itemCd']
        stamp = item['baseDt']
        day = f'{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}'
        kg = item['totWeight']
        if (code not in codes or item['itemNm'] != CATALOG[code] or day not in expected
                or item['coopNm'].strip() != coop_name or type(kg) not in (int, Decimal) or kg < 0):
            raise ValueError('FIPS 그래프 어종 코드·조합·일자·중량 오류')
        expected[day][code] = (expected[day][code] or Decimal(0)) + kg
    if rows != expected:
        raise ValueError('FIPS 그래프와 CSV 위판량 불일치. 갱신 여부 확인 후 다시 시도하세요.')

def collect(day, count, coops, codes):
    days = [(day - timedelta(days=i)).isoformat() for i in reversed(range(count))]
    page, catalog = request(SOURCE)
    select = re.search(r'<select[^>]*id="coopCd"[^>]*>(.*?)</select>', page.decode(), re.S)
    if not select:
        raise ValueError('FIPS 산지조합 목록 형식 확인 필요')
    names = dict(re.findall(r'<option value="([0-9]{3})"[^>]*>\s*([^<]*?)\s*</option>', select[1]))
    if not set(coops) <= names.keys():
        raise ValueError('FIPS 산지조합 코드 확인 필요')
    sites = {}
    for coop in coops:
        name = names[coop]
        params = dict(coopCd=coop, bizarCd='', basePrice='H', arrItemCd=codes,
                      fromDt=days[0].replace('-', '.'), toDt=days[-1].replace('-', '.'))
        csv_blob, csv_meta = request(BASE + 'DetailCsv.do', params)
        rows = parse_csv(csv_blob, name, days, codes)
        chart_blob, chart_meta = request(BASE + 'DetailChartJson.do', params)
        check_chart(chart_blob, name, rows, codes)
        sites[coop] = dict(name=name, csv=csv_meta, chart=chart_meta, rows=rows,
                           csvText=csv_blob.decode('cp949'))
    scope = '선어' if all(c in FISH for c in codes) else '선택된 상태의'
    return dict(source=SOURCE, catalog=catalog, unit='kg', fish={c: CATALOG[c] for c in codes},
                scope=scope+' 어종군별 수협 위판량. 실제 어획 위치·시각과 다를 수 있음. 미보고는 null.',
                availableAt=datetime.now(KST).isoformat(), sites=sites)
