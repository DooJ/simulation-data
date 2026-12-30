"""Extract dated personal outings from TSURINEWS public full-text RSS.

Use only the reports inside the listings. Never follow embedded links, store
bylines, infer zeroes from unmentioned species or use posting time as catch time.
"""
from datetime import date, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
import re
from unicodedata import normalize
from urllib.parse import quote, quote_plus
from xml.etree import ElementTree as ET

JST = timezone(timedelta(hours=9))
RECENT_DAYS = 90
TAGS = ('関西エリア', 'アジング', 'クロダイ（チヌ）', 'サバ',
        'ブリ（ワカシ・イナダ・ワラサ・ツバス・ハマチ', '宮城県')
FEEDS = tuple('https://tsurinews.jp/tag/' + quote(tag).lower() + '/feed/' for tag in TAGS)
# Regional searches include reports that were not assigned a species tag.
FEEDS += tuple('https://tsurinews.jp/feed/?s=' + quote_plus(query)
               for query in ('大阪湾 チヌ', '岸和田 チヌ', '若狭湾', '敦賀 アジ', '女川港'))
CONTENT = '{http://purl.org/rss/1.0/modules/content/}encoded'
# Restrict geography to named ports and waters, not whole prefectures.
PLACES = {
    'osaka': ('大阪南港魚つり園', '大阪南港フェリーターミナル', '大阪南港', '大阪湾',
              '大阪港', '垂水漁港', '神戸港', '神戸空港', '武庫川一文字', '岸和田沖一文字',
              '岸和田一文字', '貝塚人工島', '泉大津', '泉佐野', '深日港', '谷川港', '加太港'),
    'fukui': ('若狭湾', '舞鶴湾', '舞鶴港', '小浜湾', '小浜港', '敦賀湾', '敦賀港',
              '世久見湾', '宮津湾', '宮津港', '若狭大島'),
    'miyagi': ('石巻港', '石巻湾', '石巻沖', '石巻漁港', '女川港', '女川湾',
               '雄勝漁港', '牡鹿半島', '鮎川港', '田代島', '網地島')
}
FISH = {
    'jack': r'(?:マアジ|アジ(?!ング|ア)|鯵)',
    'bream': r'(?:クロダイ|チヌ|黒鯛)',
    'yellowtail': r'(?:(?<!ドン)ブリ(?!ーム)|メジロ|ワラサ|ハマチ|イナダ|ツバス|ワカシ|鰤)',
    'mackerel': r'(?:マサバ|サバ(?!キ|フグ)|鯖)'
}
DATE = re.compile(r'(?<!\d)(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日(?!間)')
CLOCK = r'(?<!\d)(午前|午後)?([01]?\d|2[0-3])(?:時(?:([0-5]?\d)分|(半))?|:([0-5]\d))(?![\d間分頃ご約前台過])'
DEPTH = re.compile(r'(?:タナ|棚|レンジ|水面から)\s*(?:を|は|が|の)?\s*約?'
                   r'(\d+(?:\.\d+)?)\s*(?:m|メートル)?\s*'
                   r'(?:[~〜～\-](\d+(?:\.\d+)?))?\s*(?:m(?!m)|メートル)')


def _plain(body):
    # Preserve section boundaries for entries covering multiple fishing dates.
    # A heading may summarise other anglers' catches. Retain only dated headings.
    body = re.sub(r'<h[2-5]\b[^>]*>(.*?)</h[2-5]>',
                  lambda m: '\n' + m[1] + '\n' if DATE.match(normalize('NFKC', m[1])) else '\n',
                  body, flags=re.I | re.S)
    body = re.sub(r'</?(?:p|h[2-5]|br)\b[^>]*>', '\n', body, flags=re.I)
    body = normalize('NFKC', unescape(re.sub(r'<[^>]*>', '', body)))
    lines = [s.strip() for s in body.splitlines() if s.strip()
             and not re.search(r'リアルタイム天気|提供:|この記事は.*掲載|^<.*ライター|'
                               r'執筆時点|営業時間|短縮営業|公開日時', s)]
    return '\n'.join(lines)


