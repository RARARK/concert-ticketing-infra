# 3단계 앱 MVP 결과 요약 (공개용)

> 원본은 `docs/private/stage3-result.md`(비공개)에 있다. 이 문서는 그 요약본이다.
> 실제 실행한 결과만 적는다. 확인하지 않은 항목은 "미확인"으로 둔다.
> 3단계 측정은 모두 **로컬 PC(Docker Compose)**에서 했다. VM 위 성능·장애 측정은 4단계 이후에 한다.

## 목적

콘서트 티켓팅 서비스의 핵심 흐름(공연 → 좌석 → 선점 → 결제 → 확정 → 내역)을 동작하는 앱으로 만들고, 개선 기능을 환경변수로 켜고 끌 수 있게 해 같은 코드로 개선 전후를 측정할 준비를 한다.

| 환경변수 | 끔 (개선 전) | 켬 (개선 후) |
|---|---|---|
| `LOCK_MODE` | `none`: 좌석 키를 GET으로 확인한 뒤 SET (원자적이지 않음) | `redis`: `SET NX EX` 한 번으로 선점 (원자적) |
| `CACHE_ENABLED` | 좌석 상태를 요청마다 DB + Redis로 계산 | Redis 스냅샷(1초) + worker 안 동시 계산 1번 |
| `QUEUE_ENABLED` | (대기열은 다음 단계) | – |

- 확정 예매의 정확성은 모드와 관계없이 **PostgreSQL `UNIQUE (concert_id, seat_id)`**가 지킨다
- 실행 중인 web의 플래그는 `/api/version`의 `flags`로 측정 전에 확인한다

## 구성

- 백엔드: Python 3.12, FastAPI 0.165.0, gunicorn 27.0.1 + uvicorn worker, SQLAlchemy 2.1(asyncpg), redis-py 8.2, prometheus_client
- 프론트: React 19 + TypeScript + Vite 8, TanStack Query(1.5초 폴링), nginx-unprivileged로 서빙
- 코드: [`app/`](../../app/), [`frontend/`](../../frontend/), 테스트·도구 [`tests/app/`](../../tests/app/), 로컬 실행 [`compose.dev.yaml`](../../compose.dev.yaml)

### 주요 설계

| 항목 | 내용 |
|---|---|
| 선점 | Redis 좌석 키 `hold:{공연}:{좌석}` = hold_id, TTL 300초. 선점 해제는 "값이 내 hold_id일 때만 삭제"(Lua) |
| 결제 | 모의 결제(지연·실패율 설정 가능). **응답 기한 2.5초**(HAProxy `timeout server` 3초보다 짧게), 넘으면 503 |
| 결제 재시도 | `bookings.hold_id UNIQUE` → 같은 hold_id로 다시 보내면 기존 예매를 200으로 돌려줌 (응답을 못 받은 사용자가 다시 눌러도 이중 결제 없음) |
| 좌석 상태 | 1,000석을 글자 1,000개(A 빈 좌석 / H 선점 / S 예매 완료) 문자열로. ETag = 문자열 해시, 바뀌지 않았으면 **304** |
| 장애 시 | Redis·DB 연결·명령 1초 제한, 실패하면 503. `/healthz`는 Redis·DB와 무관하게 200 |
| 클라이언트 IP | `X-Forwarded-For`를 오른쪽부터 읽고, 신뢰하는 프록시(HAProxy·가상 라우터) 주소일 때만 다음 값을 믿음 |
| 컨테이너 | 앱 UID 10001(8000), 프론트 UID 101(8081), 모두 `--read-only --tmpfs /tmp`로 실행 확인 |

## 결과

