"""Korean public outing reports. Only public dates and short factual fields leave this module."""
from datetime import date
from html import unescape
from html.parser import HTMLParser
import json
import re
from urllib.parse import quote

USHIN = 'https://us-in.io/fishing-result'
DINAK = 'https://www.dinak.co.kr/proxy/jowhang/' + quote('낚시인조황')
FISH = {'감성돔': 'bream', '전갱이': 'jack', '고등어': 'mackerel', '방어': 'yellowtail'}
REGIONS = {
    'kr-jeju': '제주 서귀포 추자도 성산포 모슬포 한림항',
    'kr-west': '인천 강화 영흥도 태안 안면도 보령 대천항 홍원항 오천항 무창포 군산 부안 목포 신안 진도 평택 당진 서천',
    'kr-east': '울산 포항 영일만 경주 감포 울진 영덕 강릉 속초 동해시 삼척 양양 후포 묵호',
    'kr-south': '부산 송정항 다대포 거제 통영 고흥 녹동 여수 남해 사천 삼천포 완도 마산 진해 창원 광양 장흥 가덕도',
}
UUID = re.compile(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}')
PROMO = re.compile(r'내일|모레|예약|모집|예정|문의|가능|안내|출조계획|노려보|작년|지난주|평소|어제|광고|지난번|지난달')
OTHER_SPECIES = r'(?<!망치)(?<!잿)(?<!줄)(?<!줄무늬)'
NEG = re.compile(
    r'(?:은|는|을|를|이|가)?\s*(?:단\s*)?(?:한\s*마리도\s*|얼굴도\s*|한\s*수도\s*)?'
    r'(?:못\s*(?:잡았|낚았|봤)|(?:잡지|낚지|보지)\s*못했|(?:완전\s*)?(?:꽝|빈손|몰황|0\s*(?:마리|수))'
    r'(?=$|\s*(?:입니다|이었|이었다|이다|했습니다|으로\s*철수|[ㅠㅜ]+$)))')
POS = re.compile(
    r'(?:은|는|을|를|이|가)?\s*(?:등\s*)?(?:(?:[1-9]\d*\s*여?|한|두|세|몇)\s*(?:마리|수)(?:를|씩)?\s*|'
    r'(?:다수|마릿수로|여러\s*마리|직접|드디어|무사히|한\s*수)\s*){0,2}'
    r'(?:낚았|낚아냈|잡았|잡고\s*(?:입항|철수)|올렸|잡아냈|걸어냈|포획했|확보했|확보하며|획득\s*성공|랜딩\s*성공|마릿수로\s*마무리했)')
CLOCK = r'(?:(?:오전|오후|새벽|저녁|밤)\s*)?(?:[01]?\d|2[0-3])(?:시(?:\s*[0-5]?\d분)?|:[0-5]\d)'
SPAN = re.compile(r'(?<!\d)(' + CLOCK + r')\s*(?:부터|[~∼-])\s*(' + CLOCK + r')\s*(?:까지)?')
DEPTH = re.compile(r'(?:공략|입질|채비|히트)\s*수심\s*[:：은는]?\s*(\d{1,3}(?:\.\d+)?)\s*'
                   r'(?:[mM미터]*\s*[~∼-]\s*(\d{1,3}(?:\.\d+)?)\s*)?(?:[mM]|미터)(?![/a-zA-Z])')


def _place(text):
    # Never copy address lines, names, coordinates, or contact details from posts.
    for site, tokens in REGIONS.items():
        for token in tokens.split():
            if token in text:
                return token, site
    return '', None


def _clock(s):
    hour, *minutes = map(int, re.findall(r'\d+', s))
    if re.search(r'오전|오후|새벽|저녁|밤', s):
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if re.search(r'오후|저녁|밤', s) else 0)
    elif 1 <= hour <= 12 and ':' not in s:
        return None  # Ambiguous 7시, for example.
    return f'{hour:02}:{minutes[0] if minutes else 0:02}'


