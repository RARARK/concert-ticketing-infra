# 사용한 오픈소스와 라이선스

> 실제로 설치·사용한 버전을 기준으로 적는다. 버전은 설치 후 확인해서 갱신한다. (위반·미표기 시 5점 감점)

| 이름 | 버전 | 라이선스 | 출처 | 용도 |
|---|---|---|---|---|
| Terraform | (확인 후 기재) | BUSL-1.1 | https://github.com/hashicorp/terraform | 인프라 코드 |
| terraform-provider-cloudstack | 0.5.x | Apache-2.0 | https://github.com/cloudstack/terraform-provider-cloudstack | CloudStack 자원 관리 |
| PostgreSQL | 16.x | PostgreSQL License | https://www.postgresql.org | 예매 데이터 저장 |
| Redis | 7.0.x | BSD-3-Clause (7.2 이하) | https://github.com/redis/redis | 대기열, 좌석 상태, 선점 |

(이후 추가 예정: FastAPI, Uvicorn, Gunicorn, SQLAlchemy, React, Vite, Nginx, HAProxy, keepalived, k6, Prometheus, Grafana, exporters, Checkov, Trivy, gitleaks 등)

## 주의

- Redis는 7.4부터 라이선스가 바뀌었으므로, 실제 설치 버전을 확인해 해당 버전의 라이선스를 기재한다.
- GPL·AGPL 계열은 사용 조건을 확인한다.
- 라이선스는 각 프로젝트의 LICENSE 파일로 최종 확인한다.
