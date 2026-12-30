"""Publish bounded marine observations, landing totals and anonymous outing counts."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import argparse
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / 'public/fish/latest.json'
sys.path.insert(0, str(HERE / 'lib'))
import live_actual
import live_inputs
import log_sources
import provider_tls
import trip_daily
from readings import LOCAL, FIELDS, LABELS, local, merge_window, valid_number
from trip_marine import SITES, FIELDS as MARINE_FIELDS


def counts(rows):
    return dict(yes=sum(r['caught'] is True for r in rows),
                no=sum(r['caught'] is False for r in rows),
                unknown=sum(r['caught'] is None for r in rows),
                sessions=sum(bool(r['start'] and r['end']) for r in rows),
                times=sum(bool(r['time']) for r in rows),
                depths=sum(r['depthM'] is not None for r in rows))


def aggregate(batch):
    # No free text, source links, identifiers, timestamps or individual records.
    status = {k: dict(scanned=int(v['scanned']), accepted=int(v['accepted']), errors=len(v['errors']))
              for k, v in batch['sources'].items() if k in log_sources.HOSTS}
    rows = batch['rows']
    units = {u: counts([r for r in rows if r['unit'] == u])
             for u in ('individual', 'party', 'facility')}
    targets = [r for r in rows if r['unit'] == 'individual' and r['targeted']]
    areas = {}
    for site in SITES:
        for fish in log_sources.FISH:
            selected = [r for r in targets if r['site']==site and r['fish']==fish]
            boats = [r for r in rows if r['unit']=='party' and r['site']==site and r['fish']==fish]
            if selected or boats:
                area = areas[site+'/'+fish] = counts(selected)
                if boats:
                    area['party'] = counts(boats)
    return dict(version=1, sample='public', day=batch['day'], sources=status,
                partial=any(s['errors'] for s in status.values()), units=units,
                targets=counts(targets), areas=areas)


def monthly(old, new, day):
    if new['unit'] != 'kg':
        raise ValueError('expected kg')
    out = {s: {} for s in LABELS}
    for src in [old, new]:
        for site, totals in src['sites'].items():
            for ym, kg in totals.items():
                if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', ym) or ym >= day[:7]:
                    raise ValueError('incomplete month')
                quality = src['quality'][site][ym]
                if quality == 'missing' or int(ym[:4]) < int(day[:4])-2:
                    continue
                if not (quality=='partial' and kg is None or
                        quality in ('annual', 'provisional') and valid_number(kg, 0, 1e12)):
                    raise ValueError('monthly data')
                if out[site].get(ym, (None, None))[1]=='annual' and quality!='annual':
                    continue
                out[site][ym] = (kg, quality)
    def project(i):
        return {s: {m: row[i] for m, row in totals.items()} for s, totals in out.items()}
    return dict(unit='kg', sites=project(0), quality=project(1))


def build(previous, incoming, actual, marine, reports, cutoff):
    day = str(cutoff.date())
    if day < previous.get('day','') or reports['day']!=day or local(reports['receivedAt'])>cutoff:
        raise ValueError('inconsistent issue dates')
    state = previous.get('observations', {})
    window = merge_window(state.get('window', {}), incoming, cutoff)
    fresh = merge_window({}, incoming, cutoff)
    observed = {k: sum(map(len, fresh[k].values())) for k in FIELDS}
    if not any(observed.values()):
        raise ValueError('no new marine or market inputs')
    totals = monthly(state.get('actual', {'sites':{}}), actual, day)
    trip, landings = trip_daily.build(marine, window, dict(
        trip=previous.get('trip', {}), tripLandings=state.get('landings', {})), cutoff)
    trip['logs'] = aggregate(reports)
    status = dict(sources=live_inputs.SOURCES, observations=observed,
                  inputs=sorted(incoming['errors']), actual=sorted(actual['errors']),
                  incomplete=bool(incoming['errors'] or actual['errors'] or trip['errors'] or trip['logs']['partial']))
    return dict(schema=1, day=day, issuedAt=cutoff.isoformat(), status=status, trip=trip,
                observations=dict(window=window, actual=totals, landings=landings))


def validate(data):
    def require(ok):
        if not ok:
            raise ValueError('invalid public fish snapshot')
    day, cutoff = data['day'], local(data['issuedAt'])
    require(set(data)=={'schema','day','issuedAt','status','trip','observations'})
    require(data['schema']==1 and day==str(cutoff.date()))
    t, state = data['trip'], data['observations']
    require(t['day']==day and t['issuedAt']==data['issuedAt'] and set(t['sites'])==set(SITES))
    require(set(state)=={'window','actual','landings'})
    require(merge_window({}, state['window'], cutoff)==state['window'])
    require(monthly({'sites':{}},state['actual'], day)==state['actual'])
    require(all(re.fullmatch(r'[a-zA-Z0-9_-]{1,60}', k)
                for k in data['status']['inputs']+data['status']['actual']+t['errors']))
    for site in t['sites'].values():
        for d, fields in site['marine'].items():
            require(day<=d and (date.fromisoformat(d)-cutoff.date()).days<7)
            require(isinstance(fields,dict) and set(fields)-{'wave'}==set(MARINE_FIELDS)-{'wave'})
            for name, values in fields.items():
                _, _, low, high = MARINE_FIELDS[name]
                require(isinstance(values,list) and len(values)==25 and
                        all(v is None or valid_number(v,low,high) for v in values))
    logs = t['logs']
    require(logs['sample']=='public' and logs['day']==day and
            set(logs)=={'version','sample','day','sources','partial','units','targets','areas'})
    require(set(logs['sources'])<=set(log_sources.HOSTS))
    require(set(logs['units'])=={'individual','party','facility'})
    for name, area in logs['areas'].items():
        s, f = name.split('/')
        require(s in SITES and f in log_sources.FISH)
    def numeric(obj):
        allowed = {'scanned','accepted','errors','yes','no','unknown','sessions','times','depths'}
        for key, val in obj.items():
            if key=='party':
                numeric(val)
            else:
                require(key in allowed and type(val) is int and 0<=val<=100000)
    for group in [logs['targets'], *logs['areas'].values(), *logs['units'].values(), *logs['sources'].values()]:
        numeric(group)
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',',':'), sort_keys=True)
    require(len(raw.encode()) < 2*1024*1024 and not re.search(
        r'://|"(?:url|id|place|rows|forecasts|verification|active|model|author|email|phone|html|cookie|token)":',raw,re.I))
    return raw+'\n'


def collect(previous, day):
    obs = previous['observations']
    with TemporaryDirectory() as tmp, provider_tls.chain(Path(tmp)), ThreadPoolExecutor(max_workers=3) as pool:
        root = Path(tmp)
        logs = pool.submit(log_sources.collect, day)
        totals = pool.submit(live_actual.collect, day, root/'actual', obs['actual'])
        incoming = live_inputs.collect(day, root/'marine', obs['window'])
        trip = trip_daily.collect(day, root/'marine', None, obs['landings'])
        actual, reports = totals.result(), logs.result()
        return build(previous, incoming, actual, trip, reports, datetime.now(LOCAL))


def due(previous, now):
    issued = local(previous['issuedAt'])
    if issued >= now:
        return False
    if issued.date() < now.date():
        return True
    if now.hour >= 17:
        return issued.hour < 17
    # Permit one pre-schedule upgrade of an older issue without wave fields.
    # A null forecast is already in the new format, not a reason to rerun.
    rows = [row for site in previous['trip']['sites'].values() for row in site['marine'].values()]
    return bool(rows) and all('wave' not in row for row in rows)


def wave_days(data):
    return {(key, day) for key, site in data['trip']['sites'].items()
            for day, row in site['marine'].items()
            if 'wave' in row and None not in row['wave'][:24]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    data = json.loads(OUT.read_text())
    validate(data)
    now = datetime.now(LOCAL)
    if not args.check and due(data, now):
        previous = data
        data = collect(previous, now.date())
        text = validate(data)
        if previous['day']==str(now.date()) and now.hour<17:
            existing = {(k, d) for k, s in previous['trip']['sites'].items() for d in s['marine']}
            if not existing <= wave_days(data):
                raise ValueError('incomplete wave upgrade, retaining previous issue')
        tmp = OUT.with_suffix('.tmp')
        tmp.write_text(text)
        tmp.replace(OUT)
    print('fish', data['issuedAt'], data['status']['observations'], 'partial:', data['status']['incomplete'],
          'complete wave site-days:', len(wave_days(data)), '/', len(SITES)*7)


if __name__=='__main__':
    main()