def _observations(body, target, common):
    """Only count a linked, completed catch or an express miss for this species."""
    matches = []
    for sentence in re.split(r'[!?。\n]|(?<!\d)\.|\.(?!\d)', body):
        if PROMO.search(sentence) or re.search(r'꽝\s*(?:걱정|없|아니|면)|운영시간|영업시간|출항시간', sentence):
            continue
        sentence = sentence.strip()
        for fish in re.finditer(OTHER_SPECIES + target, sentence):
            after = sentence[fish.end():]
            prefix = sentence[:fish.start()]
            if re.search(r'(?:대|왕|특대|대물|큰|목표\s*크기|\d+\s*(?:cm|짜)(?:급|이상)?)\s*$', prefix, re.I) and NEG.match(after):
                # Not getting a trophy fish says nothing about smaller ones.
                continue
            positive = POS.match(after)
            outcome = positive or NEG.match(after)
            if not outcome:
                continue
            if re.match(r'(?:다면|으면|을까|을\s*때|는다면|지만\s*놓|다고\s*가정|던|을\s*텐데)', after[outcome.end():].lstrip()):
                continue
            slot = re.findall(r'오전|오후|새벽|야간|저녁|밤', prefix)
            period = slot[-1] if len(set(slot)) == 1 else ''
            when = None
            span = SPAN.search(sentence) if not re.search(r'출항|입항|운항|영업|이용시간|운영', sentence) else None
            start, end = (_clock(t) for t in span.groups()) if span else (None, None)
            if positive and not span:
                moment = re.search(r'(?<!\d)(' + CLOCK + r')(?:에)?\s*(?:첫\s*)?$', prefix)
                if moment:
                    when = _clock(moment[1])
            depth = DEPTH.search(sentence) if not any(k in sentence for k in FISH if k != target) else None
            low, high = (float(x) if x else None for x in depth.groups()) if depth else (None, None)
            if low is not None and not 0 < low <= (high if high is not None else low) <= 500:
                low = high = None
            matches.append(dict(common, fish=FISH[target], caught=bool(positive), start=start, end=end,
                                time=when, depthM=low, depthMaxM=high, slot=period, period=period))

    # A repeated title and its body are one observation. Conflicting results
    # are retained separately only when the narrative distinguishes sessions.
    if not matches:
        return []
    if len({m['caught'] for m in matches}) == 1:
        best = max(matches, key=lambda m: sum(m[k] is not None for k in ('start', 'end', 'time', 'depthM')))
        best['slot'] = ''
        return [best]
    return [next(m for m in matches if m['slot'] == slot)
            for slot in sorted({m['slot'] for m in matches} - {''})
            if len({m['caught'] for m in matches if m['slot'] == slot}) == 1
            and any(m['slot'] and m['slot'] != slot for m in matches)]


def _targets(text):
    return [k for k in FISH if re.search(OTHER_SPECIES + k, text)]


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ('br', 'p', 'div', 'li'):
            self.parts.append('\n')

    def handle_data(self, data):
        self.parts.append(data)


def _plain(markup):
    reader = _Text()
    reader.feed(re.sub(r'<(?:script|style)\b.*?</(?:script|style)>', '', markup, flags=re.S | re.I))
    reader.close()
    return re.sub(r'[\t\xa0 ]+', ' ', re.sub(r'[\u200b-\u200f\u2060\ufeff]', '', ''.join(reader.parts))).strip()


def _date(s):
    return date.fromisoformat(s[:10].replace('.', '-'))


def _ushin_list(html):
    # Public server-rendered card metadata carries the target species and
    # canonical report IDs even when the displayed headline is truncated.
    for raw in re.findall(r'self\.__next_f\.push\((\[.*?\])\)</script>', html, re.S):
        if 'initialItems' not in raw:
            continue
        payload = json.loads(raw)[1]
        items, _ = json.JSONDecoder().raw_decode(payload.split('"initialItems":', 1)[1])
        for item in items:
            ident = item.get('data_id', '')
            if not UUID.fullmatch(ident) or not _targets(item.get('fish') or ''):
                continue
            if re.search(r'실시간\s*진행|출조\s*안내|출동합니다|출조\s*모집', item.get('title') or ''):
                continue
            yield USHIN + '/' + ident, item.get('representative_url') or ident
        return
    raise ValueError('missing cards')


def _ushin(html, url, day):
    visible = html.split('<section class="fishing-result-outing-info-', 1)
    fields = re.findall(r'<p [^>]*__key">([^<]*)</p>\s*<p [^>]*__value">([^<]*)</p>', visible[1].split('</section>', 1)[0])
    metadata = dict(fields)
    when = _date(metadata['출조일'])
    published = _date(visible[0].split('__meta">등록 ', 1)[1])
    if not when <= published <= day:
        return []
    title = _plain(visible[0].split('<h1 ', 1)[1].split('>', 1)[1].split('</h1>', 1)[0])
    claimed = re.search(r'(\d{1,2})월\s*(\d{1,2})일', title)
    if claimed and (int(claimed[1]), int(claimed[2])) != (when.month, when.day):
        return []
    body = _plain(visible[0].split('__article">', 1)[1])
    body = re.split(r'이용\s*안내|출항\s*시간|선비\s*안내|예약\s*문의|계절별\s*어종', body, maxsplit=1)[0]
    place, site = _place(metadata.get('출항지', ''))
    common = dict(date=str(when), published=str(published), place=place, site=site, url=url, unit='party')
    return [row for k in _targets(metadata['어종']) for row in _observations(title+'\n'+body, k, common)]


