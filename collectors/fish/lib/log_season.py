"""Fishing Seasons public articles. Only dated observations, never article text."""
from datetime import date
from html import unescape
import re
from urllib.parse import quote

BASE = 'https://m.fishingseasons.co.kr/'
SPECIES = {'감성돔':'bream','전갱이':'jack','고등어':'mackerel','방어':'yellowtail'}
PLACES = {'kr-west':'군산 안산 고창 신안 태안 보령 인천 영광',
          'kr-jeju':'제주 서귀포 추자도', 'kr-east':'울산 울진 포항 속초 강릉 영덕',
          'kr-south':'삼천포 여수 거제 통영 부산 완도 사천 진해 고흥'}


def clean(src):
    return ' '.join(unescape(re.sub('<[^>]*>', '', src)).split())


def links(raw):
    for num, label in re.findall(r'news_Detail\.asp\?b_no=(\d+)["\']>(.*?)</a>', raw.decode(), re.I|re.S):
        title = clean(label)
        if re.search('연재|행사|대회|생미끼|축양장|입문|해외|실내|이벤트|잿방어|방어진', title):
            continue
        if sum(f in title for f in SPECIES)==1 and any(k in title for v in PLACES.values() for k in v.split()):
            yield int(num)


def article(raw, url, day):
    doc = raw.decode()
    heading = re.search(r'<title>(.*?)</title>', doc, re.I|re.S)
    month = re.search(r'class="date">\s*(\d{4})년\s*(\d+)월', doc)
    if not heading or not month or 'class="con_txt">' not in doc:
        raise ValueError('article layout')
    title = clean(heading[1])
    places = [(k,s) for s,t in PLACES.items() for k in t.split() if k in title]
    fish = [f for f in SPECIES if f in title]
    if len(places)!=1 or len(fish)!=1 or re.search('잿방어|축양장|방어진|생미끼', title):
        return []
    place,site = places[0]
    target = fish[0]
    year, issue = map(int, month.groups())
    if not 1<=issue<=12 or not -1 <= (day.year-year)*12+day.month-issue <= 14:
        return []
    body = clean(doc.split('class="con_txt">',1)[1].split('※ 낚')[0])
    if re.search(r'작년|지난해|재작년|기대하지도 않은|뜻밖의 손님|우연히 걸린|혼획',body):
        return []
    dates = list(re.finditer(r'(?:(\d{4})년\s*)?(\d{1,2})월\s*(\d{1,2})일',body))
    rows = {}
    for i,m in enumerate(dates):
        mo = int(m[2])
        try:
            when = date(int(m[1]) if m[1] else year-int(mo>issue), mo, int(m[3]))
        except ValueError:
            continue
        if not 0 <= (day-when).days <= 430 or (issue-mo)%12>3:
            continue
        section = body[m.end():dates[i+1].start() if i+1<len(dates) else None]
        section = re.split('다음날|이튿날|다음 날|며칠 뒤|그 다음날',section)[0]
        if not section or place not in section and len(set(k[0] for k in dates))>1:
            continue
        common = dict(date=str(when),site=site,place=place,fish=SPECIES[target],
                      url=url, time=None, start=None,end=None,depthM=None)
        # A group can draw a blank in the morning and catch fish later.
        for sentence in re.split(r'[!?。]|(?<!\d)\.|\.(?!\d)',section):
            if re.search('예정|가능|일반적|평소|추천|가정|낚았다고|출조 계획|낚을 수|낚았다면',sentence):
                continue
            result = re.search(target+r'(?:을|를|는|은)?\s*(?:(?:\d+|한|두|세)\s*마리(?:를)?)?\s*(낚았다|잡았다|올렸다|낚아냈다|잡지 못했다|낚지 못했다|한 마리도 못 낚았다)',sentence)
            if not result:
                continue
            before = sentence[:result.start()]
            unit = 'party' if re.search(r'우리|일행|\d+명|촬영팀|회원들',before) else 'individual'
            if unit=='individual' and not re.search('필자[가인]|나는|내가|저는|제가|기자가',before):
                continue
            if re.search('씨가|선장이|회원이|친구가|동료가',before):
                continue
            ok = '못' not in result[1]
            row = dict(common, caught=ok, unit=unit)
            span = re.search(r'(오후|오전)\s*(\d{1,2})시부터\s*(\d{1,2})시\s*(?:사이|까지)',before)
            clock = re.search(r'(오후|오전)\s*(\d{1,2})시\s*(\d{1,2})분에\s*(?:\d+cm\s*)?$',before)
            if span and 1<=int(span[2])<int(span[3])<=11:
                plus = 12 if span[1]=='오후' else 0
                row.update(period=span[1],start=f'{int(span[2])+plus:02}:00',end=f'{int(span[3])+plus:02}:00')
            elif clock and ok and 1<=int(clock[2])<=12 and int(clock[3])<60:
                h = int(clock[2])%12+(12 if clock[1]=='오후' else 0)
                row['time']=f'{h:02}:{int(clock[3]):02}'
            depth = re.search(r'(?:공략|입질|채비) 수심\s*(\d+(?:\.\d+)?)m에서',before)
            if depth and 0<float(depth[1])<=200:
                row['depthM']=float(depth[1])
            key = (str(when),unit,ok)
            rows.setdefault(key,row)
            if ok and unit=='party' and span and span[1]=='오후' and re.search(r'오전에는?\s*꽝을 맞고 오후',section):
                rows[(str(when),unit,False)] = dict(common,unit='party',caught=False,period='오전')
    return [dict(row,slot=str(i)) for i,row in enumerate(rows.values())]


def collect(day, fetch):
    errors, rows, ids = [], [], {}
    scanned = 0
    for term in ('삼천포', '전갱이', '감성돔', '방어', '고등어'):
        scanned += 1
        try:
            url = BASE+'search_result.asp?page=1&orderby=1&stext='+quote(term)
            for number in list(links(fetch(url)))[:2]:
                ids[number] = None
        except Exception:
            errors.append('season-index')
    for num in ids:
        scanned += 1
        url = BASE+'news_Detail.asp?b_no='+str(num)
        try:
            rows += article(fetch(url),url,day)
        except Exception:
            errors.append('season-page')
    return dict(rows=rows,scanned=scanned,errors=errors)
