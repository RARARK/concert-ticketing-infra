# 콘서트 티켓팅 서비스 인프라

> 인프라 설계 및 구축 최종 과제 · 공개 저장소: https://github.com/RARARK/concert-ticketing-infra

티켓 오픈 시각에 사용자가 몰려도 **빠르고(지연), 정확하고(중복 예매 0건), 공정하게(대기열)** 좌석을 예매할 수 있는 서비스와 인프라를 Solid Cloud에 Terraform으로 구축했다.

- **리포트:** [`docs/REPORT.md`](docs/REPORT.md) (PDF: [`docs/REPORT.pdf`](docs/REPORT.pdf), 내용 동일)
- **AI 활용 기록:** [`ai-log.md`](ai-log.md) · **오픈소스와 라이선스:** [`THIRD_PARTY.md`](THIRD_PARTY.md)
- **시연 영상:** 제출 zip의 `demo-video.mp4` (공개 저장소에는 올리지 않음). 예매 → 같은 좌석 동시 선점 → web 앱 멈춤 중 예매 → 1,000명 오픈(대기열 → 매진) → Grafana

## 개요

| 항목 | 내용 |
|---|---|
| 우선순위 | 1순위 성능·확장 / 2순위 가용성 |
| 규모 | 좌석 1,000석(4구역 × 250석), 동시 접속 1,000명 (도전 2,000명은 하지 않음) |
| 클라우드 | DKU Solid Cloud (Apache CloudStack), Isolated Network |
| IaC | Terraform `cloudstack/cloudstack ~> 0.5.0`, cloud-init |
| 앱 | FastAPI · React + TypeScript · PostgreSQL 16 (복제) · Redis 7.0 + Sentinel |
| LB | 가상 라우터 LB → 각 web의 HAProxy(`/healthz`) → 앱 (2단 구성) |
| 검증 | k6 · Prometheus · Grafana · 장애 주입·장부 도구 |
| 보안 | Checkov(+ 사용자 정의 정책 5개) · gitleaks · Trivy · GitHub Actions |
| 시나리오 | S1 장애 · S2 성장 |

## 구성도

![구성도](docs/diagrams/architecture.svg)

요청 처리·배포·시나리오 대응 흐름은 [`docs/diagrams/`](docs/diagrams/)와 리포트 3장에 있다.

## 주요 수치

| 지표 | 목표 | 결과 |
|---|---|---|
| 1,000명 스파이크 에러율 | 0.1% 이하 | 개선 전 25.0% → **개선 후 0%** (대기열·캐시·원자 선점, VM 증설 없음) |
| 좌석 조회 p95 / 선점 p95·p99 | 300ms / 500ms·1s | **97ms / 189·290ms** |
| 중복 예매 | 0건 | **0건** (예매가 일어난 모든 측정) |
| web 앱 멈춤 페일오버 / 장애 구간 에러율 | 30초 / 1% | **3.3~3.4초 / 0.8%** (헬스체크 2s → 1s 개선 후) |
| web VM 정지 페일오버 / 장애 구간 에러율 | 30초 / 1% | 13.8초 / **2.9% 미달** (가상 라우터 LB 의존, 1회) |
| Redis 마스터 장애 전환 / 손실 / 장애 구간 에러율 | 30초 / 1초 / 1% | **6.1~8.4초 / 0건** (이 쓰기 부하에서) / 0.98~1.12% **경계** (4회) |
| Redis 계획된 전환 선점 손실 구간 | 1초 | 10.0초 → **1.0초** (앱의 마스터 주소 주기 확인, 각 1회, 보장 아님) |
| DB 프라이머리 장애 (수동 승격) | RTO 5분 / RPO 1분 | **153초(부분)·157초(완전) / 0** — 장애 구간 에러율 58.8%는 미달 |
| 전체 재구축 RTO | 15분 | **215.5초** (apply 시작 → 데이터 경로 준비) |

판정 전체는 [리포트](docs/REPORT.md) 6-5절 SLO 통합표. 단계별 근거: [`evidence/`](evidence/) (1 환경 검증 · 2 본구축 · 3 앱 MVP · 4 S2 개선 전 · 5 S2 개선 · 6 S1 장애)

## 저장소 구성

```
CLAUDE.md          AI 작업 지침
ai-log.md          AI 활용 기록
THIRD_PARTY.md     사용한 오픈소스와 라이선스
docs/              리포트(REPORT.md·PDF), 도식(diagrams/)
terraform/         인프라 코드(루트 + modules/), policies/(Checkov 사용자 정의 정책), spike/(1단계)
app/               백엔드 (FastAPI)
frontend/          프론트엔드 (React + TypeScript)
config/            HAProxy·Sentinel·백업·Prometheus·Grafana 설정 템플릿
tests/             앱 테스트, load/(k6), cloudinit/(렌더링 검사), policies/(정책 시험)
scenarios/         S1 장애 주입·측정 도구, S1 그래프 생성기
tools/             tf-safe.sh, deploy-web.sh, reset-test-data.sh, ha-status.sh, db-promote.sh, md2pdf.py 등
evidence/          단계별 측정 요약, 캡처, 그래프
```

## 실행 방법

### 로컬 개발 환경

```bash
cp .env.example .env          # 값은 로컬용으로 수정 (커밋 금지)
docker compose -f compose.dev.yaml up -d
```

