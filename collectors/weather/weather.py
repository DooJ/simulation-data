"""Open-Meteo 도시별 일예보와 ERA5 재분석 자료."""
import datetime as dt
import math
from urllib.parse import urlencode

DAY=dt.timedelta(days=1)
VARS=['temperature_2m_min','temperature_2m_max','temperature_2m_mean','precipitation_sum',
      'rain_sum','snowfall_sum','wind_speed_10m_max','wind_direction_10m_dominant','pressure_msl_mean']
FORECAST=['precipitation_probability_max','weather_code']
UNITS=['°C','°C','°C','mm','mm','cm','m/s','°','hPa']

def dates(a,b):
    return [(a+DAY*i).isoformat() for i in range((b-a).days+1)]

def url_for(cities,a,b,forecast=False):
    fields=VARS+(FORECAST if forecast else [])
    url='https://api.open-meteo.com/v1/forecast' if forecast else 'https://archive-api.open-meteo.com/v1/archive'
    params={'latitude':','.join(str(c['lat']) for c in cities),'longitude':','.join(str(c['lon']) for c in cities),
            'daily':','.join(fields),'hourly':'temperature_2m','wind_speed_unit':'ms','timezone':'Asia/Seoul',
            'start_date':a.isoformat(),'end_date':b.isoformat()}
    if not forecast: params['models']='era5'
    return url+'?'+urlencode(params)

def validate(cities,a,b,blocks,forecast=False):
    fields=VARS+(FORECAST if forecast else [])
    if isinstance(blocks,dict):
        if blocks.get('error'): raise ValueError(blocks.get('reason'))
        blocks=[blocks]
    if len(blocks)!=len(cities):
        raise ValueError('도시 수 불일치')
    days=dates(a,b)
    hours=[f'{day}T{h:02}:00' for day in days for h in range(24)]
    for i,(city,d) in enumerate(zip(cities,blocks,strict=True)):
        if (d.get('location_id',0)!=i or d['utc_offset_seconds']!=32400
            or abs(city['lat']-d['latitude'])>=.4 or abs(city['lon']-d['longitude'])>=.4
            or d['daily']['time']!=days or [d['daily_units'][k] for k in VARS]!=UNITS
            or (forecast and [d['daily_units'][k] for k in FORECAST]!=['%', 'wmo code'])
            or not all(len(d['daily'][k])==len(days) for k in fields)
            or d['hourly_units']['temperature_2m']!='°C'
            or len(d['hourly']['temperature_2m'])!=len(hours) or d['hourly']['time']!=hours):
            raise ValueError(f"{city['id']} 기상 자료 좌표·시각·단위 불일치")
    return blocks

def rows(block,forecast=False):
    daily=block['daily']
    hourly=block['hourly']['temperature_2m']
    for i,ds in enumerate(daily['time']):
        vector=[daily[x][i] for x in VARS]
        # 저녁 19시부터 다음 날 09시까지 정시 기온. 누락된 밤은 판단하지 않는다.
        night=hourly[24*i+19:24*i+34]
        vector.append(min(night) if len(night)==15 and None not in night else None)
        if forecast:vector.extend(daily[x][i] for x in FORECAST)
        if not all(v is None or math.isfinite(v) for v in vector):
            raise ValueError(f'{ds} 잘못된 기상 수치')
        yield ds,vector
