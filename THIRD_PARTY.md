# 사용한 오픈소스와 라이선스

> 실제로 설치·사용한 버전을 기준으로 적는다. 버전은 설치 후 확인해서 갱신한다. (위반·미표기 시 5점 감점)

| 이름 | 버전 | 라이선스 | 출처 | 용도 |
|---|---|---|---|---|
| Terraform | 1.17.1 (WSL·CI 고정) | BUSL-1.1 | https://github.com/hashicorp/terraform | 인프라 코드 |
| terraform-provider-cloudstack | 0.5.x | Apache-2.0 | https://github.com/cloudstack/terraform-provider-cloudstack | CloudStack 자원 관리 |
| terraform-provider-random (hashicorp/random) | 3.9.1 (lock 고정) | MPL-2.0 | https://github.com/hashicorp/terraform-provider-random | Redis·PostgreSQL·Grafana 비밀번호 생성 |
| PostgreSQL | 16.x | PostgreSQL License | https://www.postgresql.org | 예매 데이터 저장 |
| Redis | 7.0.x | BSD-3-Clause (7.2 이하) | https://github.com/redis/redis | 대기열, 좌석 상태, 선점 |
| gitleaks | 8.24.3 | MIT | https://github.com/gitleaks/gitleaks | 시크릿 스캔 (CI) |
| Checkov | 3.4.14 (checkov-action v12 내장) | Apache-2.0 | https://github.com/bridgecrewio/checkov | Terraform 보안 점검 (CI) |

### 1단계 Spike (`terraform/spike/`)

| 이름 | 버전 | 라이선스 | 출처 | 용도 |
|---|---|---|---|---|
| Python (Docker 공식 이미지) | 3.12.16-slim-trixie (처음 bookworm, CRITICAL 때문에 교체) | PSF-2.0 (이미지 내 OS 패키지는 각자 라이선스) | https://hub.docker.com/_/python | Spike 앱 베이스 이미지 |
| FastAPI | 0.165.0 | MIT | https://github.com/fastapi/fastapi | Spike 앱 |
| Uvicorn | 0.55.0 | BSD-3-Clause | https://github.com/encode/uvicorn | ASGI 서버 |
| Gunicorn | 27.0.1 | MIT | https://github.com/benoitc/gunicorn | 프로세스 관리 |
| uvicorn-worker | 0.4.0 | BSD-3-Clause | https://github.com/Kludex/uvicorn-worker | Gunicorn용 Uvicorn worker |
| k6 | v2.4.0 | AGPL-3.0 | https://github.com/grafana/k6 | 부하 생성 (수정·배포 없이 도구로 실행만 함) |
| Docker Engine (Ubuntu `docker.io` 패키지) | 29.1.3-0ubuntu3~24.04.2 (2026-12-01 설치, Ubuntu 저장소 버전이라 재설치 시 바뀔 수 있음) | Apache-2.0 | https://packages.ubuntu.com/noble/docker.io | VM 컨테이너 런타임 |
| pytest | 9.2.0 | MIT | https://github.com/pytest-dev/pytest | Spike 앱 단위 테스트 |
| httpx2 | 2.17.0 | BSD-3-Clause | https://pypi.org/project/httpx2/ | FastAPI TestClient용 HTTP 클라이언트 |

FastAPI 의존성(Starlette, Pydantic 등)은 `terraform/spike/app/requirements.txt`에, 테스트 의존성은 `requirements-test.txt`에 버전을 고정했다.

### CI에서 사용하는 GitHub Actions

| 이름 | 버전 | 라이선스 | 출처 | 용도 |
|---|---|---|---|---|
| actions/checkout | v7 (node24) | MIT | https://github.com/actions/checkout | 저장소 체크아웃 |
| hashicorp/setup-terraform | v4 (node24) | MPL-2.0 | https://github.com/hashicorp/setup-terraform | Terraform 설치 |
| bridgecrewio/checkov-action | v12 | Apache-2.0 | https://github.com/bridgecrewio/checkov-action | Checkov 실행 |
| actions/setup-python | v7 | MIT | https://github.com/actions/setup-python | 앱 테스트·cloud-init 렌더링 검사용 Python 3.12 설치 |
| PyYAML | 6.0.2 | MIT | https://github.com/yaml/pyyaml | cloud-init 렌더링 검사 (`tests/cloudinit/check.py`) |
| Checkov 컨테이너 이미지 | ghcr.io/bridgecrewio/checkov:3.4.14 | Apache-2.0 | https://github.com/bridgecrewio/checkov | 사용자 정의 정책 자체 시험 |

### 로컬 보안 점검 도구 (CI 밖, 직접 실행)

