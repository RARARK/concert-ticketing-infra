# S2 k6 시나리오 (4단계 개선 전 측정)

4단계 지시서 5-1절 요구 사항대로 작성한 k6 시나리오다. 기획서 4절 부하 표(기준선·단계·스파이크)를 따른다.
같은 폴더의 `seats-step.js`·`run_d.sh`·`summarize_d.py`는 1단계 합성 부하용(인프라 세션)이고 이 파일들과 관계없다.

| 파일 | 테스트 | 기본 부하 |
|---|---|---|
| `s2-baseline.js` | L1 기준선 (L0 워밍업도 이 파일) | 50 → 100 VU, 단계마다 2분 |
| `s2-step.js` | L2 단계 부하 | 100 → 300 → 500 → 1,000 VU, 단계마다 2분 |
| `s2-spike.js` | L3 스파이크 | 0 → 1,000 VU(10초) → 3분 유지 → 0 |
| `lib/s2-flow.js` | 공통: 사용자 흐름, 지표, 요약 | |
| `s2_stages.py` | k6 원시 출력 → 단계별·API별·phase별 p50/p95/p99·요청 수·오류율 (Python 표준 라이브러리만) | |
| `s2_queue.py` | k6 로그의 `QREC` 줄 → 대기열 공정성 위반 쌍·대기 시간·매진 전후 (5단계, 표준 라이브러리만) | |

## 사용자 1명의 흐름

반복 1번 = 새 사용자 1명(새 UUID → `X-User-Id`). VU 수 = 동시에 사이트에 있는 사용자 수.

1. `GET /api/concerts` → `GET /api/concerts/1/layout`
2. `GET /api/concerts/1/seats`를 `POLL_MS`(1.5초)마다 `If-None-Match`와 함께 `PICK_POLLS`번(2번) 폴링 (프론트와 같음)
3. 빈 좌석 선택: `FRONT_RATIO`(70%) 확률로 앞 구역(A, 250석). 원하는 쪽이 다 찼으면 다른 쪽
4. `POST /api/holds` → 409면 좌석 상태를 다시 받고 다른 좌석 (`HOLD_RETRIES` 3번까지, 넘으면 포기)
5. `PAY_THINK_MS`(2초 ± 50%) 뒤 `POST /api/payments`. 응답을 못 받으면(5xx·타임아웃) 같은 hold_id로 2번 다시 보냄 (프론트·D12와 같음)
6. `GET /api/bookings` → 사용자 퇴장, 같은 VU가 다음 사용자가 됨
- 빈 좌석이 하나도 없으면(매진): `SOLDOUT_WAIT_S`(30초) 동안 폴링하며 풀리기를 기다리다 나감

### 대기열이 켜져 있으면 (5단계 지시서 6-2)

서버 `/api/version`의 `queue_enabled`가 true일 때만 1번 뒤에 붙는다. **꺼져 있으면 요청이 4단계(5cf1920)와 같다** (좌석 조회에 `X-User-Id`도 붙이지 않음).

1-1. `POST /api/queue/1/enter`(태그 `queue_enter`) → `poll_seconds`(5초)마다 `GET /api/queue/1/status`(태그 `queue_status`)
- `admitted` → 2번부터 그대로 (좌석 조회에 `X-User-Id`를 붙여 입장 확인을 받음)
- `soldout` → `SOLDOUT_WAIT_S` 동안 매진 화면에 머물다(요청 없음) 나감. 대기열 매진은 확정 기준이라 다시 풀리지 않음
- 상태 확인 503·응답 없음 → 같은 간격으로 다시 시도 (에러율에 포함, 지시서 4절 ①). 404 `not_in_queue` → 다시 줄 섬
- 좌석 조회·선점이 403 `not_admitted`(입장 세션 만료) → 업무 응답으로 세고 사용자 퇴장
- 사용자마다 `QREC` 줄 1개: `join_seq`, `admitted_at_ms`(서버 Redis 시각), `wait_ms`(사용자 측), `outcome`. 사용자 ID·응답 본문 없음

## 실행 (loadgen에서)

