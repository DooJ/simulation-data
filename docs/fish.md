# 한일 해상 관측과 조행 집계

한국 시각 매일 17시에 수집한다. 수온과 해류는 결측·공표 지연이 있고 위판량은 조업량과 영업일에 따라 달라진다. 표본 수는 어군의 크기나 낚시 성공률로 해석할 수 없다.

## 파일 구조

`public/fish/latest.json`에 한 회차를 담는다. 최초 기준은 2026년 12월 30일이며 매일 같은 파일을 교체한다. 이전 회차는 Git 이력에서 찾을 수 있다.

- `schema`는 1, `day`는 한국 날짜, `issuedAt`은 발행 시각이다. `status.incomplete`와 `trip.errors`로 부분 실패를 표시한다.
- `observations.window`에 최장 40일간의 표층 수온(°C), 수온 전선(°C/100km), 동·북향 유속(m/s), 고등어류·전갱이류·멸치류의 순서로 집계한 위판량(kg)과 수신 시각을 둔다. 마감 전 날짜와 마감 뒤 수정본은 제외한다.
- `observations.landings`는 최근 28일의 방어·감성돔 시장 집계다. `observations.actual`은 월별 방어 실적과 공표 상태(연보·잠정·부분)다. 미공표는 0과 구별한다.
- `trip.sites`는 한국 서해·동해·남해·제주와 일본 미야기·후쿠이·오사카의 7일간 시간별 수온·해수면 높이·유속·유향·유의파고와 시장별 동요일 대비 증감이다. 해상 예보의 기준 날짜는 `marineDay`다. 대체 자료는 최대 이틀까지만 허용한다.
- `trip.sites[해역].marine[현지 날짜].wave`는 Open-Meteo Marine의 `wave_height` 예보를 미터 단위로 담는다. 한국·일본 현지 시각 00시부터 다음 날 00시까지 한 시간 간격으로 25개이며 마지막 값은 다음 날 0시와 겹친다. 하루 집계에는 앞 24개만 쓴다. 순간 유의파고를 해수면 높이(`level`)나 하루 최대 개별 파도 높이로 해석하지 않는다.
- 기존 회차에는 `wave`가 없을 수 있다. 새 회차에서는 단위나 배열 길이가 잘못된 지점과 0~40 m 범위 밖의 개별 표본을 `null`로 처리하고 `trip.errors`에 `wave-partial`을 기록한다. 0 m는 유효한 예보다. 결측 파고를 0으로 채우거나 다른 시점의 파고로 대체하지 않는다. 제공자가 파고를 포함한 요청을 거부하면 기존 네 항목으로 다시 요청한다.
- `trip.logs`는 이번 수집에서 확인한 개인·선박·시설의 건수다. 대상 어종이 명시된 개인 기록의 성공·실패·불명 건수와 출조 시간·수심 기재 여부만 집계한다. 선박은 별도로 분리한다. 같은 게시물이 다른 회차에 다시 잡힐 수 있으므로 날짜별 합산은 금한다. 원문, 작성자, 게시물 주소, 식별자, 개인별 날짜·시각·장소·수심은 내보내지 않는다. 누적 개인 기록과 보정값은 포함하지 않는다.

## 출처

- [NOAA CoralTemp](https://coralreefwatch.noaa.gov/product/5km/)와 [HYCOM](https://www.hycom.org/)의 대표 격자 자료를 선별·환산했다.
- [Open-Meteo Marine](https://open-meteo.com/en/docs/marine-weather-api) 제공 자료를 한일 현지 시각과 해역별로 재구성했다. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)과 [무료 API의 비상업적 사용 조건](https://open-meteo.com/en/terms)을 따른다.
- [수산정보포털](https://ext.fips.go.kr/), [KOSIS](https://kosis.kr/), [みやぎ水産NAVI](https://suisan-navi.pref.miyagi.jp/mizuage_top), [후쿠이 수산시험장](https://www.fklab.fukui.fukui.jp/ss/joho/gyokaikyou/)의 수치를 kg으로 환산한다. 혼합 돔류를 감성돔으로 간주하지 않는다.
- 조행 표본은 디낚, Fishing Seasons 등 한국 공개 조황과 TSURINEWS, 일본 낚시 시설 공개 집계에서 얻는다. 수집 가능한 도메인과 요청량은 `lib/log_sources.py`에서 제한하고 robots.txt를 확인한다.

## 검증

```sh
python -m pip install -r collectors/fish/requirements.txt
python -m unittest discover -s tests -p 'fish*.py'
python collectors/fish/collect.py --check
python collectors/fish/collect.py
```

원자료를 임시 디렉터리에서 처리하며 회차의 수치 범위·시각·공개 필드를 검사한다. 신규 입력이 전부 누락되면 게시하지 않는다. 17시 이후 발행한 자료는 같은 날 다시 실행해도 바뀌지 않는다.

17시 전 수동 수집은 당일 해양 예보가 있고 모든 해역·날짜에 파고 필드 자체가 없는 구형 회차만 한 번 갱신한다. 기존 해역·날짜의 0~23시 파고가 모두 확보돼야 이 회차를 교체한다. 이미 파고 필드가 있으면 결측이어도 이 예외를 적용하지 않는다. 기존 17시 정기 수집은 유지한다.

미야기와 디낚 사이트가 HTTPS 연결에 필요한 중간 인증서를 누락하는 경우가 있다. Linux 수집기는 [Sectigo의 공식 인증서 목록](https://www.sectigo.com/faqs/detail/sectigo-new-rsa-and-ecc-root-intermediate-certificates-2025) 중 OV R36과 GoGetSSL RSA DV SSL CA 2의 지문을 확인하고 기존 루트까지 검증한다. 임시 인증서 묶음은 해당 도메인의 요청에만 적용하며 호스트명과 인증서 검사를 유지한다. 시스템 신뢰 설정은 변경하지 않는다.

후쿠이 월보는 매일 갱신한다. 전년도 연보의 12개월분이 모두 검증된 후에는 매월 1일에 연보를 다시 내려받아 정정을 반영한다. 누락된 달이 있으면 매일 재시도한다. 월보와 연보의 발표 상태를 구분한다.