| 이름 | 버전 | 라이선스 | 출처 | 용도 |
|---|---|---|---|---|
| Trivy (컨테이너 이미지) | aquasec/trivy:0.76.1 | Apache-2.0 | https://github.com/aquasecurity/trivy | 컨테이너 이미지 취약점 스캔 (`tools/trivy-scan.sh`) |
| Checkov (컨테이너 이미지) | bridgecrew/checkov:3.4.14 | Apache-2.0 | https://hub.docker.com/r/bridgecrew/checkov | 로컬 정책 시험 (ghcr 이미지 pull이 로컬에서 거부되어 Docker Hub 이미지 사용, 같은 버전) |
| gitleaks (Windows 바이너리) | 8.24.3 | MIT | https://github.com/gitleaks/gitleaks | push 전 로컬 시크릿 스캔 |

### 2단계 본구축 (`terraform/`, VM에서 실행)

| 이름 | 버전 | 라이선스 | 출처 | 용도 |
|---|---|---|---|---|
| HAProxy (Docker 공식 이미지) | haproxy:3.4.9 (3.4 LTS) | GPL-2.0 (일부 LGPL-2.1) | https://hub.docker.com/_/haproxy | web의 2단 LB (자기 앱 우선 + backup), Prometheus exporter 내장 |
| Prometheus (이미지) | prom/prometheus:v3.16.0 | Apache-2.0 | https://github.com/prometheus/prometheus | 지표 수집 |
| Grafana (이미지) | grafana/grafana:13.3.2 | AGPL-3.0 | https://github.com/grafana/grafana | 지표 시각화 (수정·배포 없이 실행만 함) |
| Prometheus node_exporter (Ubuntu `prometheus-node-exporter` 패키지) | Ubuntu 24.04 noble 저장소 버전 (2026-12-03~05 설치, 정확한 패키지 버전 미기록) | Apache-2.0 | https://packages.ubuntu.com/noble/prometheus-node-exporter | 노드 지표 |
| Redis (Ubuntu `redis-server` 패키지) | 7.0.15 (Ubuntu 24.04 `5:7.0.15-1ubuntu0.24.04.5`) | BSD-3-Clause (7.2 이하) | https://packages.ubuntu.com/noble/redis-server | 2A 단일 구성, 5B 복제 (redis-1·redis-2) |
| PostgreSQL (Ubuntu `postgresql-16` 패키지) | 16.x (Ubuntu 24.04 noble 저장소, 2026-12-03~05 설치, 정확한 마이너 버전 미기록) | PostgreSQL License | https://packages.ubuntu.com/noble/postgresql-16 | 2A 단일 구성, 5B 스트리밍 복제·pg_dump 백업 (db-1·db-2) |
| Redis Sentinel (Ubuntu `redis-sentinel` 패키지) | 7.0.15 (Ubuntu 24.04 `5:7.0.15-1ubuntu0.24.04.5`, 2026-12-05 확인) | BSD-3-Clause | https://packages.ubuntu.com/noble/redis-sentinel | 5B Redis 자동 페일오버 (redis-1·redis-2·web-1) |
| redis_exporter (이미지) | oliver006/redis_exporter:v1.99.0 | MIT | https://github.com/oliver006/redis_exporter | 5B Redis 지표 (monitoring VM 컨테이너) |
| postgres_exporter (이미지) | prometheuscommunity/postgres-exporter:v0.21.1 | Apache-2.0 | https://github.com/prometheus-community/postgres_exporter | 5B PostgreSQL 지표 (monitoring VM 컨테이너) |

### 로컬 검사 도구 (2단계 추가)

| 이름 | 버전 | 라이선스 | 출처 | 용도 |
|---|---|---|---|---|
| ShellCheck (이미지) | koalaman/shellcheck:v0.10.0 | GPL-3.0 | https://github.com/koalaman/shellcheck | 렌더링된 프로비저닝 스크립트 검사 (실행만 함) |
| actionlint (이미지) | rhysd/actionlint:1.7.7 | MIT | https://github.com/rhysd/actionlint | 워크플로 검사 |
| crane (go-containerregistry, 컨테이너 실행) | 버전 미기록 | Apache-2.0 | https://github.com/google/go-containerregistry | 2단계 GHCR 이미지 익명 pull 확인 1회 (로그인 없이 pull·digest 대조). 저장소 코드에서는 쓰지 않음 |
| Redis (이미지) | redis:7.0.15 | BSD-3-Clause | https://hub.docker.com/_/redis | 렌더링된 Redis 설정 로컬 동작 확인, 5B redis_exporter 지표 이름 확인 |
| Ubuntu (이미지) | ubuntu:24.04 | 이미지 안 패키지별 | https://hub.docker.com/_/ubuntu | 5B 로컬 확인: `redis-server`·`redis-sentinel`·`postgresql-16` 패키지 구성(Sentinel 페일오버·CONFIG REWRITE, pg_basebackup·백업 스크립트) 시험. 저장소 코드에서는 쓰지 않음 |
| PostgreSQL (이미지) | postgres:16 | PostgreSQL License | https://hub.docker.com/_/postgres | 5B 로컬 확인: postgres_exporter 지표 이름 확인. 저장소 코드에서는 쓰지 않음 |
| curl (이미지) | curlimages/curl:8.11.1 | curl License | https://github.com/curl/docker | 5B 로컬 확인: exporter `/metrics` 조회. 저장소 코드에서는 쓰지 않음 |