| 항목 | 결과 |
|---|---|
| 단위 테스트 | **76 passed** (CI `app-ci`에서도 통과) |
| 통합 테스트 | 기본 설정 9 passed (캐시 켬·끔 각각), 선점 TTL 5초·결제 실패율 1·결제 지연 3초 각각 통과 |
| 동시 경합 (같은 좌석에 200명) | `redis`: **25회 모두 선점 성공 1명**. `none`: 26회 중 2명 성공 1회, 3명 성공 1회. 두 모드 모두 **좌석당 확정 예매 최대 1건** |
| 좌석 상태 응답 크기 | 1단계 45,978 bytes → **1,056 bytes (약 2.3%)**, 변경 없으면 304(본문 0) |
| 상태 반영 시간 | 선점·확정·취소 4~6ms. 선점 TTL 만료는 캐시 켬 약 0.83초, 끔 약 0.04초 (모두 폴링 1.5초 안) |
| 좌석 폴링 (참고값) | 캐시 끔 448 RPS → 켬 **919 RPS**, 스냅샷 적중률 약 99% |
| 장애 | Redis 중지: `/seats` 503(1.0초), `/healthz` 200. DB 중지: 503(0.02초). 복구 3~6초 뒤 정상 |
| 브라우저 흐름 | 메인 → 좌석 → 선점 → 결제 → 확정 → 내역 통과, 콘솔 오류 0 |
| 화면 갱신 | 상태가 그대로면 폴링 응답 304, 좌석 DOM 변경 0. 좌석 1개가 바뀌면 그 버튼만 갱신 |
| 이미지 | GHCR push, Trivy **CRITICAL 0** (앱·프론트) |

### 동시 경합 (선점 잠금 끔 vs 켬)

`tests/app/contention.py`: 같은 좌석에 200명이 동시에 선점 → 선점에 성공한 사람 전원이 동시에 결제 → 확정 예매 수를 다시 셈.

| LOCK_MODE | 횟수 | 선점 성공 수 | 결제 결과 | 좌석당 확정 예매 |
|---|---|---|---|---|
| `redis` | 25 | 25회 모두 **1** | 201 × 25 | 1 |
| `none` | 26 | 1 × 24회, **2 × 1회, 3 × 1회** | 201 × 25, **409 × 1** | 1 |

- `none`에서 2명이 선점한 회차: 둘 다 결제 → 1명 확정, 1명은 DB 유니크 제약으로 **409(다른 사람이 먼저 결제)**. 지표 `ticketing_booking_unique_violations_total{lock_mode="none"}` = 1
- 즉 잠금이 없을 때의 피해는 **중복 예매가 아니라 "선점했는데 결제 단계에서 실패하는 사용자"**다. 동시성이 높을수록 늘어나는 확률적 현상이라 횟수·분포로 기록한다
- 중복 선점이 드물었던 이유(Redis `MONITOR`로 확인): 200개 요청이 약 375ms에 걸쳐 나눠 도착했고, 한 요청의 GET→SET 틈은 약 8ms였다. 그 틈에 겹친 요청만 함께 성공한다. 인위적인 지연은 넣지 않았다
- VM에서는 web↔Redis 왕복과 web 2대 동시 처리로 더 자주 겹칠 것으로 **추정** → 4단계에서 실측

### 화면

| 메인 | 좌석 배치도 | 결제 |
|---|---|---|
| ![메인](01-main.png) | ![좌석](02-seatmap.png) | ![결제](03-checkout.png) |

| 확정 | 예매 내역 |
|---|---|
| ![확정](04-confirmed.png) | ![내역](05-bookings.png) |

- 좌석 색: 흰색 빈 좌석, 노랑 선점, 회색 예매 완료, 파랑 내 선점. 하단에 front·app 버전, 응답한 node, 실험 플래그 표시

### 이미지와 CI

| 이미지 | 태그 | digest |
|---|---|---|
| 앱 | `ghcr.io/rarark/concert-ticketing-app:0.1.0-c5dc286` | `sha256:f67c8fef116443d306addf7725fc84638073ee49dbe3413c782ac7c74c30bb6b` |
| 프론트 | `ghcr.io/rarark/concert-ticketing-frontend:0.1.0-c5dc286` | `sha256:22284962dc4e547cdf7f993c9a4dcbb14f45952628e883cb7192f7cbd88891b2` |

- 워크플로: 앱 이미지 `image.yml`, 프론트 이미지 [`frontend-image.yml`](../../.github/workflows/frontend-image.yml)(빌드 → Trivy CRITICAL 시 실패 → read-only 실행 확인 → push), 테스트 [`app-ci.yml`](../../.github/workflows/app-ci.yml). 커밋 `c5dc286`에서 4개 모두 성공
- 두 패키지 모두 public, 로그인 없이 매니페스트 조회 가능 확인
- push 전 gitleaks: 누출 0건

#### Trivy (aquasec/trivy 0.76.1)

