# AI 작업 지침 (CLAUDE.md)

이 저장소에서 AI(Claude Code 등)가 작업할 때 항상 따르는 규칙이다. 상세 설계는 아래 문서를 기준으로 한다.

- 설계·결정 사항: `docs/private/기획서.md`
- 2단계(본구축) 지시서: `docs/private/stage2-build-brief.md`
- 과제 요구사항·채점 기준: `docs/private/과제안내_요약.md`
- 수업 내용 활용 기준: `docs/private/수업자료_과제활용_정리.md`

## 프로젝트 맥락

- 콘서트 티켓팅 서비스. 오픈 시각 트래픽 폭주에서도 빠르고(지연), 정확하고(중복 예매 0건), 공정하게(대기열) 좌석을 예매한다.
- 우선순위: 1순위 성능·확장, 2순위 가용성.
- 규모: 좌석 1,000석(4구역 × 250석), 동시 접속 최종 1,000명, 대기열 동시 상한 200명.
- 시나리오: S1 장애, S2 성장.

## 고정 사항 (임의로 바꾸지 않는다. 바꿔야 하면 먼저 제안하고 확인받는다)

- 인프라: Solid Cloud(Apache CloudStack), Terraform `cloudstack/cloudstack ~> 0.5.0`, Isolated Network.
- 구성: web × 2(+web-3 확장 실험), Redis 마스터/복제본 + Sentinel 3개, PostgreSQL 16 프라이머리/복제본, monitoring(Prometheus·Grafana), loadgen(k6).
- LB: 2단 구성. 가상 라우터 LB(외부 진입, 연결 수준 장애 제외) → 각 web의 HAProxy(`/healthz` HTTP 체크로 앱 멈춤 제외) → 양쪽 앱. keepalived VIP는 쓰지 않는다 (1단계 실측으로 결정, 2026-12-02).
- 스택: 백엔드 Python + FastAPI(gunicorn + uvicorn worker), 프론트 React + TypeScript + Vite(SPA, nginx-unprivileged로 서빙).
- 워크로드: 앱·프론트는 컨테이너, PostgreSQL·Redis는 VM에 cloud-init으로 직접 설치.
- 좌석 선점: Redis `SET NX EX`(원자적), 예매 확정: PostgreSQL 유니크 제약.
- 좌석 상태 반영: 폴링(1~2초).
- 개선 기능은 환경변수로 켜고 끌 수 있게 만든다 (예: `QUEUE_ENABLED`, `LOCK_MODE`, `CACHE_ENABLED`). 개선 전후를 같은 코드로 측정하기 위해서다.

## 반드시 지킬 규칙

- **시크릿을 코드·문서·로그에 쓰지 않는다.** API 키, 비밀번호는 변수·환경변수로 받는다. 예시 파일(`*.example`)에는 가짜 값만 쓴다.
- 사용자가 실제 키·비밀번호·tfvars 값을 대화에 붙여 넣으려 하면 멈추고 알려 준다.
- provider·API 오류 출력은 apiKey/signature를 가린 뒤에만 표시한다.
- 버전을 고정한다: 컨테이너 이미지 태그에 `latest` 금지, Python은 `==`, npm은 lock 파일 사용.
- 컨테이너는 비루트(숫자 UID)로 실행하고 `/healthz`와 버전 표시를 둔다. `/healthz`는 Redis·DB에 의존하지 않는다.
- Terraform: `variables.tf`·`outputs.tf` 분리, `terraform.tfvars.example`만 제공, 콘솔에서 만든 자원에 의존하지 않는다.
- 보안 규칙: SSH(22)는 VPN을 거친 출발지(OpenVPN SNAT 주소 `10.0.0.10/32`, 클라이언트 대역 10.8.0.0/24는 방화벽에 보이지 않음)에서만 허용하고, 개인 단위 통제는 SSH 공개키 인증으로 한다. Redis(6379)·PostgreSQL(5432)은 외부에 열지 않는다.
- DB 쿼리는 파라미터 바인딩으로 작성한다.
- **모르는 provider 리소스·속성은 지어내지 말고 "확인 필요"로 표시한다.** CloudStack provider 0.5.x 문서에 없는 것은 작게 시험한 뒤 쓴다.
- 오픈소스를 추가하면 `THIRD_PARTY.md`에 이름·버전·라이선스·출처를 추가한다.

## 작업 방식

- 큰 변경은 먼저 계획을 보여 주고 확인받는다. 자동 실행·자동 승인은 쓰지 않는다.
- `terraform apply`·`destroy`는 사람이 plan을 확인한 뒤 직접 실행한다. AI는 명령을 제안만 한다.
- 작업이 끝나면 `docs/private/ai-log.md`에 붙일 한두 줄 메모(맡긴 일, 확인 방법, AI 오류 여부)를 함께 제시한다. 최종 `ai-log.md`는 제출 전에 이 메모를 바탕으로 한 번에 작성한다.

## 완료 기준 (Definition of Done)

- Terraform: `terraform fmt -check -recursive`, `terraform validate`, Checkov(기본 + `terraform/policies/` 사용자 정의 정책) 통과.
- 앱: 로컬 Docker Compose에서 동작, `/healthz` 200, 단위 테스트 통과.
- 동시성: 같은 좌석 동시 요청 시 성공 1건, 나머지 거절, 중복 예매 0건.
- 컨테이너: Trivy 이미지 스캔 결과 확인(CRITICAL 0건 또는 수용 사유 기록), gitleaks 통과.
