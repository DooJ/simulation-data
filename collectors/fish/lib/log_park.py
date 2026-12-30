"""Osaka Bay facility reports. Fetch enforces domain, robots and interval limits."""
from collections import defaultdict
from datetime import date, timedelta
from html import unescape
import re
from unicodedata import normalize


AMA = 'https://amagasaki-uoturikouen.com'
TOTO = 'https://minnaga.com/system/totopark/contents/fish/'
LISTING = TOTO + 'fish_listup.php'
ARCHIVE = AMA + '/sitemap.xml'
MAX_DETAILS = 7  # plus one listing and at most four Amagasaki requests
FISH = {
    'チヌ': 'bream', 'クロダイ': 'bream', '黒鯛': 'bream',
    'ブリ': 'yellowtail', 'ハマチ': 'yellowtail', 'メジロ': 'yellowtail',
    'ツバス': 'yellowtail', 'ワラサ': 'yellowtail', 'イナダ': 'yellowtail',
    'アジ': 'jack', 'マアジ': 'jack', 'サバ': 'mackerel', 'マサバ': 'mackerel',
}
SUMMARY = re.compile('|'.join(FISH))
DETAIL = re.compile(r'fish_details\.php\?sea_id=(\d+)(?=[&"\'])')


def clean(s):
    s = unescape(re.sub('<[^>]*>', ' ', s))
    return ' '.join(normalize('NFKC', s).split())


def species(name):
    # Never merge シマアジ, ゴマサバ, キビレ or a mixed-species total.
    name = re.sub(r'^(?:[大中小豆](?:[~〜][大中小豆])?)(?=アジ|サバ)', '', name)
    return FISH.get(name.removesuffix('(マアジ)'))


def amount(value):
    match = re.fullmatch(r'(?:合計|合|計)? *([0-9]+(?:,[0-9]{3})*) *[匹尾]', value)
    return int(match[1].replace(',', '')) if match else None


def cells(table):
    for tr in re.findall(r'<tr\b[^>]*>(.*?)</tr>', table, re.I | re.S):
        yield [clean(c) for c in re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]>', tr, re.I | re.S)]


def report(url, day, place, fish, caught, slot):
    return dict(url=url, date=str(day), site='osaka', place=place, fish=fish, caught=caught,
                start=None, end=None, time=None, depthM=None, unit='facility', slot=slot)


def amagasaki(url, day, body):
    doc = body.decode('utf-8-sig')
    title = re.search(r'<title>(.*?)</title>', doc, re.I | re.S)
    stamp = re.search(r'(\d{4})年(\d+)月(\d+)(?:日|\()', clean(title[1])) if title else None
    if not stamp or date(*map(int, stamp.groups())) != day:
        raise ValueError('report date')
    counts = defaultdict(list)
    found = False
    for table in re.findall(r'<table\b[^>]*>(.*?)</table>', doc, re.I | re.S):
        rows = list(cells(table))
        if (not rows or len(rows[0]) < 3 or rows[0][:2] != ['魚種', 'サイズ']
                or rows[0][2] not in ('匹数(全体)', '匹数(全体')):
            continue
        found = True
        for row in rows[1:]:
            if len(row) >= 3 and (fish := species(row[0])):
                counts[fish].append(amount(row[2]))
    if not found:
        raise ValueError('missing facility totals')
    results = []
    for fish, values in counts.items():
        # A positive count proves presence. A zero requires all reported size
        # categories to say zero. Silence and malformed counts aren't zeros.
        caught = True if any(values) else False if all(v == 0 for v in values) else None
        results.append(report(url, day, '尼崎市立魚つり公園', fish, caught, 'daily'))
    return results


