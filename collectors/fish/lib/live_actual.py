"""Fetch independent monthly yellowtail outcomes for FishLab's server.

Only completed calendar months are emitted. The reader never writes into the
training archive. Korean production is a wild yellowtail *group*, Miyagi is a
provisional landing (みやぎ水産NAVIより), Fukui is the five market size groups.
"""
from collections import defaultdict
import csv
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import subprocess
import provider_tls
import tempfile
import unicodedata
from urllib.parse import urlencode
import zipfile

if __package__:
    from . import catch_kr as kr, yellowtail_miyagi as mi
else:
    import catch_kr as kr
    import yellowtail_miyagi as mi

FUKUI = 'https://www.fklab.fukui.fukui.jp/ss/joho/gyokaikyou/'
STAGES = ('ブリ', 'ワラサ', 'ハマチ', 'ツバス', 'アオコ')
GEARS = ('定置網', '底びき網', '釣り、延縄、刺し網、その他の漁法')
ORIGINS = {**dict.fromkeys(kr.REGIONS, kr.URL), 'miyagi': mi.URL, 'fukui': FUKUI + 'index.html'}


def request(url, *args, post=None):
    timeout = '240' if url.startswith(FUKUI) and url.endswith('.pdf') else '75'
    cmd = ['curl', '--disable', '-fsSL', '--connect-timeout', '12', '--max-time', timeout,
           '--max-filesize', '33554432', *args]
    if post is not None:
        cmd.extend(['-d', '@-'])
        post = urlencode(post, doseq=True).encode()
    return subprocess.check_output([*cmd, *provider_tls.options(url), url], input=post)


def korea_zip(blob, year):
    """Use the existing KOSIS geography and tonnage reconciliation."""
    name = kr.filename(year) + '.csv'
    data = {}
    species = kr.YELLOWTAIL_GROUP
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        if z.namelist() != [name] or z.getinfo(name).file_size > 128 * 2**20:
            raise ValueError('KOSIS 파일명·크기 확인 필요')
        with io.TextIOWrapper(z.open(name), encoding='cp949', newline='') as f:
            if f.readline().strip() != '"어업별 품종별 통계"' or f.readline().strip():
                raise ValueError('KOSIS 서식 변경')
            for row in csv.DictReader(f):
                fish = row['C품종별'].removeprefix("'")
                if row['C어업별'] != "'1" or row['C판매형태별'] != "'0" or fish not in (species, '110'):
                    continue
                province = row['C행정구역별'].removeprefix("'")
                stamp = row['시점']
                if (row['품종별'].strip() != kr.SPECIES[fish] or row['판매형태별'].strip() != '계'
                        or row['어업별'].strip() != '연근해어업' or province not in [*kr.CODES, '00', '12']
                        or not re.fullmatch(fr'{year}(0[1-9]|1[0-2])', stamp)):
                    raise ValueError('KOSIS 분류·날짜 변경')
                cells = data.setdefault(stamp[:4] + '-' + stamp[4:], {}).setdefault(fish, {})
                n = Decimal(row['생산량:계'])
                if province in cells or not n.is_finite() or n < 0:
                    raise ValueError('KOSIS 중복·음수·결측')
                cells[province] = n
    if not data:
        raise ValueError('KOSIS 월별 실적 없음')
    result = {}
    for ym, row in data.items():
        _, _, by_region, _ = kr.aggregate(row[species], ym, species)
        kr.aggregate(row['110'], ym, '110')
        if any(code not in row['110'] or row[species].get(code, 0) > row['110'][code]
               for code in kr.CODES):
            raise ValueError(f'{ym} 지역별 어류 합계 확인 필요')
        result[ym] = {k: float(Decimal(str(v))*1000) if v is not None else None
                      for k, v in by_region.items()}
    return result


def korea(day, store):
    listing = request(kr.URL).decode()
    options = {n: code for code,n in re.findall(r'value="(\d+)/(101_DT_1EW0004_M_\d{4})"',listing)}
    params = dict(org_id=101, tbl_id='DT_1EW0004', file_type='', list_id='', vw_cd='',
                  usrId='null', usrName='null', down_cnt=0, use_no=0, page='kosis')
    for year in range(day.year-1,day.year+1):
        name = kr.filename(year)
        if name not in options:
            if year < day.year or day.month >= 5:
                raise ValueError(f'KOSIS {year}년 목록 누락')
            continue
        params.update(file_no=options[name], filename=name)
        if not params['down_cnt']:
            seq = request(kr.BASE + '/statisticsList/mass/mass_down_seq.jsp', post=params)
            params['use_no'] = re.search(r"setDownNo\('(\d+)'\)", seq.decode())[1]
        params['down_cnt'] += 1
        params['file_type'] = 'ONE'
        url = kr.BASE + '/file_mass/file_down.jsp'
        blob = request(url, post=params)
        store(name+'.zip', blob, kr.URL)
        for ym, amounts in korea_zip(blob, year).items():
            for site, value in amounts.items():
                yield site, ym, value, 'provisional'


