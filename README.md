# 콘서트 티켓팅 서비스 인프라

> 인프라 설계 및 구축 최종 과제 · 32201274 김형수

티켓 오픈 시각에 사용자가 몰려도 **빠르고(지연), 정확하고(중복 예매 0건), 공정하게(대기열)** 좌석을 예매할 수 있는 서비스와 인프라를 Solid Cloud에 Terraform으로 구축한다.

## 개요

| 항목 | 내용 |
|---|---|
| 우선순위 | 1순위 성능·확장 / 2순위 가용성 |
| 규모 | 좌석 1,000석, 동시 접속 1,000명 (도전 2,000명) |
| 클라우드 | Solid Cloud (Apache CloudStack), Isolated Network |
| IaC | Terraform `cloudstack/cloudstack ~> 0.5.0` |
| 앱 | FastAPI · React + TypeScript · PostgreSQL 16 · Redis 7 + Sentinel |
| 검증 | k6 부하 테스트 · Prometheus · Grafana |
| 시나리오 | S1 장애 · S2 성장 |

## 구성도

(작성 예정)

## 주요 수치

| 지표 | 목표 | 결과 |
|---|---|---|
| 좌석 조회 p95 | 300ms 이하 | (측정 예정) |
| 요청 성공률 (정상 부하) | 99.9% 이상 | (측정 예정) |
| 중복 예매 | 0건 | (측정 예정) |
| web 페일오버 시간 | 30초 이내 | (측정 예정) |

## 저장소 구성

```
CLAUDE.md          AI 작업 지침
ai-log.md          AI 활용 기록
THIRD_PARTY.md     사용한 오픈소스와 라이선스
docs/              리포트(REPORT.md)와 문서
terraform/         인프라 코드, policies/(사용자 정의 정책)
app/               백엔드 (FastAPI)
frontend/          프론트엔드 (React + TypeScript)
config/            서버 설정 템플릿
tests/             단위 테스트, load/(k6 스크립트)
scenarios/         S1·S2 시나리오 재현 스크립트와 기록
evidence/          캡처와 측정 결과 요약
```

## 실행 방법

### 로컬 개발 환경

```bash
cp .env.example .env          # 값은 로컬용으로 수정
docker compose -f compose.dev.yaml up -d
```

### 인프라 배포 (VPN 연결 필요)

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars   # 실제 값 입력 (커밋 금지)
terraform init
terraform plan -out=tf.plan
terraform apply tf.plan
```

## 리포트

`docs/REPORT.md` (작성 예정)
