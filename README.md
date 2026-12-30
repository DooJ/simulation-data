# simulation-data

한국과 일본의 날씨·어류·지진 시뮬레이션에서 함께 읽는 공개 자료다. 수집과 집계만 실행한다. 각 서비스의 예측 모델과 개인 단위 기록은 이 저장소에 포함하지 않는다.

| 자료 | 예약 시각 (한국) | 최신 JSON | 수집과 해석 |
|---|---|---|---|
| 날씨 | 매일 10시 | [weather/latest.json](https://raw.githubusercontent.com/DooJ/simulation-data/main/public/weather/latest.json) | [출처·기준일](docs/weather.md) |
| 어류 | 매일 17시 | [fish/latest.json](https://raw.githubusercontent.com/DooJ/simulation-data/main/public/fish/latest.json) | [해황·위판·조행 집계](docs/fish.md) |
| 지진 | 월요일 10시 30분 | [earthquake/latest.json](https://raw.githubusercontent.com/DooJ/simulation-data/main/public/earthquake/latest.json) | [지진·GNSS](docs/earthquake.md) |

[최근 자료 목록](https://raw.githubusercontent.com/DooJ/simulation-data/main/public/index.json)에서 자료별 용량·기준일·관측 마감 또는 부분 수집 여부를 한 번에 확인할 수 있다.

## 실행과 점검

[Actions 실행 목록](https://github.com/DooJ/simulation-data/actions/workflows/collect.yml)에서 대상과 `check`, `probe` 또는 `collect`를 선택할 수 있다. `check`는 저장본 검사만 한다. `probe`는 당일 자료가 이미 있어도 실제 출처에 접속해 수집과 검사를 시험한다. 이때 결과를 게시하지 않는다. `collect`는 수집 후 검사를 통과하고 변경이 있는 JSON만 main에 커밋한다. 실패하면 이전 발행본이 유지된다. 실행 시각은 대기열과 출처별 공표 일정에 따라 늦어질 수 있다. 기준일과 출처별 마지막 관측일을 구별한다.

- [공개 저장소용 GitHub 표준 Linux 실행 환경](https://docs.github.com/en/billing/concepts/product-billing/github-actions)을 사용한다. 별도 인증키나 비공개 저장소 접근, 외부 스케줄러, Workers, Actions 아티팩트 저장이 필요 없다.
- [예약 실행](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)은 main에서만 동작한다. 저장소가 60일 동안 비활성 상태면 GitHub가 예약을 중단할 수 있다. 이 경우 Actions에서 활성화한 뒤 수동 실행한다.
- 웹 앱은 기본으로 위 JSON 주소를 읽는다. 정적 호스팅을 별도로 쓰려면 Cloudflare Pages에서 main의 `public` 폴더만 빌드 명령 없이 게시할 수 있다. 이 경우 앱을 읽기 전에 `window.SIMULATION_DATA_BASE`에 해당 HTTPS 루트 주소를 지정한다. 기본 주소로도 동작한다.
- 관측·공개 예보의 출처와 이용 조건은 개별 문서를 따른다. Open-Meteo 무료 API는 [비상업적 사용 조건](https://open-meteo.com/en/terms)이 적용된다.

## 로컬 검사

Python 3.12와 curl이 필요하다. 새 가상환경에서 아래를 실행한다. 수집을 실행하려면 원하는 항목의 `--check`를 뺀다.

```sh
python -m pip install -r collectors/weather/requirements.txt -r collectors/fish/requirements.txt
for source in weather fish earthquake; do
  python -m unittest discover -s tests -p "$source*.py"
  python "collectors/$source/collect.py" --check
done
```

[공개 범위와 운영 기준](docs/contract.md)