def miyagi_table(blob, first, last):
    reader = csv.reader(io.StringIO(blob.decode('cp932'), newline=''))
    if next(reader) != mi.HEADER:
        raise ValueError('미야기 CSV 서식 변경')
    seen = set()
    totals = defaultdict(Decimal)
    thirds = defaultdict(set)
    for port, species, gear, yyyy, mm, period, raw in reader:
        key = (port,gear,int(yyyy),int(mm),period)
        ym = f'{int(yyyy):04}-{int(mm):02}'
        amount = Decimal(raw)
        if (key in seen or species != mi.CSV_LABEL or period not in ('上','中','下')
                or not 1 <= int(mm) <= 12 or not first <= ym <= last
                or (port not in mi.PORTS.values() and port not in mi.SHIOGAMA)
                or not amount.is_finite() or amount < 0
                or any(w in gear for w in ('養殖','搬入','陸送','輸入'))):
            raise ValueError('미야기 중복·분류·양륙량 확인 필요')
        seen.add(key)
        totals[ym] += amount
        thirds[ym].add(period)
    if not seen:
        raise ValueError('미야기 양륙 자료 없음')
    for ym, total in totals.items():
        if len(thirds[ym]) == 3:
            yield 'miyagi', ym, float(total), 'provisional'
        else:
            yield 'miyagi', ym, None, 'partial'


def miyagi(day, store):
    # Never store session cookies or the public form token in the archive.
    first = date(day.year-1,1,1)
    last = date.fromordinal(day.replace(day=1).toordinal()-1)
    with tempfile.TemporaryDirectory() as tmp:
        jar = str(Path(tmp) / 'session')
        page = request(mi.URL, '-c', jar).decode()
        def fields(name):
            return dict(re.findall(r'name="' + name + r'\[\]" value="(\d+)"\s*>([^<]+)', page))
        ports, species, gears = [fields(k) for k in ('sizyo','gyoshu','gyogyoushu')]
        if (ports != mi.PORTS or species.get(mi.SPECIES) != 'ブリ' or len(gears) != 76
                or any(gears.get(k) != v for k,v in mi.EXCLUDED.items())):
            raise ValueError('미야기 시장·어법 분류 변경')
        form = dict(_token=re.search(r'name="_token" value="([^"]+)"',page)[1],
                    ymin=first.year,mmin=first.month,ymax=last.year,mmax=last.month,all_sizyo='all_sizyo')
        form.update({'sizyo[]':list(ports),'gyoshu[]':mi.SPECIES,
                     'gyogyoushu[]':[k for k in gears if k not in mi.EXCLUDED]})
        blob = request(mi.URL + '/mizuageDl','-b',jar,'-e',mi.URL,post=form)
    if not blob.startswith(','.join(mi.HEADER).encode('cp932')):
        raise ValueError('미야기 CSV 응답 없음')
    store('miyagi.csv',blob,mi.URL)
    yield from miyagi_table(blob,str(first)[:7],str(last)[:7])


def kilograms(n):
    value = Decimal(str(n)) * 1000
    if not value.is_finite() or value < 0 or value % 1:
        raise ValueError('후쿠이 단위·어획량 확인 필요')
    return int(value)


def fukui_year(blob, year):
    # Annual total across all gears supersedes the provisional monthly estimates.
    import pymupdf
    header = ' '.join(f'{m}月' for m in range(1,13)) + f' {year}年計'
    with pymupdf.open(stream=blob, filetype='pdf') as doc:
        tables = [' '.join(page.get_text().split()).partition('表2')[0] for page in doc]
    table, = [t for t in tables if header in t and '全漁法' in t and 'ヒラマサ' in t]
    if '（t）' not in table or '（kg）' in table:
        raise ValueError(f'후쿠이 {year}년 단위 확인 필요')
    def column(label):
        if table.count(label) != 1:
            raise ValueError(f'후쿠이 {year}년 항목 변경')
        values = table.split(label,1)[1].replace(',','').split()[:13]
        if len(values) != 13:
            raise ValueError(f'후쿠이 {year}년 합계 누락')
        return [kilograms(v) for v in values]
    totals = column('ブリ類')
    parts = [column(f'（{k}）') for k in STAGES]
    if (abs(sum(totals[:12])-totals[-1]) > 6
            or any(abs(t-sum(b))>3 for t,*b in zip(totals,*parts))):
        raise ValueError(f'후쿠이 {year}년 연간·크기별 합계 불일치')
    return totals[:12]


