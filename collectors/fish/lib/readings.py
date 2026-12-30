from datetime import date, datetime, timedelta, timezone
from math import isfinite

DAY = timedelta(days=1)
LOCAL = timezone(timedelta(hours=9))
FIELDS = ('sst','flow','food')
LABELS = ('kr-west','kr-east','kr-south','kr-jeju','miyagi','fukui')


def local(stamp):
    value = datetime.fromisoformat(stamp)
    if value.tzinfo is None:
        raise ValueError('시각대 누락')
    return value.astimezone(LOCAL)


def empty_window():
    return {key:{site:{} for site in LABELS} for key in (*FIELDS,'foodTimes')}


def valid_number(x,low,high):
    return type(x) in (float,int) and isfinite(x) and low<=x<=high


def valid_row(kind,site,r):
    if kind=='food':
        return len(r)==3 and all(x is None or valid_number(x,0,1e10) for x in r)
    if kind=='flow':
        return all(valid_number(r[k],-10,10) for k in ('u','v'))
    n = 1 if site=='fukui' else 3
    return (len(r['temps'])==len(r['fronts'])==n
            and all(x is None or valid_number(x,-4,40) for x in r['temps'])
            and all(x is None or valid_number(x,0,150) for x in r['fronts']))


def merge_window(previous, batch, cutoff):
    """Keep only completed local dates available at run time. Never backdate a correction."""
    result = empty_window()
    first = cutoff.date()-40*DAY
    for src in (previous,batch):
        for kind in FIELDS:
            for site,rows in src.get(kind,{}).items():
                if site not in LABELS:
                    raise ValueError('알 수 없는 해역')
                for d,row in rows.items():
                    day = date.fromisoformat(d)
                    if not first<=day<cutoff.date() or str(day)!=d:
                        continue
                    if kind=='food':
                        received = src['foodTimes'][site][d]
                        stamp = local(received)
                    else:
                        received = row['captured']
                        stamp = local(row['updated'])
                    captured = local(received)
                    if stamp.date()<day or stamp>captured or captured>cutoff:
                        continue
                    if not valid_row(kind,site,row):
                        raise ValueError(f'{site} {d} {kind} 범위 오류')
                    old = result[kind][site].get(d)
                    if old is not None:
                        if kind=='food':
                            if local(result['foodTimes'][site][d])>=captured:
                                continue
                        elif local(old['updated'])>stamp or local(old['captured'])>=captured:
                            continue
                    result[kind][site][d] = row
                    if kind=='food':
                        result['foodTimes'][site][d] = received
    return result
