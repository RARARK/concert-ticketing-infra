# tools

Terraform·CloudStack 작업 보조 스크립트. **키·시크릿·서명 값은 어떤 출력·파일에도 남기지 않는다** (CLAUDE.md 규칙).

| 스크립트 | 실행 위치 | 하는 일 |
|---|---|---|
| **`tf-safe.sh`** | WSL | **사람이 직접 실행하는 terraform 명령은 모두 이것으로.** 출력에서 apiKey·signature 값과 tfvars 키·시크릿 원문을 가림. apply는 저장된 `<이름>.tfplan` 하나만 허용, `-auto-approve`·destroy·state 변경 거부. plan·apply 전에 API 호스트 IPv4 DNS를 점검해 실패·3초 초과면 실행하지 않음 |
| `wsl-pin-api-host.sh` | WSL (apply·revert는 sudo) | WSL DNS의 IPv6(AAAA) 조회 지연(약 10초) 회피: `/etc/hosts`에 API 호스트 IPv4 고정 + `wsl.conf` `generateHosts = false`. `show`(미리 보기) / `apply`(백업 후 적용) / `verify`(조회 시간, 고정 IP와 Windows DNS 일치) / `revert`(백업 복원) |
| `cs_vm_power.py` | WSL (VPN 연결) | S1 c-vmstop용 VM 정지·시작·상태 (`spike-` VM만, 이름이 정확히 1개 일치할 때만). stop/start는 `--yes` 없으면 dry-run. 마지막 줄은 `fault.sh`와 같은 시각 형식 |
| `cs_lb_healthcheck.py` | WSL (VPN 연결) | LB 헬스체크 정책 명세·조회·생성·삭제 (provider 미지원 자원). 생성·삭제는 `--yes` 없으면 dry-run |
| `trivy-scan.sh` | Windows Git Bash (Docker) | Trivy 0.76.1 컨테이너로 이미지 스캔 (docker.sock 미마운트, `docker save` tar). 원본은 `security/results/` |
| `tf-plan-redacted.sh` | WSL | `terraform plan` 출력에서 apiKey·signature를 가린 뒤 저장·요약. 실패하면 plan 파일 삭제. 출력 경로가 저장소 안이면서 .gitignore 대상이 아니면 실행 거부 |
| `cs_readonly.py` | WSL (VPN 연결) | CloudStack 읽기 전용 API(list*)로 사용량·VM·네트워크·공용 IP(앞 두 자리만)·LB 규칙·리소스 한도 조회. 모든 출력 가림 처리, 파일 저장 없음 |

```bash
# plan (출력은 저장소 밖)
tools/tf-plan-redacted.sh terraform/spike spike.tfplan /tmp/spike-plan.txt
tools/tf-plan-redacted.sh terraform/spike destroy.tfplan /tmp/destroy-plan.txt -- -destroy

# 사용량 조회
python3 tools/cs_readonly.py terraform/spike/terraform.tfvars
```

apply·destroy는 사람이 plan 결과를 확인한 뒤 직접 실행한다 (맨 `terraform` 대신 래퍼 사용):

```bash
tools/tf-safe.sh terraform/spike plan -destroy -out=destroy.tfplan   # 삭제 plan
time tools/tf-safe.sh terraform/spike apply destroy.tfplan          # 확인 후 적용
```
