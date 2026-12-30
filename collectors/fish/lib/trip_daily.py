"""Issue the fishing planner separately from the monthly yellowtail forecast."""
from datetime import date, datetime, timedelta
from statistics import mean
from concurrent.futures import ThreadPoolExecutor
from math import isfinite
from readings import LOCAL, local
import trip_marine

DAY = timedelta(days=1)
# Indices of the nearest existing NOAA route samples to the planning areas.
NEAREST = {'kr-west':0, 'kr-east':0, 'kr-south':2, 'kr-jeju':0, 'miyagi':0, 'fukui':0}


def collect(day, dest, prior_inputs, previous):
    import trip_landings
    out = dict(day=str(day), marine={}, landings={}, errors=[])
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {'marine':pool.submit(trip_marine.collect, day, dest),
                'landings':pool.submit(trip_landings.collect, day, dest, prior_inputs, previous)}
        for key, job in jobs.items():
            try:
                out[key] = job.result()
            except Exception as exc:
                # A failed optional feed must not cancel publication of the other feeds.
                out['errors'].append(key+'-'+type(exc).__name__)
    if (dest/'trip-landings-errors.json').is_file():
        out['errors'].append('landings-partial')
    if any(None in row['wave'] for days in out['marine'].values() for row in days.values()):
        out['errors'].append('wave-partial')
    out['receivedAt'] = datetime.now(LOCAL).isoformat()
    return out


def paired(rows, day):
    """Compare each recent report with available same-weekday reports, same market."""
    samples, paired_days = [], []
    for lag in range(1,8):
        d = day-lag*DAY
        kg = rows.get(str(d))
        if kg is None:
            continue
        samples.append((str(d),kg))
        history = [rows.get(str(d-i*DAY)) for i in (7,14,21)]
        valid = [v for v in history if v is not None]
        if valid:
            paired_days.append((kg,mean(valid)))
    now = sum(a for a,b in paired_days)
    before = sum(b for a,b in paired_days)
    # Symmetric bounded index. No evidence for a change if only one day pairs.
    change = (now-before)/(now+before) if len(paired_days)>=2 and now+before>0 else None
    return dict(last=samples[0][0] if samples else None, n=len(samples),
                kg=round(sum(v for _,v in samples),3) if samples else None,
                pairs=len(paired_days), change=round(change,5) if change is not None else None)


def build(batch, window, previous, cutoff):
    day = cutoff.date()
    stamp = local(batch['receivedAt'])
    if stamp.date()!=day or stamp>cutoff or batch['day']!=str(day):
        raise ValueError('출조 수신 시각 오류')
    sites, carry = {}, {}
    previous = previous or {}
    for site in trip_marine.SITES:
        old = previous.get('trip',{}).get('sites',{}).get(site,{})
        marine = batch['marine'].get(site,{})
        # A sea cell can contain only nulls even when neighbouring cells are fine.
        # Keep a single issue per site and never replace a usable issue with blanks.
        if not any(len(values)==25 and None not in values for row in marine.values()
                   for key,values in row.items() if key in ('level','temp','speed')):
            marine = {}
        marine_day = str(day) if marine else old.get('marineDay')
        if not marine and marine_day and str(day-2*DAY)<=marine_day<str(day):
            marine = {d:row for d,row in old.get('marine',{}).items() if d>=str(day)}
        sst, flow = None, None
        if site in NEAREST:
            for d, row in sorted(window['sst'][site].items(),reverse=True):
                t = row['temps'][NEAREST[site]]
                if t is not None and str(day-7*DAY)<=d<str(day):
                    sst = dict(day=d,temp=t)
                    break
            for d, row in sorted(window['flow'][site].items(),reverse=True):
                if str(day-7*DAY)<=d<str(day):
                    flow = dict(day=d,u=row['u'],v=row['v'])
                    break
        amounts = {}
        food = window['food'].get(site,{})
        for i,fish in enumerate(('mackerel','jack','anchovy')):
            amounts[fish] = paired({d:v[i] for d,v in food.items()},day)
        carry[site] = {}
        for fish in ('yellowtail','bream'):
            source = previous.get('tripLandings',{}).get(site,{}).get(fish,{})
            new = batch['landings'].get(site,{}).get(fish,{})
            rows = {}
            for d,kg in {**source,**new}.items():
                if not day-28*DAY<=date.fromisoformat(d)<day:
                    continue
                if kg is not None and (type(kg) not in (float,int) or not isfinite(kg) or not 0<=kg<=1e10):
                    raise ValueError('출조 위판 수치 오류')
                rows[d] = kg
            carry[site][fish] = rows
            amounts[fish] = paired(rows,day)
        sites[site] = dict(sst=sst,flow=flow,catch=amounts,marine=marine,
                           marineDay=marine_day if marine else None)
    trip = dict(version=1, day=str(day), issuedAt=cutoff.isoformat(), sites=sites, errors=batch['errors'])
    return trip,carry
