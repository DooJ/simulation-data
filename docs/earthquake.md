# 한반도와 일본의 지진·지표 이동 자료

매주 월요일 한국 시각 오전 10시 30분에 실행한다. 공개 자료는 연구와 탐색용으로 가공한 관측값이다. 지진 경보나 공식 전망에 사용할 수 없다.

## 실행과 복구

저장소 루트에서 Python 3.10 이상과 curl을 사용한다. 키나 별도의 Python 패키지는 필요하지 않다.

```sh
python3 -B collectors/earthquake/collect.py --check
python3 -B -m unittest discover -s tests -p 'earthquake*.py'
python3 -B collectors/earthquake/collect.py
```

첫 두 명령은 네트워크에 접속하지 않는다. 마지막 명령은 저장된 회차와 기준 자료의 무결성을 먼저 확인한다. 새 회차에서 한국은 전날까지, 일본은 이틀 전까지 공개된 자료를 반영한다. 기준일과 마감일은 한국·일본 현지 날짜다.

- 기상청의 현재 연도 목록을 다시 조회해 정정분을 반영한다. 연도가 바뀌면 전년의 남은 구간도 확인한다. 1월에는 전년 12월 자료도 요청해 새해에 지진이 없을 때 응답 오류와 구분한다.
- 일본 기상청은 마지막 성공일 다음 날부터 하루씩 받아서 이어 붙인다. 발표가 늦거나 날짜가 다른 경우, 목록이 비거나 잘렸을 경우, 필드 검사에 실패한 경우에는 새 지진 자료 전체를 발행하지 않는다. 다시 실행하면 마지막 성공 회차부터 재개한다.
- GNSS는 지진 목록과 발표 시점이 다르다. 관측소별 마지막 변위 이후에 새로 계산할 수 있는 날짜만 추가한다. 이전에 기록한 변위는 유지한다. 한 관측소가 응답하지 않으면 경고를 출력하고 해당 관측소의 직전 값을 유지한다. 연속 오류가 3회 나면 남은 관측소도 이전 값을 유지한다. 나라별 최신 관측일과 각 관측소의 실제 날짜를 따로 확인한다.
- 검사를 통과한 결과만 임시 파일에서 [latest.json](../public/earthquake/latest.json)으로 교체한다. 같은 날짜에 다시 실행해도 지진을 중복 추가하지 않는다. 외부 기관 원문, 관측소 원시 파일, 예측 모형과 전망 기록은 게시하지 않는다.

## 자료 구조

2025년까지의 자료는 [public/earthquake](../public/earthquake/)의 `history-kr.json`, `history-jp.json`, `history-near.json`, `history-gnss.json`에 나뉘어 있다. `latest.json`에는 2026년 1월 1일부터의 누적 자료가 들어간다. 웹에서 기준 자료가 이미 있으면 이 파일만 요청하고 같은 기간의 자료를 교체한다.

| 항목 | 내용 |
|---|---|
| `schema`, `start`, `asOf` | 형식 버전 1, 자료 시작일, 수집 기준일 |
| `krThrough`, `jpThrough`, `gnssByCountry` | 국가별 지진 자료 마감일과 국가별 GNSS 최근 관측일 |
| `counts`, `missingCoordinates` | 항목별 행 수와 과거 한국 지진 중 좌표가 없어서 제외한 건수 |
| `kr` | 한국 기상청 계기 관측. 1978년부터 미소 지진 포함 |
| `jp` | 일본 기상청 1919년부터 규모 3 이상. 북위 22~49도, 동경 122~153도 이내 |
| `near` | 일본 기상청 1998년부터 규모 5 이상. 일본 육지 또는 다른 나라보다 일본에 더 가까운 250km 이내 해역 |
| `gnss` | 40개 관측소의 코드, 이름, 국가, 좌표와 실제로 관측한 날짜별 변위 |

지진 한 행은 발생 시각(Unix 초), 위도, 경도, 규모, 깊이(km) 순서이고 한국 자료에는 위치 설명이 추가된다. 깊이 결측은 `null`이다. 세 목록은 서로 중복될 수 있다. GNSS의 `rows`는 관측일의 UTC 자정(Unix 초), 7일 동·북 변위, 14일 동·북 변위, 30일 동·북 변위 순서다. 각 이동량은 mm 단위이며 계산할 수 없는 성분은 `null`이다.

## 출처와 처리 방법

- [한국 기상청 날씨누리 국내지진 조회](https://www.weather.go.kr/w/earthquake-volcano/search/korea.do)에서 지진 목록을 받아 시각과 수치를 변환했다. [기상청 저작권 정책](https://www.weather.go.kr/kma/guide/copyright.jsp)을 참고한다.
- 일본 기상청의 [지진월보 진원 자료](https://www.data.jma.go.jp/eqev/data/bulletin/hypo.html)와 [일별 진원 목록](https://www.data.jma.go.jp/eqev/data/daily_map/)을 가공했다. 2025년 이후 수치는 잠정치다. [기상청 이용 조건](https://www.jma.go.jp/jma/kishou/info/coment.html)에 따라 출처를 밝히며, 해역 분류는 이 프로젝트의 계산 결과다.
- [Natural Earth 1:10m v5.1.2](https://github.com/nvkelso/natural-earth-vector/blob/v5.1.2/geojson/ne_10m_admin_0_countries.geojson)의 국가별 경계에서 판정에 필요한 선분만 추려 `coasts.json`을 만들었다. [이용 조건](https://www.naturalearthdata.com/about/terms-of-use/)과 [일본 국토지리원의 남단점 좌표](https://www.gsi.go.jp/KOKUJYOHO/center.htm?vm=r)를 참고했다.
- [Nevada Geodetic Laboratory](https://geodesy.unr.edu/PlugNPlayPortal.php)에서 처리한 IGS20 일별 좌표의 최종해와 신속해를 사용했다. 동·북 성분 표준오차가 각각 10mm 이하인 날 중 3일 연속 자료가 있는 구간의 중앙값 차이를 계산한다. [기여 표시](https://geodesy.unr.edu/Acknowledgements.php)와 Blewitt, Hammond & Kreemer (2018), [Harnessing the GPS data explosion for interdisciplinary science](https://doi.org/10.1029/2018EO104623), *Eos* 99를 참고한다.