def _dated(text, published):
    # "July 11 and 18" is not enough to split the report on its own. Require
    # two separate dated sections, expanding only the repeated day heading.
    pair = re.search(r'(\d{1,2})月(\d{1,2})日と(\d{1,2})日', text)
    if pair and int(pair[2]) < int(pair[3]):
        text = re.sub(r'(?m)^(?:翌週|翌日)?' + pair[3] + r'日(?=は|も|、|\()',
                      pair[1] + '月' + pair[3] + '日', text)
    dates = {}
    for match in DATE.finditer(text):
        year, month, day = match.groups()
        y = int(year) if year else published.year - (int(month) > published.month)
        try:
            value = date(y, int(month), int(day))
        except ValueError:
            return []
        if not 0 <= (published - value).days <= 90:
            return []
        dates.setdefault(value, match.start())
    if not dates or len(dates) > 3 or min(dates.values()) > 600:
        return []
    if len(dates) == 1:
        if re.search(r'\d+月\d+日(?:と|、|・|から|〜|~)\d+日|翌日も釣行', text):
            return []
        return [(next(iter(dates)), text)]
    # Only split where new outings have their own date at a paragraph start.
    starts = []
    for line in text.splitlines(keepends=True):
        match = DATE.match(line)
        if match:
            key = tuple(map(int, match.groups()[1:]))
            when = next((d for d in dates if (d.month, d.day) == key), None)
            if when and (not starts or starts[-1][0] != when):
                starts.append((when, []))
        if starts:
            starts[-1][1].append(line)
    if [x[0] for x in starts] != sorted(dates):
        return []
    return [(d, ''.join(lines)) for d, lines in starts]


def _clock(pattern, text):
    hits = set()
    for m in re.finditer(CLOCK + pattern, text):
        period, hours, minutes, half, colon = m.groups()
        h = int(hours)
        if period:
            if not 1 <= h <= 12:
                continue
            h = h % 12 + 12 * (period == '午後')
        hits.add('%02d:%02d' % (h, int(minutes or colon or (30 if half else 0))))
    return next(iter(hits)) if len(hits) == 1 else None


def _target(context, kind, alias):
    target = bool(re.search(r'(?:本命の|狙いの|狙いは|ターゲットは)' + alias +
                            '|' + alias + r'(?:を狙|狙い|釣りに|を求め)', context))
    if kind == 'jack':
        target |= 'アジング' in context
    if kind == 'bream':
        target |= 'チニング' in context
    return target


def _outcome(text, kind, alias, intro=''):
    target = _target(intro + '\n' + text, kind, alias)
    # A hit without a landed fish, a size or a fish in the water is not a catch.
    landed = (alias + r'(?:を(?:釣った|釣り上げた|キャッチ(?:した|できた|$)|ゲットした|手中にした)|が釣れた|'
              r'(?:を|が|は)?(?:計|合計)?[1-9]\d*(?:匹|尾|枚|本)(?!も釣れず))'
              r'|[1-9]\d*(?:匹|尾|枚|本)の' + alias + r'を(?:キャッチ|確保|釣り上げ)')
    success = False
    miss = False
    for sent in re.split(r'[。!\n]', text):
        if re.search(r'前回|先週|昨日|釣友|同行者|先行者|周りの|とのこと|船中|釣果情報|'
                     r'周囲の|隣の|常連|別の釣り人|他の釣り人|前日|昨年|狙うなら|目標|釣れたら|釣れずにいた', sent):
            continue
        if re.search(landed, sent):
            success = True
        if re.search(alias + r'(?:は|が|を)?(?:全く|結局|一匹も|1匹も)?'
                     r'(?:釣れなかった|釣れず(?:$|に終了|じまい)|0(?:匹|尾|枚|本)|'
                     r'ボウズ|不発で終了|の姿を見ることはできなかった)', sent):
            miss = True
    if success and miss:
        return None
    if success:
        return True
    if target and (miss or re.search(r'(?:^|[。\n、])(?:結局|完全|そのまま)?ボウズ(?:で納竿|に終わった|で終了)', text)):
        return False
    return None


