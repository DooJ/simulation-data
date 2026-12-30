"""Daily FishLab ocean and landing snapshots, independent of catch outcomes.

All requests finish before a forecast can be issued. A backfilled day becomes
available at its first local receipt, never at the nominal observation time.
The caller owns a fresh, private directory and persists the returned records.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
from time import sleep

# FL-19's numerical modules use sibling imports when run as standalone scripts.
if __package__:
    package_dir = str(Path(__file__).resolve().parent)
    if package_dir not in sys.path:
        sys.path.insert(0, package_dir)
import asof_currents as currents
import asof_miyagi as miyagi
import asof_sst as coral
import fetch_daily_sales as sales

DAY = timedelta(days=1)
UTC = timezone.utc
SITES = coral.SITES
# One fixed cooperative per region avoids changing area weights on a failure.
COOPS = {'kr-south': '353', 'kr-west': '317', 'kr-east': '351', 'kr-jeju': '369'}
COOP_NAMES = {'kr-south':'거제', 'kr-west':'서천군', 'kr-east':'포항', 'kr-jeju':'성산포'}
CODES = ('610820', '619320', '614420')  # mackerel, jack mackerel, anchovy
SOURCES = {'sst': 'NOAA CoralTemp v3.1', 'flow': 'HYCOM GOFS 3.1 / ESPC-D-V02',
           'miyagi': 'みやぎ水産NAVIより · 이시노마키 양륙 상위 30종',
           **{s: '해양수산부 수산정보포털 · '+name+'수협 선어' for s,name in COOP_NAMES.items()}}


def now():
    return datetime.now(UTC).isoformat()


def save(path, obj):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(obj, stream, ensure_ascii=False, default=float, allow_nan=False)


def error(out, key, exc):
    # Public status metadata should not contain a curl command, URL or file path.
    out['errors'][key] = '자료 수집 또는 형식 확인 실패 ('+type(exc).__name__+')'


def sst_rows(file, site, end, count, stamps):
    _, url, west, north = coral.subset(site, end, count)
    coral.download((file, url))
    captured = now()
    coords = coral.points(site)
    rows = {}
    for frame in coral.frames(file.read_bytes(), end, count, west, north):
        key = frame[0]
        if key not in stamps or not usable(stamps[key], key, captured):
            continue
        temps = [coral.aggregate(frame, *p, allow_sparse=True)['temp'] for p in coords]
        fronts = [coral.front(frame, *p, coords)['gradient'] for p in coords]
        rows[key] = dict(updated=stamps[key], captured=captured, temps=temps, fronts=fronts)
    return rows, dict(url=url, captured=captured)


def usable(stamp, day, captured, zone=UTC):
    source, received = (datetime.fromisoformat(t) for t in (stamp, captured))
    return (source.tzinfo is not None and received.tzinfo is not None
            and date.fromisoformat(day) <= source.astimezone(zone).date() and source <= received)


def sst(day, dest, previous, out):
    days = [str(day-i*DAY) for i in range(29, 1, -1)]
    stamps = {}
    for year in sorted({d[:4] for d in days}):
        page = dest / f'noaa-{year}.html'
        try:
            coral.download((page, coral.BASE+year+'/'))
            stamps.update(coral.file_times(page.read_text()))
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            error(out, 'sst-'+year, exc)
    available = [d for d in days if d in stamps and usable(stamps[d], d, now())]
    if days[-1] not in available:
        out['errors']['sst'] = '최근 수온 파일 미공개'
    files = {}
    for site in SITES:
        known = previous.get('sst', {}).get(site, {})
        pending = [d for d in available if known.get(d, {}).get('updated') != stamps[d]]
        if not pending:
            continue
        # A single DAP slice fills the entire gap, but only add missing/revised days.
        end = date.fromisoformat(pending[-1])
        count = (end - date.fromisoformat(pending[0])).days+1
        file = dest / f'{site}-{end}-{count}.dods'
        try:
            rows, files[file.name] = sst_rows(file, site, end, count, stamps)
            if any(d not in rows for d in pending):
                raise ValueError('수온 일자 누락')
            out['sst'][site] = {d: rows[d] for d in pending}
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
            error(out, 'sst-'+site, exc)
    save(dest / 'noaa.json', files)


def current_files(plan):
    # The provider sometimes resets a connection before sending the headers.
    # Retry that transport failure once, never a rejected/changed data format.
    try:
        return currents.fetch(plan)
    except subprocess.CalledProcessError as exc:
        if exc.returncode not in (7, 28, 52, 55, 56):
            raise
        sleep(2)
        return currents.fetch(plan)


def flow(day, dest, previous, out):
    # First request the four weekly points actually used today. Backfill up
    # to one week of missed daily captures. The moving window fills naturally
    # as the server runs, without 28 expensive requests on its first day.
    for lag in (2,9,16,23,3,4,5,6,7,8):
        d = day-lag*DAY
        key = str(d)
        # Avoid large repeat downloads. Always recheck the most recent day.
        if lag>2 and all(key in previous.get('flow', {}).get(s, {}) for s in SITES):
            continue
        plan = [(None, list(SITES), [d])]
        try:
            raw, headers = current_files(plan)
            captured = now()
            save(dest / f'hycom-{key}.json', dict(captured=captured,raw=raw,headers=headers))
            result = currents.build(raw, headers, plan)
            for site, rows in result['sites'].items():
                if key in rows and usable(rows[key]['updated'],key,captured):
                    out['flow'].setdefault(site,{})[key] = dict(rows[key],captured=captured)
            if result['rejected']:
                out['errors']['flow-'+key] = '유속 개별 성분 누락 또는 시간평균 자료'
        except (OSError, ValueError, TypeError, IndexError, KeyError, subprocess.SubprocessError, SystemExit) as exc:
            # The historical one-shot collector raises SystemExit on a missing t000 file.
            error(out, 'flow-'+key, exc)
            if isinstance(exc, (OSError, subprocess.SubprocessError)):
                # Do not repeat a network outage across the remaining dates.
                break


def food(out, site, day, values, captured):
    out['food'].setdefault(site,{})[day] = values
    out['foodTimes'].setdefault(site,{})[day] = captured


def korean(day, dest, previous, out):
    for site, code in COOPS.items():
        known = previous.get('food', {}).get(site,{})
        for lag in (1,8,15,22,29):
            end = day-lag*DAY
            if lag>1 and all(str(end-i*DAY) in known for i in range(7)):
                continue
            try:
                report = sales.collect(end, 7, [code], list(CODES))
                save(dest/f'fips-{code}-{end}.json',report)
                block = report['sites'][code]
                if report['unit']!='kg' or block['name'] != COOP_NAMES[site]+'수산업협동조합':
                    raise ValueError('위판 조합 또는 단위 변경')
                for key, row in block['rows'].items():
                    values = [float(row[c]) if row[c] is not None else None for c in CODES]
                    food(out,site,key,values,report['availableAt'])
            except (OSError, ValueError, TypeError, IndexError, KeyError, subprocess.SubprocessError) as exc:
                error(out,'food-'+site+'-'+str(end),exc)
                break


def japan(day, dest, previous, out):
    # Use the published market calendar so weekends, closures, and unpublished
    # reports do not become zero-weight sightings or spurious API failures.
    candidates = [day-lag*DAY for lag in range(1,30)]
    dates = set()
    for month in sorted({d.strftime('%Y%m') for d in candidates}):
        try:
            page = miyagi.request(miyagi.BASE+'_'+month)
            miyagi.archive(dest/f'ishinomaki-{month}.http.gz',page)
            matches = re.findall(rf'mizuage_15234_{month}(\d\d)\.html', page.decode())
            dates.update(date.fromisoformat(month+d) for d in matches)
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
            error(out, 'miyagi-'+month, exc)
    known = previous.get('food',{}).get('miyagi',{})
    if not any(d in dates for d in candidates[:7]):
        out['errors']['miyagi'] = '최근 7일 이시노마키 일보 없음'
    for day_report in candidates:
        key = str(day_report)
        if day_report not in dates or (key in known and day_report < day-3*DAY):
            continue
        try:
            payload = miyagi.request(miyagi.report_url(day_report))
            captured = now()
            miyagi.archive(dest/f'ishinomaki-{key}.http.gz',payload)
            row = miyagi.parse(day_report,payload)
            if not usable(row['modified'], key, captured, miyagi.JST):
                raise ValueError('미야기 일보 시각 오류')
            food(out,'miyagi',key,row['kg'],captured)
        except (OSError, ValueError, TypeError, IndexError, KeyError, subprocess.SubprocessError) as exc:
            error(out, 'miyagi-'+key, exc)


def collect(day: date, dest: Path, previous: dict) -> dict:
    """Write raw captures once and return incoming rows only. No network on import."""
    dest.mkdir(parents=True,exist_ok=True)
    if any(dest.iterdir()):
        raise FileExistsError('수신 자료는 빈 디렉터리에만 기록합니다.')
    if day>datetime.now(miyagi.JST).date():
        raise ValueError('미래 관측 조회 금지')
    out = dict(sst={},flow={},food={},foodTimes={},errors={},sources=dict(SOURCES))
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [(fn, pool.submit(fn,day,dest,previous,out)) for fn in (sst,flow,korean,japan)]
        for fn, job in jobs:
            try:
                job.result()
            except Exception as exc:
                error(out,fn.__name__,exc)
    out['availableAt'] = now()
    save(dest/'inputs.json',out)
    return out