def _dinak_list(html):
    """Dated personal accounts, not the adjacent commercial or booking boards."""
    if "class='subject'" not in html:
        raise ValueError('missing diary list')
    candidates = []
    for block in re.findall(r'<tr\b[^>]*>(.*?)</tr>', html, re.S):
        anchor = re.search(r"낚시인조황/view\?sYear=(\d{4})&seq=(\d{1,10})'>(.*?)</a>", block, re.S)
        if not anchor:
            continue
        title = _plain(anchor[3])
        if not (_targets(title) or re.search(r'꽝|빈손|몰황', title)) or PROMO.search(title):
            continue
        region = re.search(r"<td class='region'>(.*?)</td>", block, re.S)
        priority = 0 if re.search(r'꽝|빈손|몰황', title) else 1
        candidates.append((priority, DINAK + f'/view?sYear={anchor[1]}&seq={anchor[2]}',
                           _plain(region[1]) if region else ''))
    for _, url, region in sorted(candidates, key=lambda item: item[0]):
        yield url, region


def _dinak(html, url, day, region):
    header = html.split("id='jw-view'", 1)[1]
    published = _date(header.split("title='작성일' class='date'>", 1)[1])
    title = _plain(header.split("class='subject'>", 1)[1].split('</div>', 1)[0])
    article = header.split("class='contents'>", 1)[1].split("<div class='buttons'>", 1)[0]
    if "class='hidecontents'" in article:
        encoded = article.split("class='hidecontents' type='hidden' value='", 1)[1].split("' />", 1)[0]
        body = _plain(unescape(encoded))
    else:
        body = '\n'.join(_plain(s) for s in re.findall(r"<div class='explain'>(.*?)</div>", article, re.S))
    # Publication alone never establishes a trip date on this board.
    if re.search(r'\d+일\s*[,~∼-]\s*\d+일', title + '\n' + body):
        return []
    dates = re.findall(r'(?:출조일|낚시일|출조\s*날짜|조행일)\s*[:：]?\s*(20\d\d)[.년/-]\s*(\d{1,2})[.월/-]\s*(\d{1,2})',
                       title + '\n' + body)
    dates += re.findall(r'(20\d\d)[.년/-]\s*(\d{1,2})[.월/-]\s*(\d{1,2})일?\s*(?:출조|조행|낚시)', title + '\n' + body)
    if len(set(dates)) != 1:
        return []
    when = date(*map(int, dates[0]))
    if not when <= published <= day:
        return []
    place, site = _place(region)
    unit = 'facility' if '낚시공원' in title else ('party' if re.search(r'일행|우리|합계|단체|선장|선단|조사님', body) else 'individual')
    common = dict(date=str(when), published=str(published), place=place, site=site, url=url, unit=unit)
    reports = []
    for k in _targets(title + '\n' + body):
        if k not in title and not re.search(r'대상(?:어종|어)?\s*[:：]\s*' + k, body):
            continue
        observations = _observations(title + '\n' + body, k, common)
        if len(observations) == 1:
            # An explicitly labelled effort window can appear above the narrative.
            windows = re.findall(r'(?:실제\s*)?낚시\s*시간\s*[:：]\s*(' + CLOCK + r')\s*(?:부터|[~∼-])\s*(' + CLOCK + r')', body)
            if len(windows) == 1 and not observations[0]['start'] and not observations[0]['end']:
                observations[0]['start'], observations[0]['end'] = map(_clock, windows[0])
        reports.extend(observations)
    return reports


def collect(day: date, fetch):
    """The shared fetch enforces robots.txt, a per-host request cap and pacing."""
    rows, errors, scanned = [], [], 0
    seen, parties = set(), set()
    for page in (USHIN, USHIN+'?page=2', DINAK):
        diary = page == DINAK
        tag = 'dinak' if diary else 'ushin'
        try:
            index = fetch(page).decode('utf-8')
            reports = list((_dinak_list if diary else _ushin_list)(index))
        except Exception as exc:
            print('Korean listing unavailable', tag, type(exc).__name__)
            errors.append(tag+'-list')
            continue
        for url, key in reports[:4 if diary else 8]:
            if url in seen:
                continue
            seen.add(url)
            try:
                detail = fetch(url).decode('utf-8')
                found = _dinak(detail, url, day, key) if diary else _ushin(detail, url, day)
                scanned += 1
            except Exception as exc:
                print('Korean report unavailable', tag, type(exc).__name__)
                errors.append(tag+'-detail')
                continue
            for row in found:
                # Prefer the newest completed report to earlier live updates.
                identity = (key, row['date'], row['fish'], row['slot'])
                if diary or identity not in parties:
                    rows.append(row)
                    parties.add(identity)
    return dict(rows=rows, errors=sorted(set(errors)), scanned=scanned)
