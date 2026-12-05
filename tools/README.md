# tools

Terraform·CloudStack 작업 보조 스크립트. **키·시크릿·서명 값은 어떤 출력·파일에도 남기지 않는다** (CLAUDE.md 규칙).

| 스크립트 | 실행 위치 | 하는 일 |
|---|---|---|
| **`tf-safe.sh`** | WSL | **사람이 직접 실행하는 terraform 명령은 모두 이것으로.** 출력에서 apiKey·signature 값과 tfvars 키·시크릿 원문을 가림. apply는 저장된 `<이름>.tfplan` 하나만 허용, `-auto-approve`·destroy·state 변경 거부. plan·apply 전에 API 호스트 IPv4 DNS를 점검해 실패·3초 초과면 실행하지 않음. apply 시작·끝 시각·rc·초·결과 줄을 `tools/results/tf-apply.log`에 남김 |
| `wsl-pin-api-host.sh` | WSL (apply·revert는 sudo) | WSL DNS의 IPv6(AAAA) 조회 지연(약 10초) 회피: `/etc/hosts`에 API 호스트 IPv4 고정 + `wsl.conf` `generateHosts = false`. `show`(미리 보기) / `apply`(백업 후 적용) / `verify`(조회 시간, 고정 IP와 Windows DNS 일치) / `revert`(백업 복원) |
| `cs_vm_power.py` | WSL (VPN 연결) | S1 vmstop용 VM 정지·시작·상태. 대상은 `--name` 또는 `--network-id`+`--ip`(2단계, output 값)로 정확히 1개, `spike-`·`ct-` VM만. stop/start는 `--yes` 없으면 dry-run. 마지막 줄은 `fault.sh`와 같은 시각 형식 |
| **`ct-env.sh`** | Windows Git Bash (source) | 2단계 도구 공통. `ct_load`가 `terraform output`(tf-safe 경유)에서 공용 IP·SSH 포트·사설 IP·`network_id`를 읽음(`\r` 제거, 값 형식 검사). `ct_ssh`·`ct_scp_*`는 **배포별 `~/.ssh/known_hosts.concert.<network_id>` + `StrictHostKeyChecking=accept-new`**(지시서 2-11). `ct_forget <vm>`은 `-replace`한 VM 항목만 삭제. `ct_redis_master`: Sentinel에 물은 현재 Redis 마스터 VM 이름(Sentinel 없으면 redis-1). `ct_vm_power <status\|stop\|start> <vm> [--yes]`: WSL의 `cs_vm_power.py`를 network_id + 사설 IP로 부름 |
| **`deploy-web.sh`** | Windows Git Bash | web 앱 한 대씩 교체 `deploy <이미지:태그>` (실패 시 바꾼 web 모두 되돌림, 성공 시 `terraform/app-image.auto.tfvars` 갱신), 실험 플래그 변경 `flags LOCK_MODE=… CACHE_ENABLED=… QUEUE_SESSION_SECONDS=…`(허용 키는 스크립트 머리말, 시크릿은 받지 않음), 불일치 점검 `check`(이미지 + web끼리 플래그·DB 호스트·Sentinel 줄 비교), (5B 결정 5) DB 승격 뒤 앱 전환 `db-host <db-1\|db-2>`(VM 안에서 `DATABASE_URL` 호스트만 바꿈). `--probe <이름>`으로 교체 중 실패 수 실측. 교체 전 HAProxy 런타임 소켓(로컬 유닉스 소켓, root만)으로 local을 drain하고 healthz 후 되돌린다(소켓 없는 web은 drain 없이). VM 쪽 동작은 `deploy-web-remote.sh` |
| `capture-screens.sh` | Windows Git Bash (Docker) | VM 배포(LB 경유) 화면 캡처 `failed`(결제 실패 402, 앞뒤로 `deploy-web.sh flags PAYMENT_FAIL_RATE=1`→`0`) / `expired`(선점 만료). Playwright 컨테이너에서 `capture_screens.py` 실행, 화면의 node(학번)를 web-N으로 가리고 남으면 저장 안 함. 결과 `tools/results/capture/`(gitignore) → 확인 후 `evidence/`로 |
| **`grafana-dashboards.sh`** | Windows Git Bash | `push`: `config/grafana/dashboards.yml`(provider)·`dashboards/concert-s2.json`을 monitoring VM의 `/etc/grafana/provisioning/dashboards/`에 SSH로 넣고(user_data 아님, **E 재구축 뒤 다시 실행**) API로 로드 확인. provider가 처음이면 Grafana 재시작(측정 중 금지). `check`: 확인만. JSON은 `config/grafana/build_dashboard.py`로 생성(손으로 고치지 않음, push가 불일치를 거부) |
| `run-s2-measure.sh` | Windows Git Bash | S2 측정 1회 `<ID> <lock> <cache> <QUEUE 0\|1> [VU]`: reset → L0 → reset → backend-stats → L3 스파이크(원시 CSV) → slim·(대기열이면 `s2_queue.py`) → 단계별 표 → DB 중복 예매 확인. 결과 `tools/results/stage5/`(gitignore). 플래그는 미리 `deploy-web.sh flags` |
| `run-contention.sh` | Windows Git Bash | 같은 좌석 동시 선점 `<ID> [회수] [인원]` (loadgen `~/apptest/contention.py` → LB). reset 1회 → N회 → DB 중복 예매 확인. 결과 `tools/results/stage5/<ID>.jsonl` |
| **`reset-test-data.sh`** | Windows Git Bash | `status`: 예매 수·Redis 선점 키 수·대기열 키(`queue:*`) 수·LB 좌석 상태. Redis는 **현재 마스터**(`ct_redis_master`)에 붙음. `reset [--yes]`: 선점 키가 TTL로 0이 될 때까지 대기 → 확인 질문(`reset` 입력, 터미널 없으면 거부) → 공연 1 예매 삭제(큰 시드가 없으면 `TRUNCATE bookings RESTART IDENTITY`, 있으면 `DELETE … WHERE concert_id = 1` + S1 장부가 시드 공연 빈 좌석((7s + 공연) mod 10 ≥ 7)에 남긴 예매 삭제를 한 트랜잭션으로, 후 시드 예매 수 불변·장부 예매 0 확인) → 대기열 키 `queue:*` 삭제(SCAN+DEL, 남은 0 확인) → 예매 0·좌석 전부 A 확인. 기록 `tools/results/reset.log`. DB는 db-1 고정 (S1 DB 승격 뒤에는 쓰지 않음) |
| `seed-large.sh` | Windows Git Bash | (S1) 백업 복원 RTO용 큰 시드: `status`(db-1·db-2 공연·좌석·예매 수, DB 크기) / `apply [--yes]`(공연 2~101 × 1,000석, 공연마다 예매 정확히 700석, `generate_series` 한 트랜잭션, 다시 실행해도 같음) / `remove [--yes]`(공연 2 이후 삭제) / `sql apply\|remove`(SQL만 출력). 공연 1은 건드리지 않음. 로컬 postgres:16 실측: 예매 7만·DB 31 MB·약 1.6초. 기록 `tools/results/seed-large.log` |
| `rpo-redis-ledger.py` | web의 앱 컨테이너 (`docker exec -i app python -`) | (S1, 초안) Redis 장부: 앱 코드(`load_settings`+`create_redis`)로 붙어 `write <ID> [초] [건/초] [동시]`(`SET rpo:<ID>:<n> EX 3600`, 한 줄 = 시도·결과 종류, 1초마다 Sentinel이 본 마스터) / `check <ID>`(지금 마스터의 n 범위, SCAN). 비밀번호는 컨테이너 환경변수에서만. 보통 `scenarios/S1-failure/run_redis_case.sh`가 부름 |
| **`ha-status.sh`** | Windows Git Bash | (5B) 가용성 상태 읽기 전용 요약 `[redis\|db\|all]`: Redis별 `INFO replication`·clients, Sentinel 3곳(redis-1·redis-2·web-1)이 본 마스터·복제본 수·다른 Sentinel 수·quorum·`CKQUORUM`·TILT/switch-master 횟수, DB별 역할·`pg_stat_replication`·복제 슬롯·수신 상태, db-2 백업 로그 마지막 3줄. 비밀번호는 VM 안에서만 읽음 |
| `sentinel-events.sh` | Windows Git Bash | (S1) 세 Sentinel(redis-1·redis-2·web-1) 로그의 판정·전환 이벤트(`+sdown`·`+odown`·`+switch-master`·`+convert-to-slave`·`+tilt` 등)를 VM 시간대(`date +%z`)로 epoch ms로 바꿔 시각순 표. `[--since ms] [--until ms] [--inject ms] [--name 이름]`: `--inject`를 주면 주입 후 ms와 요약, `--name`이면 `tools/results/stage6/<이름>.sentinel.csv`. 파싱은 `sentinel_events.py`. 읽기만 함 |
| `db-promote.sh` | Windows Git Bash (+WSL API) | (측정은 6~7단계) `<db-2\|db-1> [--no-fence]`: 대상이 복제본인지 확인 → 사람 확인(대상 이름 입력) → 옛 프라이머리 PostgreSQL stop+mask(SSH 되면) → **CloudStack API로 옛 프라이머리 VM 정지 → `Stopped` 확인, 아니면 승격 중단**(split brain 방지) → `pg_promote()` → 승격 확인. **옛 프라이머리 VM은 다시 켜지 않는다.** 앱 전환은 이어서 `deploy-web.sh db-host <대상>`. `check-backup <VM>`: 마지막 성공 백업의 `server=`가 새 프라이머리인지. 기록 `tools/results/db-promote.log` |
| `backup-fetch.sh` | Windows Git Bash | (5B 6-1) db-2의 최신 `pg_dump` 백업 1개를 **저장소 밖** `~/concert-backups/`(`BACKUP_DIR`)로 복사, 원격·로컬 sha256 일치 확인, `fetch.log` 한 줄. 자동 삭제 안 함 |
| `backend-stats.sh` | Windows Git Bash | 측정 중 1초 간격 `start <이름> [초]`·`stop`·`fetch`: db-1·db-2 `pg_stat_activity` 상태별 연결·commit/rollback·deadlock·`in_recovery`, redis-1·redis-2 `INFO`(`role`·clients·ops/s·거절·축출). 결과 `tools/results/stats/<이름>.<vm>.csv`(5A까지는 `.{db,redis}.csv`) + 요약(역할 바뀜 횟수). 닿지 않는 VM은 stop·fetch에서 건너뜀. VM 쪽은 `backend-stats-remote.sh`(root, `/var/tmp/ct-stats/`) |
| `collect-timestamps.sh` | Windows Git Bash | 모든 VM의 `/var/lib/provision-timestamps`를 모아 구간표 (`timestamps_table.py`). 결과 `tools/results/`(gitignore) |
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
tools/tf-safe.sh terraform/spike apply destroy.tfplan               # 확인 후 적용 (시각은 tools/results/tf-apply.log)
```