| 이미지 | CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| 앱 (`python:3.12.16-slim-trixie` 기반) | **0** | 54 | 88 | 87 |
| 프론트 (처음, `nginx-unprivileged:1.30.6-alpine3.24`) | 5 | 28 | 26 | 55 |
| 프론트 (최종, `1.31.7-alpine3.24` + `brotli-libs=1.2.1-r0`) | **0** | 26 | 22 | 55 |

- 처음 CRITICAL 5건은 nginx 1.30.6 4건, brotli-libs 1.2.0 1건. 수정된 stable 태그(1.30.7)가 아직 없어 mainline 1.31.7로 바꾸고 brotli-libs를 정확한 버전으로 고정 설치했다. 대가: stable 대신 mainline, Alpine 저장소에서 해당 리비전이 빠지면 빌드가 실패해 버전을 다시 정해야 한다

#### Dockerfile 점검 (10주차 AI 검증 6항목)

| 항목 | 앱 | 프론트 |
|---|---|---|
| 포트 | 8000 | 8081 (베이스 이미지의 `EXPOSE 8080`이 상속되어 남지만 실제로는 8081만 들음) |
| 헬스체크 | `/healthz` (Redis·DB 무관), read-only 실행에서 healthy | `GET /`, read-only 실행에서 healthy |
| 시크릿 | 이미지에 없음. DB·Redis 주소는 실행 시 env 파일로만 | 없음. 빌드 인자는 버전만 |
| 태그 | 베이스·결과 모두 고정, `latest` 없음 | 빌드(node 26.14.0)·실행(nginx 1.31.7) 고정 |
| 크기 | 275 MB | 99.3 MB (멀티스테이지) |
| 실행 사용자 | UID 10001 | UID 101 |

## 발견한 문제와 조치

| 문제 | 원인 | 조치 |
|---|---|---|
| read-only로 실행하면 gunicorn 시작 오류 | gunicorn 27의 제어 소켓이 루트 경로에 파일을 만들려 함 | `control_socket_disable = True`. **운영과 같은 read-only 조건으로 실행해 봐야 드러난 문제** |
| Redis 장애 시 응답이 5초 이상 걸릴 수 있음 | redis-py 8.2 기본값(소켓 타임아웃 5초 + 자동 재시도) | 연결·명령 1초, 재시도 0으로 직접 지정 → Redis 중지 시 1.0초에 503 |
| 비동기 DB 연결 실패 | SQLAlchemy 2.1이 `greenlet`을 자동 설치하지 않음 | `greenlet` 버전 고정 추가 |
| 화면의 공연 시각이 새벽 4시로 표시 (AI 오류) | 시드 데이터에 19:00을 UTC로 넣음 | KST로 수정, 다시 시드 후 재캡처. **캡처를 사람이 직접 보고 발견** |
| 프론트 이미지 Trivy CRITICAL 5건 | nginx 1.30.6·brotli-libs 1.2.0 취약점 | 위 Trivy 절 |
| 워크플로 문법 지적 2건 | 단계 이름의 `: `가 YAML로 해석됨, 쓰지 않는 반복 변수 | actionlint로 찾아 수정 |

## 미확인 (다음 단계에서 확인)

| 항목 | 확인할 때 |
|---|---|
| 브라우저의 결제 실패(402)·선점 만료 화면 — **미확인** (API 동작은 통합 테스트로 확인) | VM 배포 후 시연 캡처 |
| 브라우저의 "다른 사람이 먼저 결제" 화면(409) | 시연 (경합에서만 나와 재현이 어려움) |
| 운영 이미지 + HAProxy 경로 분리(`/api`→앱, 나머지→프론트), 실제 `X-Forwarded-For` 형태 | 인프라 배포 후 |
| VM에서 `none` 중복 선점 빈도, 캐시 켬·끔 처리량 | 4단계 k6 측정 |
| 휴대폰 크기 화면 | 시연 준비 |

## 한계

- 모든 수치는 **로컬 PC 1대**(클라이언트와 앱이 CPU를 나눠 씀)에서 측정했다. 처리량·지연의 절대값은 VM 환경으로 옮기지 않고, "캐시를 켜면 처리량이 약 2배" 같은 방향만 본다
- 반영 시간은 1회 측정값이다
- 경합 결과는 같은 PC 안에서 측정해 네트워크 왕복이 거의 없다. 중복 선점 빈도는 VM에서 달라질 수 있다