def detail_links(body, days):
    doc = body.decode('cp932', 'replace')
    anchors = list(re.finditer(r'<a\b[^>]*\bhref=["\']([^"\']+)["\']', doc, re.I))
    starts = []
    for anchor in anchors:
        link = DETAIL.search(anchor[1])
        if link and (not starts or starts[-1][0] != link[1]):
            starts.append((link[1], anchor.start()))
    if not starts:
        raise ValueError('listing unavailable')
    groups = defaultdict(list)
    seen = set()
    for i, (number, start) in enumerate(starts):
        block = clean(doc[start:starts[i+1][1] if i+1 < len(starts) else None])
        stamp = re.search(r'釣り公園 *(\d{4}-\d{2}-\d{2})', block)
        if not stamp or stamp[1] not in days or number in seen or not SUMMARY.search(block):
            continue
        seen.add(number)
        groups[stamp[1]].append((number, 'チヌ' in block))
    # Include recent corrections even when one day alone has many posts.
    for group in groups.values():
        group.sort(key=lambda x: not x[1])
    links = []
    while any(groups.values()) and len(links) < MAX_DETAILS:
        for stamp in days:
            if groups[stamp] and len(links) < MAX_DETAILS:
                number, _ = groups[stamp].pop(0)
                links.append((TOTO + 'fish_details.php?sea_id=' + number, days[stamp]))
    return links


def depth(gear):
    # Explicit rig setting only. One hiro is approximated by 1.5 m, as in FL-25.
    match = re.search(r'(?:タナ|棚) *(\d+(?:\.\d+)?)(?: *[~〜] *(\d+(?:\.\d+)?))? *(ヒロ|m)(?![a-z])', gear)
    if not match:
        return None, None
    scale = 1.5 if match[3] == 'ヒロ' else 1
    lo, hi = float(match[1])*scale, float(match[2] or match[1])*scale
    if not 0 < lo <= hi <= 500:
        return None, None
    return lo, hi if match[2] else None


def tottopark(url, day, body):
    doc = body.decode('cp932', 'replace')
    fields = clean(doc[doc.rfind('データ日付'):])
    stamp = re.search(r'(\d{4})年 *(\d+)月 *(\d+)日', fields)
    if not stamp or date(*map(int, stamp.groups())) != day:
        raise ValueError('report date')
    times = re.search(r'(\d+) *時? *[~〜] *(\d+) *時まで', fields)
    table = doc[doc.rfind('仕掛け'):].split('</table>')[0]
    if '釣果情報' not in fields or '仕掛け' not in table:
        raise ValueError('catch table')
    result, positions = [], defaultdict(int)
    for row in cells(table):
        if len(row) != 7 or not (fish := species(row[2])):
            continue
        positions[fish] += 1
        count = amount(row[4])
        # A named catch with size but without a count establishes presence only.
        present = bool(count) if count is not None else (
            True if not row[4] and re.search(r'[1-9]\d*(?:\.\d+)?cm', row[3]) else None)
        obj = report(url, day, 'とっとパーク小島', fish, present, str(positions[fish]))
        if times and 0 <= int(times[1]) < int(times[2]) < 24:
            obj.update(start=times[1].zfill(2)+':00', end=times[2].zfill(2)+':00')
        obj['depthM'], obj['depthMaxM'] = depth(row[5])
        result.append(obj)
    return result


def collect(day, fetch):
    """Recheck the current day and two preceding days. Never follow feed-supplied URLs."""
    dates = [day-timedelta(days=i) for i in range(3)]
    rows, errors = [], []
    scanned = 0

    def read(code, url, parse):
        nonlocal scanned
        scanned += 1
        try:
            return parse(fetch(url))
        except Exception:
            # Do not put source HTML, messages or names in the public status.
            errors.append(code)
            return []

    def listed(body):
        found = set(re.findall(rb'/fishing/(\d{8})\.html', body))
        if not found:
            raise ValueError('empty sitemap')
        return [d for d in dates if d.strftime('%Y%m%d').encode() in found]

    for when in read('ama-index', ARCHIVE, listed):
        url = AMA + '/fishing/' + when.strftime('%Y%m%d') + '.html'
        rows.extend(read('ama-report', url, lambda b: amagasaki(url, when, b)))
    days = {str(d): d for d in dates}
    for url, when in read('toto-index', LISTING, lambda b: detail_links(b, days)):
        rows.extend(read('toto-report', url, lambda b: tottopark(url, when, b)))
    return dict(rows=rows, errors=errors, scanned=scanned)
