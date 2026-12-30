from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from email.parser import BytesHeaderParser
from email.utils import parsedate_to_datetime
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import provider_tls
import time
ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://suisan-navi.pref.miyagi.jp/mizuage'
SPECIES = ('マサバ', 'マアジ', 'カタクチイワシ')
JST = timezone(timedelta(hours=9))
WEEK = timedelta(days=7)

def report_url(day):
    return f'{BASE}/day/mizuage_15234_{day:%Y%m%d}.html'

def request(url):
    time.sleep(0.7)
    reply = subprocess.check_output(['curl', '-fsSi', '--max-time', '25',
                                     '--retry', '1', '--suppress-connect-headers', *provider_tls.options(url), url])
    headers, body = reply.split(b'\r\n\r\n', 1)
    return evidence_headers(headers) + b'\r\n\r\n' + body

def evidence_headers(headers):
    # Keep dates, never session or load balancer cookies.
    return b'\r\n'.join(line for line in headers.splitlines()
                        if line.lower().startswith((b'http/', b'date:', b'last-modified:')))

def archive(path, payload):
    with path.open('xb') as stream:
        stream.write(gzip.compress(payload, mtime=0))

def timestamps(headers):
    status, headers = headers.split(b'\r\n', 1)
    if status.split()[1] != b'200':
        raise ValueError(f'Unexpected HTTP response {status!r}')
    meta = BytesHeaderParser().parsebytes(headers)
    modified, captured = (parsedate_to_datetime(meta[key]).astimezone(JST)
                          for key in ('Last-Modified', 'Date'))
    if modified > captured:
        raise ValueError('Modification date later than response')
    return modified, captured

def parse(day, payload, requested=SPECIES):
    headers, body = payload.split(b'\r\n\r\n', 1)
    modified, captured = timestamps(headers)
    html = body.decode()
    if not re.search(r'【市\s*場】石巻', html) or '単位：キロ' not in html:
        raise ValueError(f'Wrong market or unit {day}')
    stamps = re.findall(r'(\d{4})年(\d{1,2})月(\d{1,2})日(作成)?', html)
    landed, created = [date(int(y), int(m), int(d)) for y, m, d, _ in stamps]
    if not stamps[1][3] or day != landed or created < day or created != modified.date():
        raise ValueError(f'Date mismatch {day}, {created}, {modified}, {captured}')

    table = html.split('【水揚げトップ30】')[1].split('</table>')[0]
    values = {}
    for rank, tr in enumerate(re.findall(r'<tr>(.*?)</tr>', table, re.S), 1):
        cells = [c.strip() for c in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)]
        number, species, *gears, total = cells
        amounts = [Decimal(s.replace(',', '') or '0') for s in gears + [total]]
        if (int(number) != rank or species in values or len(gears) != 9 or not total
                or any(not q.is_finite() or q < 0 for q in amounts)
                or sum(amounts[:-1]) != amounts[-1]):
            raise ValueError(f'Invalid ranked total {day}, row {rank}')
        values[species] = amounts[-1]
    if not 0 < len(values) <= 30 or list(values.values()) != sorted(values.values(), reverse=True):
        raise ValueError(f'Unexpected ranking {day}')
    return {
        'published': created.isoformat(), 'modified': modified.isoformat(),
        'captured': captured.isoformat(), 'url': report_url(day),
        'kg': [float(values[s]) if s in values else None for s in requested],
        'minKg': float(sum(values[s] for s in requested if s in values)),
        'ranked': len(values), 'rankedKg': float(sum(values.values()))
    }
