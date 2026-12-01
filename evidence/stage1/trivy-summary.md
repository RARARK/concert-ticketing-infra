# Spike 앱 이미지 Trivy 스캔 요약

> 원본 JSON은 `security/results/`(.gitignore)에 있다. 이 문서는 요약이다.

- 도구: Trivy 0.76.1 (`aquasec/trivy:0.76.1` 컨테이너, 10주차 실습 기준 버전). 호스트 `docker.sock`은 마운트하지 않고 `docker save`로 만든 tar만 스캔 ([`tools/trivy-scan.sh`](../../tools/trivy-scan.sh))
- 대상: `terraform/spike/app/Dockerfile`로 로컬 빌드한 이미지 (앱·Python 의존성 동일, 기본 이미지만 비교)
- 스캔: 2026-12-01, `--scanners vuln`

| 기본 이미지 | OS | CRITICAL | HIGH | MEDIUM | LOW | UNKNOWN |
|---|---|---:|---:|---:|---:|---:|
| `python:3.12.16-slim-bookworm` (현재 Spike) | Debian 12.15 | **2** | 100 | 160 | 119 | 11 |
| `python:3.12.16-slim-trixie` (비교) | Debian 13.8 | **0** | 54 | 85 | 85 | 11 |

bookworm의 CRITICAL 2건 (둘 다 OS 패키지, 수정 버전 없음):

| CVE | 패키지 | 설치 버전 | 수정 버전 |
|---|---|---|---|
| CVE-2025-7458 | libsqlite3-0 | 3.40.1-2+deb12u2 | 없음 |
| CVE-2023-45853 | zlib1g | 1:1.2.13.dfsg-1 | 없음 |

- Python 패키지 쪽은 두 이미지 모두 MEDIUM 5, LOW 1이며 전부 기본 이미지에 들어 있는 `pip 25.0.1`이다. 앱 의존성(FastAPI, Uvicorn 등)에서는 0건
- 판단: 기본 이미지를 `python:3.12.16-slim-trixie`로 바꾸면 CRITICAL 0 기준을 충족한다. 적용 시점은 결정 대기 (C 이후 E 재구축과 함께 적용 제안)