### 3단계 앱 MVP (`app/`)

FastAPI·Uvicorn·Gunicorn·uvicorn-worker·pytest·httpx2는 1단계 Spike와 같은 버전이다 (위 표). 전체 고정 목록은 `app/requirements.txt`, `app/requirements-test.txt`.

| 이름 | 버전 | 라이선스 | 출처 | 용도 |
|---|---|---|---|---|
| Python (Docker 공식 이미지) | 3.12.16-slim-trixie | PSF-2.0 (이미지 내 OS 패키지는 각자 라이선스) | https://hub.docker.com/_/python | 앱 베이스 이미지 |
| SQLAlchemy | 2.1.9 | MIT | https://www.sqlalchemy.org | PostgreSQL 비동기 접근 (파라미터 바인딩) |
| greenlet | 3.5.6 | MIT AND PSF-2.0 | https://github.com/python-greenlet/greenlet | SQLAlchemy 비동기 모드 필수 의존성 |
| asyncpg | 0.32.0 | Apache-2.0 | https://github.com/MagicStack/asyncpg | PostgreSQL 비동기 드라이버 |
| redis-py | 8.2.0 | MIT | https://github.com/redis/redis-py | Redis 클라이언트 (asyncio) |
| prometheus_client | 0.26.0 | Apache-2.0 AND BSD-2-Clause | https://github.com/prometheus/client_python | 앱 `/metrics` (gunicorn 다중 프로세스 모드) |

### 3단계 프론트 (`frontend/`)

전체 고정 목록은 `frontend/package-lock.json`. 실행 이미지에는 빌드 결과(정적 파일)만 들어가며, 아래 "빌드" 항목은 이미지에 포함되지 않는다.

| 이름 | 버전 | 라이선스 | 출처 | 용도 |
|---|---|---|---|---|
| React / React DOM | 19.3.1 | MIT | https://github.com/facebook/react | 화면 (scheduler 0.28.0 포함) |
| TanStack Query (react-query, query-core) | 5.108.4 | MIT | https://github.com/TanStack/query | 좌석 상태 폴링(1.5초)·요청 상태 관리 |
| React Router | 8.5.3 | MIT | https://github.com/remix-run/react-router | 화면 경로 (의존: @remix-run/route-pattern, cookie-es — MIT) |
| nginx-unprivileged (이미지) | nginxinc/nginx-unprivileged:1.31.7-alpine3.24 (+ 빌드 때 brotli-libs=1.2.1-r0 고정 설치) | nginx: BSD-2-Clause (이미지 내 OS 패키지는 각자 라이선스) | https://github.com/nginx/docker-nginx-unprivileged | 프론트 정적 파일 제공 (비루트 UID 101, :8081). 1.30.6은 이미지 CRITICAL 5건(nginx 4 + brotli-libs 1)이라 제외 |
| Node.js (이미지, 빌드) | node:26.14.0-trixie-slim (LTS Lithium) | MIT | https://hub.docker.com/_/node | 프론트 빌드 단계, 로컬 Vite 개발 서버 |
| Vite (빌드) | 8.4.1 | MIT | https://github.com/vitejs/vite | 개발 서버·번들 (의존: rolldown 1.3.4 MIT, lightningcss 1.33.0 MPL-2.0, postcss 8.5.34 MIT 등) |
| @vitejs/plugin-react (빌드) | 6.3.1 | MIT | https://github.com/vitejs/vite-plugin-react | JSX 변환 |
| TypeScript (빌드) | 7.0.2 | Apache-2.0 | https://github.com/microsoft/typescript-go | 타입 검사 |
| @types/react, @types/react-dom (빌드) | 19.3.3 / 19.3.0 | MIT | https://github.com/DefinitelyTyped/DefinitelyTyped | 타입 정의 |
| Playwright for Python (이미지, 로컬 검증 전용) | mcr.microsoft.com/playwright/python:v1.65.3-noble, playwright==1.65.3 | Apache-2.0 | https://github.com/microsoft/playwright-python | 브라우저 흐름 확인·화면 캡처 (`tests/app/e2e/capture.py`, VM 배포 캡처 `tools/capture_screens.py`), 배포물에 포함 안 됨 |

### 리포트·측정 도구 (`tools/md2pdf.py`, `docs/diagrams/build_diagrams.py`, `scenarios/S1-failure/*.py`)

Python 표준 라이브러리만 사용한다(추가 오픈소스 없음). PDF 변환은 PC에 설치된 Microsoft Edge의 headless 인쇄 기능을 호출만 한다.

## 주의

- Redis는 7.4부터 라이선스가 바뀌었다. 이 프로젝트는 7.0.15(BSD-3-Clause)를 쓴다.
- GPL·AGPL 계열(HAProxy, Grafana, k6 등)은 수정·재배포 없이 실행만 한다.
- 라이선스는 각 프로젝트의 LICENSE 파일로 최종 확인한다.