### 인프라 배포 (VPN 연결 필요, WSL에서)

`terraform`은 출력 가림·저장된 plan만 적용하는 래퍼 [`tools/tf-safe.sh`](tools/tf-safe.sh)로만 실행한다.

```bash
cp terraform/terraform.tfvars.example terraform/terraform.tfvars   # 실제 값 입력 (커밋 금지)
tools/tf-safe.sh terraform init
tools/tf-safe.sh terraform plan -out=main.tfplan    # plan을 읽고
tools/tf-safe.sh terraform apply main.tfplan        # 저장된 plan만 적용
```

확인 (Git Bash): `tools/ha-status.sh`(Redis·PostgreSQL 복제, 백업 요약), `tools/deploy-web.sh check`(web 이미지·플래그 일치)

삭제:

```bash
tools/tf-safe.sh terraform plan -destroy -out=destroy.tfplan
tools/tf-safe.sh terraform apply destroy.tfplan
```

### 시연 재현 (시연 영상의 장면, 배포 후 Windows Git Bash)

모든 명령은 같은 Git Bash 창에서 실행한다(접속 정보가 셸 변수에 들어 있다). 공용 IP는 출력하지 않는다.

```bash
. tools/ct-env.sh && ct_load                  # Terraform output에서 접속 정보 읽기 (CT_LB_IP 등)
tools/grafana-dashboards.sh push              # Grafana 대시보드 넣기 (재구축할 때마다 1번)

# 1,000명 부하용 k6 시나리오를 loadgen에 올리기
ct_ssh loadgen 'mkdir -p ~/load/lib ~/load/results'
for f in tests/load/*.js tests/load/*.py; do ct_scp_to loadgen "$f" "load/$(basename "$f")"; done
ct_scp_to loadgen tests/load/lib/s2-flow.js load/lib/s2-flow.js
```

| 장면 | 방법 |
|---|---|
| 예매 흐름 | 브라우저로 `http://$CT_LB_IP/` → 좌석 선택 → 좌석 클릭(선점) → 결제 → 예매 내역 |
| 같은 좌석 동시 선점 | 사용자 ID는 브라우저 저장소에 생기므로, 두 번째 사용자는 다른 브라우저 프로필로 연다. 예: `msedge --user-data-dir=<빈 폴더> --app="http://$CT_LB_IP/"`. 같은 좌석을 거의 동시에 누르면 한쪽만 선점, 다른 쪽은 "방금 다른 사람이 선점한 좌석입니다." |
| web 앱 멈춤 중 예매 | 화면 하단의 응답 node를 확인하고 그 web의 앱을 멈춘다: `ct_ssh web-1 'sudo docker pause app'` → 몇 초 뒤 다른 web이 응답하고 예매도 된다 → `ct_ssh web-1 'sudo docker unpause app'` |
| 1,000명 오픈 (대기열 → 매진) | 아래 k6를 실행하고 약 5초 뒤 브라우저에서 좌석 선택 → 대기 순번이 줄어든 뒤 입장, 약 100초 뒤 매진. k6는 약 3분 20초 뒤 끝난다 |
| Grafana | `ssh "${CT_SSH_OPT[@]}" -N -L 3000:127.0.0.1:3000 -p "$(_ct_port monitoring)" "ubuntu@$CT_SSH_IP" &` 후 `http://localhost:3000`, 대시보드 "콘서트 티켓팅 — S2 측정". 관리자 비밀번호는 monitoring VM의 `/etc/concert/grafana.env`에 있다(화면에 출력하지 말고 `… \| clip`으로 복사) |

```bash
# 1,000명 오픈 (운영 구성: 원자 선점·캐시·대기열 켬)
ct_ssh loadgen "cd ~/load && k6 run -q --no-color -e BASE_URL=http://$CT_LB_IP -e EXPECT_LOCK_MODE=redis -e EXPECT_CACHE_ENABLED=true -e QUEUE=1 -e TEST_ID=demo s2-spike.js > results/demo.log 2>&1; echo 'k6 끝 rc='\$?" &

# 다시 하기 전에: k6가 끝난 뒤 예매·선점·대기열을 비운다 (선점 만료까지 최대 5분 30초 기다림)
tools/reset-test-data.sh reset
```

- 한 번 입장한 사용자는 예매를 끝내지 않으면 10분 동안 입장 상태가 유지되어 다시 줄을 서지 않는다(새로고침해도 맨 뒤로 밀리지 않게 한 설계). 대기열을 다시 보여 주려면 예매를 끝낸 사용자나 새 브라우저 프로필을 쓴다.
- 1,000명 부하 중에는 가상 라우터가 바빠 PC에서 가는 SSH 연결(Grafana 터널 등)이 끊길 수 있다. 끊기면 터널을 다시 연다. 서버 쪽 에러는 0건이었다.

### 도식·리포트 PDF

제출한 `docs/REPORT.pdf`는 `docs/REPORT.md`를 바탕으로 별도로 만든 확정본이다.

```bash
python docs/diagrams/build_diagrams.py   # 도식 SVG 다시 만들기
```

`tools/md2pdf.py`(Edge headless)는 초안 확인용 변환기다. 실행하면 `docs/REPORT.pdf`를 다른 스타일로 덮어쓰므로 확정본을 바꿀 때만 쓴다.
