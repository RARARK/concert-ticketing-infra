# tools

Terraform·CloudStack 작업 보조 스크립트. **키·시크릿·서명 값은 어떤 출력·파일에도 남기지 않는다** (CLAUDE.md 규칙).

| 스크립트 | 실행 위치 | 하는 일 |
|---|---|---|
| `tf-plan-redacted.sh` | WSL | `terraform plan` 출력에서 apiKey·signature를 가린 뒤 저장·요약. 실패하면 plan 파일 삭제. 출력 경로가 저장소 안이면서 .gitignore 대상이 아니면 실행 거부 |
| `cs_readonly.py` | WSL (VPN 연결) | CloudStack 읽기 전용 API(list*)로 사용량·VM·네트워크·공용 IP(앞 두 자리만)·LB 규칙·리소스 한도 조회. 모든 출력 가림 처리, 파일 저장 없음 |

```bash
# plan (출력은 저장소 밖)
tools/tf-plan-redacted.sh terraform/spike spike.tfplan /tmp/spike-plan.txt
tools/tf-plan-redacted.sh terraform/spike destroy.tfplan /tmp/destroy-plan.txt -- -destroy

# 사용량 조회
python3 tools/cs_readonly.py terraform/spike/terraform.tfvars
```

apply·destroy는 사람이 plan 결과를 확인한 뒤 직접 실행한다: `time terraform apply <plan 파일>`