def _rows(item, url, published):
    title = item.findtext('title', '')
    if re.search(r'釣果速報|釣果情報|釣果特選|釣果\d+選|釣況|振り返る|年間|釣果まとめ', title):
        return
    text = _plain(item.findtext(CONTENT, ''))
    intro = text[:220] + ' ' + title
    if not re.search(r'釣行|釣り|狙い|アジング|チニング|ジギング|筆者|釣った', intro):
        return
    places = [(site, name) for site, names in PLACES.items() for name in names if name in intro]
    if not places or len({site for site, name in places}) != 1:
        return
    # "Osaka Bay" can accompany a more specific port. Two distinct ports
    # in the same area, on the other hand, leave the location ambiguous.
    precise = [(s, n) for s, n in places if n not in ('大阪湾', '若狭湾', '石巻湾')]
    site, place = max(precise or places, key=lambda p: len(p[1]))
    if any(name not in place and name != place.replace('岸和田沖一文字', '岸和田一文字')
           for _, name in precise):
        return
    trips = _dated(text, published)
    shared = text.split('\n', 1)[0] if len(trips) > 1 else ''
    for when, part in trips:
        # Do not transfer times or lure settings between species in one outing.
        outcomes = {k: _outcome(part, k, pattern, shared) for k, pattern in FISH.items()}
        depths = {(float(m[1]), float(m[2]) if m[2] else None)
                  for m in DEPTH.finditer(part)
                  if not re.search(r'底(?:から|より)[^。\n]{0,12}$', part[max(0, m.start()-16):m.start()])}
        lo, hi = next(iter(depths)) if len(depths) == 1 else (None, None)
        if (not lo or not lo <= (hi if hi is not None else lo) <= 500
                or sum(v is not None for v in outcomes.values()) > 1):
            lo = hi = None
        for kind, caught in outcomes.items():
            if caught is None:
                continue
            bite = _clock(r'(?:に|、|\s)*' + FISH[kind] +
                          r'(?:を(?:キャッチ|釣り上げ|ゲット)|が釣れた)', part) if caught else None
            yield dict(url=url, date=str(when), published=str(published), place=place, site=site,
                       fish=kind, caught=caught, unit='individual', slot=str(when),
                       targeted=_target(shared+'\n'+part,kind,FISH[kind]),
                       start=_clock(r'(?:に|から|、|\s)*(?:釣行開始|釣り開始|実釣開始|釣りを開始)', part),
                       end=_clock(r'(?:に|で|、|\s)*(?:納竿|釣行終了|釣り終了)', part),
                       time=bite, depthM=lo, depthMaxM=hi)


def collect(day, fetch):
    rows, errors, seen = [], [], set()
    for i, feed in enumerate(FEEDS):
        try:
            body = fetch(feed)
            if len(body) > 4_194_304 or b'<!DOCTYPE' in body.upper():
                raise ValueError('unexpected content')
            items = ET.fromstring(body).findall('./channel/item')
            if not items or not any(it.findtext(CONTENT) for it in items):
                raise ValueError('missing content')
        except Exception:
            errors.append('jp-feed-%d' % i)
            continue
        for item in items:
            url = item.findtext('link', '').strip()
            if url in seen or not re.fullmatch(r'https://tsurinews\.jp/[0-9]+/', url):
                continue
            try:
                timestamp = parsedate_to_datetime(item.findtext('pubDate', ''))
                if timestamp.tzinfo is None:
                    raise ValueError('missing timezone')
                published = timestamp.astimezone(JST).date()
            except (ValueError, TypeError, OverflowError):
                continue
            if not 0 <= (day - published).days <= RECENT_DAYS:
                continue
            seen.add(url)
            rows.extend(_rows(item, url, published))
    return {'rows': rows, 'errors': errors, 'scanned': len(seen)}