def fukui_month(tail, month):
    # The public R Markdown file stores tables at the end of a long HTML page.
    start = tail.rindex('漁法別漁獲量（'.encode())
    body = tail[start:].decode()
    if unicodedata.normalize('NFKC',body.partition('</h2>')[0]) != f'漁法別漁獲量({month}月)':
        raise ValueError('후쿠이 어획월 불일치')
    total = 0
    for gear in GEARS:
        block = body.split(gear + '</h3>',1)[1].split('</script>',1)[0]
        data = json.loads(re.search(r'<script type="application/json"[^>]*>(.*)',block,re.S)[1])['x']
        if re.findall('<th>(.*?)</th>',data['container'])[:3] != ['魚種','今年(t)','前年(t)']:
            raise ValueError('후쿠이 월보 단위 변경')
        names, current = data['data'][:2]
        # Non-target categories such as その他 can be repeated in the report.
        if names[0] != '合計' or len(names)!=len(current) or any(names.count(k)>1 for k in STAGES):
            raise ValueError('후쿠이 월보 어종 중복·누락')
        by_name = dict(zip(names,current))
        if any(by_name.get(stage) is None for stage in STAGES):
            return None  # No zero imputation for absent species or sizes.
        total += sum(kilograms(by_name[stage]) for stage in STAGES)
    return total


def fukui(day,store,previous=None):
    listing = request(ORIGINS['fukui'])
    store('index.html',listing,ORIGINS['fukui'])
    index = unicodedata.normalize('NFKC',listing.decode())
    annual = re.findall(r'href="(gyokaikyou_\d+\.pdf)"[^>]*><b>(\d{4})年\s*年報',index)
    monthly = re.findall(r'href="(gyokaikyou_\d+\.html)"[^>]*><b>(\d{4})年(\d{1,2})月号',index)
    if not monthly:
        raise ValueError('후쿠이 발간 목록 변경')
    covered = set()
    for name,year in annual:
        y = int(year)
        if y == day.year-1:
            quality = (previous or {}).get('quality',{}).get('fukui',{})
            cached = (previous or {}).get('sites',{}).get('fukui',{})
            months = [f'{y}-{m:02}' for m in range(1,13)]
            # Recheck complete annual editions on the first of each month.
            # A slow multi-megabyte PDF must not block the current monthly tables.
            if day.day!=1 and all(quality.get(k)=='annual' and cached.get(k) is not None for k in months):
                covered.add(y)
                for key in months:
                    yield 'fukui', key, cached[key], 'annual'
                continue
            blob = request(FUKUI+name)
            store(name,blob,FUKUI+name)
            for m,n in enumerate(fukui_year(blob,y),1):
                yield 'fukui', f'{y}-{m:02}', n, 'annual'
            covered.add(y)
    for name,year,month in monthly:
        # Monthly publication refers to the previous month's catch.
        issue = date(int(year),int(month),1)
        sample = date.fromordinal(issue.toordinal()-1)
        if issue>day or sample.year<day.year-1 or sample.year in covered:
            continue
        tail = request(FUKUI+name,'--range','-170000')
        store(name+'.tail',tail,FUKUI+name)
        value = fukui_month(tail,sample.month)
        yield 'fukui', str(sample)[:7], value, 'provisional' if value is not None else 'partial'


def collect(day: date, dest: Path, previous=None):
    """Collect independently. Missing rows are null, failures never become catches."""
    dest = Path(dest)
    dest.mkdir(exist_ok=True,parents=True)
    if any(dest.iterdir()):
        raise FileExistsError('실적 보관 경로는 새 회차마다 비어 있어야 합니다.')
    months = [f'{y}-{m:02}' for y in range(day.year-1,day.year+1) for m in range(1,13)
              if date(y,m,1)<day.replace(day=1)]
    result = dict(unit='kg',sources=ORIGINS.copy(),errors={},
                  sites={site:dict.fromkeys(months) for site in ORIGINS},
                  quality={site:dict.fromkeys(months,'missing') for site in ORIGINS})
    sources = {}
    def store(name,blob,url):
        with (dest/name).open('xb') as out:
            out.write(blob)
        sources[name]=dict(source=url,sha256=sha256(blob).hexdigest(),
                           capturedAt=datetime.now(timezone.utc).isoformat())
    for key,operation in (('kosis',korea),('miyagi',miyagi),('fukui',fukui)):
        try:
            seen=set()
            observations = operation(day,store,previous) if key=='fukui' else operation(day,store)
            for site,month,kg,quality in observations:
                if month not in result['sites'][site]:
                    continue
                if (site,month) in seen:
                    raise ValueError('어획월 중복')
                seen.add((site,month))
                result['sites'][site][month]=kg
                result['quality'][site][month]=quality if kg is not None else 'partial' if quality=='partial' else 'missing'
            if not seen:
                raise ValueError('공표 기록 없음')
        except (ValueError,KeyError,IndexError,TypeError,ArithmeticError,zipfile.BadZipFile,
                ImportError,RuntimeError,csv.Error,subprocess.SubprocessError,StopIteration) as exc:
            # Never expose request arguments or remote HTML to an API consumer.
            result['errors'][key] = type(exc).__name__
    with (dest/'manifest.json').open('x',encoding='utf-8') as stream:
        json.dump(dict(day=str(day),receivedAt=datetime.now(timezone.utc).isoformat(),
                       files=sources,**result),stream,ensure_ascii=False,indent=2,allow_nan=False)
    return result