```bash
# 측정 전 플래그 확인: 다르면 setup에서 멈춘다 (EXPECT_*는 선택)
k6 run -e BASE_URL=http://<LB 주소> -e TEST_ID=L1 \
  -e EXPECT_LOCK_MODE=none -e EXPECT_CACHE_ENABLED=false \
  -e SUMMARY_OUT=results/L1.json s2-baseline.js | tee results/L1.log

k6 run -e BASE_URL=... -e TEST_ID=L0 -e STEPS=20 -e STEP_HOLD=1m s2-baseline.js   # L0 워밍업
k6 run -e BASE_URL=... -e TEST_ID=L2 -e SUMMARY_OUT=results/L2.json s2-step.js
k6 run -e BASE_URL=... -e TEST_ID=L3 -e SUMMARY_OUT=results/L3.json s2-spike.js
# (선택) L3-300·L3-500: 쓰기 경로 보완 (지시서 8절 결정 8). 코드 수정 없이 VU·유지 시간만
k6 run -e BASE_URL=... -e TEST_ID=L3-300 -e SPIKE_VUS=300 -e SPIKE_HOLD=1m -e SUMMARY_OUT=results/L3-300.json s2-spike.js
k6 run -e BASE_URL=... -e TEST_ID=L3-500 -e SPIKE_VUS=500 -e SPIKE_HOLD=1m -e SUMMARY_OUT=results/L3-500.json s2-spike.js
# 5단계 B2 이후 (대기열 켬): QUEUE=1이면 서버가 꺼져 있을 때 setup에서 멈추고, 대기 상태 확인 p95 threshold가 켜진다
k6 run -e BASE_URL=... -e TEST_ID=B2 -e QUEUE=1 -e SUMMARY_OUT=results/B2.json s2-spike.js 2>&1 | tee results/B2.log
python3 s2_queue.py results/B2.log --json results/B2.queue.json > results/B2.queue.md   # QREC 줄만 읽음
```

### 단계별 값 (k6 원시 출력 → `s2_stages.py`)

k6 요약은 실행 전체를 합친 값이다. 단계별·phase별 값은 원시 출력을 `STAGE` 경계 시각으로 잘라 계산한다.
사용자가 느끼는 시간(가상 라우터 LB 구간 포함)의 판정은 이 k6 값이 기준이다 (앱 지표는 앱 안 시간, 버킷도 거침).

```bash
# 1) 원시 출력을 함께 저장 (타임스탬프 ms 필수: 기본은 초 단위)
K6_CSV_TIME_FORMAT=unix_milli k6 run --out csv=results/L2.raw.csv.gz   -e BASE_URL=... -e TEST_ID=L2 -e SUMMARY_OUT=results/L2.json s2-step.js
# 2) loadgen에서 필요한 열만 남김 (ts_ms,name,phase,status,dur_ms) → 이 파일과 L2.json만 PC로 가져옴
python3 s2_stages.py slim results/L2.raw.csv.gz results/L2.slim.csv.gz
# 3) 단계별 표 (마크다운) + JSON
python3 s2_stages.py report results/L2.json results/L2.slim.csv.gz --json results/L2.stages.json > results/L2.stages.md
```

- 표: 단계(ramp·hold·tail) × API(ALL·6개) × phase(all, 매진이 섞인 단계는 open·soldout도) → 요청 수, RPS, p50/p95/p99/max, 5xx, 응답 없음, 오류율, SLO ✓/✗. 마지막에 "전체" 행(k6 요약과 대조용)
- 판정은 hold 단계 기준 (ramp는 VU가 변하는 중). ALL 행의 p95는 결제(모의 지연 300ms)가 섞여 SLO 대상이 아니고 오류율만 본다
- 백분위는 k6와 같은 선형 보간. 로컬 검증에서 "전체" 행이 k6 요약의 API별 count·p50·p95·p99·max와 같았다
- 크기(로컬 실측): 원시 860KB → slim 64KB (약 1/13). 원시에도 URL·사용자 ID·응답 본문은 없다(URL 열에 name 태그가 들어감)

- 출력: 시작할 때 `FLAGS node=... {lock_mode, cache_enabled, ...}`(LB를 8번 물어 web 2대 모두), `STAGE` 줄(단계별 시작·끝 시각, KST·UTC → Grafana 캡처 범위), 끝에 API별 p50·p95·p99·max, 에러율, 결과별 카운터, SLO 판정
- `SUMMARY_OUT`: k6 요약 전체 JSON(단계 시각 `setup_data.stages` 포함). `--summary-export <파일>`도 같이 쓸 수 있음
- SLO thresholds(좌석 조회 p95 < 300ms, 선점 p95 < 500ms·p99 < 1s, 에러율 < 0.1%)는 **판정만 하고 k6를 멈추지 않는다**. 미달이 있으면 k6 종료 코드가 99 → 실행 스크립트에서 실패로 처리하지 말 것
- 중단 기준(지시서 4절)은 사람이 Grafana로 보고 Ctrl+C. 요약은 그때까지의 값으로 남는다
- 결과 JSON의 `setup_data.cfg.baseUrl`에 LB 주소가 들어간다. `results/`는 gitignore, 공개 문서에 옮길 때 가린다
- 로그에 응답 본문·사용자 ID를 남기지 않는다

