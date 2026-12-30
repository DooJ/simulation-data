"""Extra reported kg for the trip planner only, independent of FL-20 forecasts."""
from datetime import date, datetime, timedelta
import csv
import gzip
from pathlib import Path
import subprocess
import zlib

if __package__:
    from . import live_inputs as live
else:
    import live_inputs as live

sales, miyagi = live.sales, live.miyagi
# FIPS has only a mixed '돔류' category. Never assign it to black seabream.
YELLOWTAIL = ('615610', '615620')
TARGETS = ('ブリ', 'クロダイ')
DAY = timedelta(days=1)


def korean_report(end, site, coop):
    report = sales.collect(end, 7, [coop], list(YELLOWTAIL))
    block = report['sites'][coop]
    stamp = datetime.fromisoformat(report['availableAt'])
    if (report['unit'] != 'kg' or block['name'] != live.COOP_NAMES[site]+'수산업협동조합'
            or stamp.tzinfo is None or stamp.astimezone(sales.KST).date() <= end
            or set(block['rows']) != {str(end-i*DAY) for i in range(7)}):
        raise ValueError('위판 자료의 조합·단위·날짜 오류')
    kg = {}
    for key, row in block['rows'].items():
        values = [row[c] for c in YELLOWTAIL if row[c] is not None]
        kg[key] = float(sum(values)) if values else None
    return report, kg


def collect(day: date, dest: Path, prior_inputs=None, previous=None):
    """Return newly inspected days. The parent retains previous reports by date."""
    if day > datetime.now(sales.KST).date():
        raise ValueError('미래 위판 조회 금지')
    rows, errors = {}, {}
    for site, coop in live.COOPS.items():
        known = (previous or {}).get(site, {}).get('yellowtail', {})
        for lag in (1, 8, 15, 22):
            end = day-lag*DAY
            if lag > 1 and all(str(end-i*DAY) in known for i in range(7)):
                continue
            try:
                report, kg = korean_report(end, site, coop)
                live.save(dest/f'trip-fips-{coop}-{end}.json', report)
                rows.setdefault(site, {}).setdefault('yellowtail', {}).update(kg)
            except (OSError, ValueError, TypeError, KeyError, IndexError,
                    csv.Error, subprocess.SubprocessError) as exc:
                errors[site+'-'+str(end)] = type(exc).__name__
                break

    # Reuse original editions with their HTTP timestamps, without a second
    # request to the market. Newer editions take precedence over prior files.
    for lag in range(1, 29):
        landed = day-lag*DAY
        name = f'ishinomaki-{landed}.http.gz'
        path = dest/name
        if not path.is_file() and prior_inputs is not None:
            path = prior_inputs/name
        if not path.is_file():
            continue
        try:
            report = miyagi.parse(landed, gzip.decompress(path.read_bytes()), requested=TARGETS)
            if (not live.usable(report['modified'], str(landed), report['captured'], miyagi.JST)
                    or datetime.fromisoformat(report['captured']).astimezone(miyagi.JST).date() > day):
                raise ValueError('이시노마키 일보 시각 오류')
            for key, value in zip(('yellowtail', 'bream'), report['kg'], strict=True):
                rows.setdefault('miyagi', {}).setdefault(key, {})[str(landed)] = value
        except (OSError, EOFError, zlib.error, ValueError, TypeError, IndexError,
                KeyError, ArithmeticError, AttributeError) as exc:
            errors['miyagi-'+str(landed)] = type(exc).__name__
    if errors:
        live.save(dest/'trip-landings-errors.json', errors)
    return rows
