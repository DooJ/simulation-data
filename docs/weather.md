# 한일 날씨 자료

매일 한국·일본 시각 오전 10시에 18개 도시와 동아시아 기상장을 갱신한다. 클라이언트는 [latest.json](../public/weather/latest.json) 한 건을 읽는다. 수집과 화면 열기는 독립적이다.

## 실행

저장소 루트에서 Python 3.12와 curl을 사용한다. 온라인 수집 시 ecCodes와 NumPy가 필요하다.

```sh
python3 -m pip install --only-binary=:all: -r collectors/weather/requirements.txt
python3 -m unittest discover -s tests -p 'weather*.py'
python3 collectors/weather/collect.py --check
python3 collectors/weather/collect.py
```

저장소에 포함된 직전 정상본과 월별 이력이 증분 수집의 출발점이다. `--check`는 네트워크와 파일 쓰기를 사용하지 않는다. 수집이 이미 끝난 날짜에 다시 실행해도 해당 날짜의 예보를 변경하지 않는다. 필수 자료가 비었거나 기존 회차보다 오래된 자료라면 수집을 중단한다. 월별 예보 이력과 최신본은 검사를 통과한 경우에만 같은 커밋으로 공개한다.

## 자료와 가공 방식

- [Open-Meteo](https://open-meteo.com/)의 [ERA5](https://open-meteo.com/en/docs/historical-weather-api) 일자료와 [일예보](https://open-meteo.com/en/docs)는 각 도시의 현지 날짜로 맞춘다. 기상청 관측과 구분하며, 밤 최저는 현지 19시부터 이튿날 09시까지 15개 정시 기온이 모두 있을 때만 계산한다.
- [ECMWF IFS 단일 회차](https://open-meteo.com/en/docs/single-runs-api)는 발행 전날 00 UTC에 시작한 회차의 14일 기온이다. [ECMWF SEAS5](https://open-meteo.com/en/docs/seasonal-forecast-api)는 UTC 달력 기준 앙상블 월평균 기온 및 월강수량이다. Open-Meteo의 [무료 API 약관](https://open-meteo.com/en/terms)은 비상업적 이용에 적용된다. 제공 데이터를 위와 같이 변환했으며 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)에 따라 출처를 표시한다.
- [NOAA GFS](https://registry.opendata.aws/noaa-gfs-bdp-pds/)는 동경 100~170°, 북위 60~10° 구간의 2.5° 간격 609개 지점이다. 기압과 10m 바람은 현지 오전 9시가 기준이다. 지난 날짜는 00 UTC 분석장으로 갱신하고 발행일부터 14일은 사용 가능한 가장 최근의 동일 예보 회차로 처리한다.
- [한국 기상청](https://www.weather.go.kr/w/weather/land/past-obs/obs-by-day.do)과 [일본 기상청](https://www.data.jma.go.jp/stats/etrn/)이 발표한 일별 지상 관측 중 전날까지의 값만 읽는다. 관측이 없는 날은 비워 둔다. 관측소 코드는 [observations.py](../collectors/weather/observations.py)의 STATION에 있다.
- [일본 기상청의 태풍 최적경로](https://www.jma.go.jp/jma/jma-eng/jma-center/rsmc-hp-pub-eg/besttrack.html)와 [NOAA CPC의 RONI](https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/enso/roni/)는 2026년부터의 발표분이다. 보조 출처의 발표가 늦어지면 기존 수록 범위와 마지막 수집일을 유지한다. 태풍 실시간 경보에 쓸 수 없다.

## JSON 구조

`schema`는 1이다. 날짜와 도시 식별자 목록은 각각 `YYYY-MM-DD`와 [cities.json](../collectors/weather/cities.json)을 따른다. `start`는 2026-12-01이고 `asOf`는 발행일이다. 일별 배열은 시작일부터 발행 13일 뒤까지 빠짐없이 이어진다. 이전 기간은 앱의 장기 자료에 보존한다.

| 필드 | 내용 |
| --- | --- |
| cities | 도시별 ERA5 마지막 날짜 until과 일자료 rows. 순서대로 최저·최고·평균 기온(°C), 강수·강우(mm), 강설(cm), 최대풍속(m/s), 주풍향(°), 해면기압(hPa), 밤 최저(°C). 최근 모델에는 최대 강수확률(%)과 WMO 날씨 코드가 추가된다. |
| grid | days는 해면기압, 동서·남북 바람 순이다. 각 묶음은 북서쪽에서 행 우선으로 저장한다. 0.1 hPa, 0.1 m/s 단위 정수의 little-endian int16을 Base64로 인코딩한다. firstLeadHours는 발행일 00 UTC와 모델 시작 시각의 차이다. |
| ifs, seasonal | 발행일별 고정 IFS 기온과 최신 최저·최고 범위, SEAS5 월전망 |
| tracks | 최적경로와 월별 RONI, 마지막 보조 자료 수집일 |
| stations | 도시와 관측일별 최저·최고·평균 기온(°C), 일강수량(mm). null은 결측이다. |
| forecasts | 날짜별 공개 일예보 13일의 기온·강수, 다음 달 공개 전망, 당시 재분석 경계일 |

월별 `public/weather/history/YYYY-MM.json`에는 수집 시점에 발표된 예보 원값 중 일자료 14일, 월전망, IFS 기온을 고정해 둔다. 수집하지 못한 날의 예보는 사후에 만들어 넣지 않는다. 저장소에는 가공한 기상 자료만 저장하며 원문 HTML, 원시 GRIB 파일, 자체 전망 알고리즘은 포함하지 않는다.