## 환경변수

| 이름 | 기본 | 뜻 |
|---|---|---|
| `BASE_URL` | (필수) | 예: `http://<LB 주소>` (경로 없이) |
| `TEST_ID` | `s2` | 출력·요약에 붙는 이름 (L0·L1·L2·L3) |
| `STEPS`, `RAMP`, `STEP_HOLD`, `RAMP_DOWN` | 파일별 | baseline·step: VU 단계(쉼표), 단계 사이 증가 시간, 유지 시간, 끝 감소 시간 |
| `SPIKE_VUS`, `SPIKE_RAMP`, `SPIKE_HOLD` | 1000, 10s, 3m | spike |
| `POLL_MS` | 1500 | 좌석 폴링 주기 (기획서 1~2초) |
| `FRONT_RATIO`, `FRONT_ZONE` | 0.7, A | 앞 구역을 고르는 비율, 앞 구역 이름 |
| `PICK_POLLS` | 2 | 좌석을 고르기 전 폴링 횟수 |
| `HOLD_RETRIES`, `REPICK_MS` | 3, 500 | 409 뒤 다른 좌석 재시도 횟수, 다시 고르기까지 대기 |
| `PAY_THINK_MS`, `THINK_JITTER` | 2000, 0.5 | 결제 버튼까지 대기, 사람 대기 시간의 ±비율 |
| `PAY_RETRIES`, `PAY_RETRY_MS` | 2, 500 | 결제 응답을 못 받았을 때 재시도 |
| `ABANDON_RATIO` | 0 | 선점 후 결제하지 않고 떠나는 비율 (좌석은 `HOLD_TTL_SECONDS` 뒤 풀림) |
| `SOLDOUT_WAIT_S` | 30 | 매진일 때 기다리는 시간 |
| `REQ_TIMEOUT` | 5s | 요청 제한 시간 (프론트와 같음). 넘으면 응답 없음 = 오류 |
| `EXPECT_LOCK_MODE`, `EXPECT_CACHE_ENABLED` | (없음) | 설정하면 `/api/version` 플래그가 다를 때 측정 전에 멈춤 |
| `SUMMARY_OUT` | (없음) | 요약 JSON 경로 |
| `QUEUE` | (없음) | `1` 대기열 켬 기대(서버가 끔이면 중단, `queue_status` threshold 켬), `0` 끔 기대, 비우면 서버 플래그를 따름 |
| `QUEUE_MAX_WAIT_S` | 900 | 이보다 오래 기다리면 포기 (`outcome=timeout`) |

## 지표

| 지표 | 뜻 |
|---|---|
| `s2_api_<concerts·layout·seats·holds·payments·bookings>` | API별 응답 시간 (요약에 API별 p95). 원시 요청에는 `name`·`phase` 태그 |
| `http_req_failed` | **5xx와 응답 없음(타임아웃·연결 오류)만** 실패. 304·402·404·409는 정상 업무 응답 |
| `s2_seats_200`·`_304`·`_error` | 폴링 응답 |
| `s2_hold_ok`·`_conflict_held`·`_conflict_sold`·`_not_found`·`_error` | 선점 결과 |
| `s2_pay_ok`(201)·`_idempotent`(200)·`_seat_taken`(409)·`_hold_expired`(409)·`_failed_402`·`_deadline_503`·`_error` | 결제 결과. `none` 모드의 중복 선점은 `pay_seat_taken`으로 드러남 |
| `s2_session_booked`·`_gave_up`·`_soldout`·`_abandoned`·`_error` | 사용자 1명의 결말 |
| `s2_soldout_seen_s` (min) | 매진(빈 좌석 0)이 처음 관찰된 시점, 시작 후 초 |
| `s2_api_queue_enter`·`s2_api_queue_status` | 대기열 API 응답 시간. SLO: 상태 확인 p95 < 300ms (좌석 조회와 따로, 5xx는 전체 에러율에 포함) |
| `s2_queue_admitted`·`_soldout`·`_timeout`·`_waiting_polls`·`_error`·`_not_in_queue` | 대기열 결과 (`_error` = 503·응답 없음 뒤 재시도) |
| `s2_seats_not_admitted`·`s2_hold_not_admitted`·`s2_session_not_admitted` | 403 `not_admitted` (업무 응답) |
| `s2_queue_wait_s` | 줄 서기 → 입장 (사용자 측, 상태 확인 간격만큼 거침). 서버 값은 `ticketing_queue_wait_seconds` |
| 태그 `phase` | 그 VU가 마지막으로 본 상태: `open`(빈 좌석 있음) / `soldout`. 매진 후 요청을 따로 볼 때 |
