# 1단계 Spike 결과 요약 (공개용)

> 원본은 `docs/private/stage1-result.md`(비공개)에 있다. 이 문서는 IP·학번을 가린 요약본이다.
> 실제 실행한 결과만 적는다. 측정하지 않은 항목은 "미측정"으로 둔다.

## 목적

본구축 전에 다음 불확실성을 실측으로 확인한다.

1. Terraform으로 Isolated Network 전체(네트워크, 공용 IP, 방화벽, 포트포워딩, Egress)를 구성할 수 있는가
2. CloudStack 가상 라우터 LB가 분산하는가
3. 백엔드 장애를 자동으로 제외하는가, 얼마나 걸리는가
4. web VM(Small) 1대의 처리 성능
5. 삭제 후 재생성 시간 (Terraform 완료, HTTP 응답 가능)

## 환경

- DKU Solid Cloud (Apache CloudStack), Zone `DKU`, Terraform 1.17.1 (WSL2 Ubuntu 24.04), provider `cloudstack/cloudstack` 0.5.0
- 코드: [`terraform/spike/`](../../terraform/spike/) — Isolated Network 192.168.0.0/24, 공용 IP 2개(SSH용·LB용), web × 2 (Small 1 vCPU / 2 GiB), loadgen × 1 (Medium 2 vCPU / 4 GiB)
- web: Docker `29.1.3-0ubuntu3~24.04.2`, Spike 앱(FastAPI 0.165.0, gunicorn 27.0.1 + uvicorn-worker, worker 2, UID 10001, `/healthz`·`/`·`/seats`)
- loadgen: k6 v2.4.0
- `/seats`는 실제 예매 기능이 아니라 합성 부하 측정용 API(메모리 데이터 1,000석, 응답 약 46KB)
- 2026-12-02부터 web 이미지 기본을 `python:3.12.16-slim-trixie`로 바꿈(`spike-0.2.0`, Trivy CRITICAL 0 — [`trivy-summary.md`](trivy-summary.md)). B 재확인·D·E·netdrop·vmstop은 이 이미지로 측정

## 결과

측정은 대부분 **1회**다(`docker stop`만 2회). 반복 측정으로 분포를 본 것이 아니다.

| ID | 항목 | 결과 |
|---|---|---|
| A | fmt·validate·Checkov | fmt·validate 통과. Checkov는 CI 실행 후 기재 |
| B | LB 분산 | **통과** — 100/100 성공, web-1 50 / web-2 50 완전 교대 (2회: 12-01, 12-02 재확인) |
| C | 장애 감지·제외 | `docker stop` 2회: **실패 0건, 1초 이내 제외, 복구 4.1·4.4초**<br>netdrop(포트 80 무응답) 1회: **10.8초 제외, 실패 11건, 복구 3.4초**<br>VM 정지 1회: **19.1초 제외, 실패 12건, 재포함 47.1초**(VM 부팅 포함)<br>`docker pause`(응답 정지) 1회: **자동 제외 안 됨, 180초 내내 요청 50% 타임아웃** → SLO 미충족 |
| C-2 | LB 헬스체크 지원 | provider 0.5.0: **미지원**. CloudStack API: 존재·호출 가능. 가상 라우터 LB 제공자: **거부** (`errorcode 430`, "HealthCheck Policy is not supported by LB Provider") |
| 판단 | LB 방식 | **2단 구성: 가상 라우터 LB → 각 web의 HAProxy(`/healthz` HTTP 체크) → 양쪽 앱.** 가상 라우터 LB가 연결 수준 장애(프로세스·네트워크·VM)를 30초 안에 빼고, HAProxy가 응답 정지형 앱 장애를 맡는다. keepalived는 쓰지 않음 |
| D | web 1대 처리 성능 | `/seats` **400 RPS까지 실패 0건, p95 3.1ms, CPU 평균 35%** → 시험 범위에서 포화점 못 찾음 (합성 부하, 참고값) |
| E | 삭제 후 재생성 시간 | destroy **43.3 / 41.6초** (2회). apply **77.3초**, LB 최초 HTTP 성공 **160.5초**, 전체 백엔드 준비 **371.8초** (1회). web 1대 준비 시간이 **외부 Ubuntu 미러에 따라 97초 ~ 303초**로 흔들림 |

### B. 가상 라우터 LB 분산

- Windows(VPN)에서 LB 공용 IP로 `curl.exe` 100회 순차 요청: HTTP 200 100/100, web-1 50 / web-2 50, 연속 99쌍 모두 응답 서버가 바뀜(라운드로빈)
- 지연(VPN 포함): median 29.0ms, p95 46.1ms, max 76.8ms
- LB 응답에 `connection: close`가 붙어 **요청마다 TCP 연결이 새로 만들어짐**. web에 직접 요청하면 keep-alive 유지 → LB 경유 측정과 web 직접 측정은 그대로 비교하지 않는다
- Hairpin: 같은 네트워크의 loadgen → LB 공용 IP 10/10 성공 → 장애 실험(C)은 loadgen에서 수행
- 재확인(12-02, 재구축 직후, `spike-0.2.0`): 100/100 성공, 50 / 50, 99쌍 모두 교대. median 35.1ms, p95 64.2ms. 약 1초 응답 2건(양쪽 노드 1건씩, TCP 연결 재시도로 추정)

### C. 장애 감지·제외 (`docker stop`, 1회차)

loadgen에서 LB 공용 IP로 0.5초 간격 요청(타임아웃 2초)을 보내며 web-1 컨테이너를 180초 동안 중지했다.

| 구간 | 요청 | 실패 | 응답 분포 | 지연 p50 / p95 (ms) |
|---|---:|---:|---|---|
| 기준 (31.5s) | 64 | 0 | web-1 32 / web-2 32 | 10.6 / 11.2 |
| 장애 (181.0s) | 363 | **0** | web-1 0 / web-2 363 | 10.5 / 11.4 |
| 복구 후 (86.0s) | 173 | 0 | web-1 83 / web-2 90 | 10.6 / 11.2 |

- 원래 web-1 차례였던 첫 요청(주입 후 0.69초)부터 web-2가 응답했고, 실패는 0건이었다 → **1초 이내 전환, 30초 SLO 충족**
- 장애 구간에서 요청 순번(짝·홀)별 지연이 같다 → 요청마다 재시도하는 것이 아니라 web-1이 분산에서 빠진 것으로 판단
- **복구 4.1초**: 앱 기동(약 1.5초)보다 늦게 다시 포함됨 → 가상 라우터 LB가 주기적으로 상태를 확인하는 것으로 추정 (내부는 볼 수 없음)
- 2회차도 같은 결과: 실패 0건, 1초 이내 전환, 복구 4.4초

### C. 장애 감지·제외 (`docker pause`, 응답 정지)

web-1 컨테이너를 180초 동안 동결했다(포트는 열려 있고 연결도 되지만 응답이 없는 상태).

| 구간 | 요청 | 실패 | 응답 분포 | 성공 지연 p50 / p95 (ms) |
|---|---:|---:|---|---|
| 기준 (31.5s) | 64 | 0 | web-1 32 / web-2 32 | 10.4 / 11.2 |
| 장애 (180.5s) | 362 | **180 (49.7%)** | web-1 1 / web-2 181 | 10.1 / 11.2 |
| 복구 후 (86.5s) | 174 | 0 | web-1 87 / web-2 87 | 10.5 / 11.2 |

- 실패 180건이 모두 **타임아웃(curl 28, 2초)**이고 모두 라운드로빈의 web-1 차례였다
- 30초 구간별 실패율이 처음부터 끝까지 **50.0%로 그대로** → LB가 web-1을 분산에서 **끝까지 빼지 않았다**
- web-2로 간 요청의 지연은 기준과 같았다 (정상 백엔드에는 영향 없음)
- 해석: 가상 라우터 LB는 연결 거부(stop)는 1초 안에 감지했지만, 연결은 되고 응답이 없는 장애(pause)는 감지하지 못했다 → 장애 판단이 연결 수준(L4)으로 보인다 (내부는 볼 수 없어 추정, 현상은 실측)
- 도구: [`scenarios/S1-failure/`](../../scenarios/S1-failure/) (첫 실행은 스크립트 버그로 장애 주입이 측정 구간 밖에서 일어나 무효 처리, 수정 후 재측정)

### C. 장애 감지·제외 (netdrop, 네트워크 무응답, 1회)

web-1에서 들어오는 TCP 80을 응답 없이 버렸다(`iptables -t raw -I PREROUTING -p tcp --dport 80 ... -j DROP`, 180초). CloudStack·Docker는 모르는 장애다.

- Docker 게시 포트는 `nat PREROUTING`에서 컨테이너로 DNAT되어 INPUT 체인을 지나지 않는다. 그래서 INPUT 규칙은 효과가 없고, DNAT보다 먼저 처리되는 raw PREROUTING에 넣었다 (web-1 규칙 구성으로 확인)

| 구간 | 요청 | 실패 | 응답 분포 | 성공 지연 p50 / p95 (ms) |
|---|---:|---:|---|---|
| 기준 (31.5s) | 64 | 0 | web-1 32 / web-2 32 | 8.8 / 9.8 |
| 장애 (182.0s) | 365 | **11 (3.0%)** | web-1 0 / web-2 354 | 8.9 / 10.0 |
| 복구 후 (85.0s) | 171 | 0 | web-1 83 / web-2 88 | 8.8 / 9.9 |

- 주입 직후부터 +10.3초까지 web-1 차례 11건이 모두 2초 타임아웃, 그 뒤로는 web-2만 응답 → **10.8초 제외, 30초 SLO 충족**. 규칙 삭제 후 3.4초에 다시 분산

### C. 장애 감지·제외 (VM 정지, 1회)

CloudStack API `stopVirtualMachine`(정상 종료)으로 web-1을 정지하고 약 180초 뒤 `startVirtualMachine`으로 시작했다 ([`tools/cs_vm_power.py`](../../tools/cs_vm_power.py)).

| 구간 | 요청 | 실패 | 응답 분포 | 성공 지연 p50 / p95 (ms) |
|---|---:|---:|---|---|
| 기준 (30.5s) | 62 | 0 | web-1 31 / web-2 31 | 8.6 / 9.7 |
| 장애 (192.0s) | 385 | **12 (3.1%)** | web-1 7 / web-2 366 | 8.9 / 10.0 |
| 복구 후 (76.0s) | 153 | 0 | web-1 30 / web-2 123 | 8.7 / 10.0 |

- 종료가 진행되는 동안은 web-1이 정상 응답(7건)했고, VM 네트워크가 사라진 뒤 web-1 차례 12건이 타임아웃 → **19.1초 제외**(stop 요청 기준 약 14.6초, 첫 실패 후 약 11초 = netdrop과 같은 형태)
- 재포함 47.1초 (start 호출 직전 기준): start 작업 4.5초 → 커널 부팅 시작까지 10.9초 → 컨테이너 시작(`--restart unless-stopped`)까지 20.9초 → LB 재포함 5.9초
- 재시작 후: `/healthz` 200, 사설 IP 그대로, LB 20회 10:10 교대, `terraform plan` **No changes** → API로 정지·시작해도 Terraform 상태와 어긋나지 않음

### C 종합: 장애 유형 4가지

| 장애 | LB가 보는 것 | 제외 | 실패 | 복구(재포함) |
|---|---|---:|---:|---:|
| `docker stop` (2회) | 연결 거부 | 1초 이내 | 0 / 0 | 4.1 / 4.4초 |
| netdrop | 연결 무응답 | 10.8초 | 11 | 3.4초 |
| VM 정지 | 무응답 (종료 중에는 정상) | 19.1초 | 12 | 47.1초 |
| `docker pause` | 연결 성공, 응답 없음 | **제외 안 됨** | 180 (50%) | 즉시 |

- 가상 라우터 LB는 **연결 수준**으로 백엔드를 뺀다: 연결이 안 되면(거부·무응답) 30초 안에 빠지고, 연결은 되는데 앱이 멈추면 빠지지 않는다 (내부는 볼 수 없어 추정, 현상은 실측)

### C-2. 가상 라우터 LB 헬스체크 정책

| 층 | 결과 |
|---|---|
| Terraform provider 0.5.x | 미지원 (스키마에 리소스·속성 없음) |
| CloudStack API | `createLBHealthCheckPolicy` 존재, 계정에서 호출 가능 |
| LB 제공자 (가상 라우터) | **거부**: `errorcode 430` — "Failed to create HealthCheck policy: Validation Failed (HealthCheck Policy is not supported by LB Provider ...)" |

- 요청 값: pingpath `/healthz`, 간격 5초, 응답 타임아웃 2초, 비정상 2회, 정상 2회 (모두 API 허용 범위 안)
- 정책은 저장되지 않았다 (`listLBHealthCheckPolicies` 0개). 그래서 정책을 건 상태의 pause 재측정은 생략했다
- provider 미지원 자원은 공식 규칙상 스크립트로 대체할 수 있지만, API 자체가 거부하므로 이 경로도 쓸 수 없다

### 결론: LB 방식

**2단 구성: 가상 라우터 LB → 각 web VM의 HAProxy(`/healthz` HTTP 체크) → 양쪽 앱**

- 가상 라우터 LB는 연결 수준 장애(stop·netdrop·VM 정지)는 30초 안에 빼지만, 응답 정지형 장애(pause)는 빼지 못하고(3분간 요청 50% 실패), HTTP 헬스체크를 설정할 방법이 없다(C-2)
- 2단 구성에서는 가상 라우터 LB가 HAProxy 프로세스·VM 장애를 맡고, HAProxy의 HTTP 체크가 앱 멈춤을 맡는다
- 처음 후보였던 keepalived VIP 구성은 쓰지 않는다. 결정 기준은 "netdrop이 30초 안에 제외되면 2단 구성"이었고 10.8초로 충족했다. 그래서 VIP 이동(IP 위조 방지, 보조 IP 등록) 검증이 필요 없어졌다
- 남은 검증: HAProxy 구성에서 pause형 장애가 30초 안에 제외되는지 (2단계에서 재측정)
- 한계: 가상 라우터는 단일(`RedundantRouter=false`)이고 외부 요청은 반드시 가상 라우터를 거친다. 가상 라우터 장애는 플랫폼 관리 영역이라 한계로 둔다

### D. web 1대 처리 성능 (1회)

loadgen → web-1 사설 IP 직접(LB 없음, keep-alive) `GET /seats`(약 46KB). k6 `constant-arrival-rate`, 단계마다 60초. 도구 [`tests/load/`](../../tests/load/).

| 목표 RPS | 실제 RPS | 실패 | p50 / p95 / p99 (ms) | dropped | web-1 CPU 평균 (최대) | web-1 송신 |
|---:|---:|---:|---|---:|---|---:|
| 25 | 25.0 | 0% | 5.4 / 6.3 / 6.5 | 0 | 14.1% (44.0) | 1.07 MB/s |
| 50 | 50.0 | 0% | 5.1 / 5.9 / 6.2 | 0 | 19.2% (54.5) | 2.13 MB/s |
| 100 | 100.0 | 0% | 4.3 / 5.5 / 5.8 | 0 | 26.2% (54.5) | 4.26 MB/s |
| 200 | 200.0 | 0% | 2.9 / 4.0 / 5.3 | 0 | 30.4% (67.0) | 8.53 MB/s |
| 300 | 300.0 | 0% | 2.1 / 3.0 / 4.8 | 0 | 28.3% (70.4) | 12.79 MB/s |
| 400 | 400.0 | 0% | 2.0 / 3.1 / 5.4 | 0 | 34.6% (80.8) | 17.06 MB/s |

- web 1대(1 vCPU, gunicorn worker 2)가 400 RPS를 실패 0건으로 처리했다. 포화점은 찾지 못했다
- **합성 부하라 참고값이다.** Spike `/seats`는 메모리 데이터이고 실제 앱은 Redis 조회가 붙는다. 앱 MVP 이후 실제 API로 다시 측정한다
- LB를 거치지 않은 측정이다 (LB는 요청마다 연결을 닫으므로 그대로 비교하지 않는다)

### E. 재구축 시간 (12-02, apply 1회·destroy 2회)

| 지표 | 값 |
|---|---:|
| destroy (11개) | 43.3초 / 41.6초 |
| apply 종료 (Terraform 명령) | 77.3초 |
| LB로 HTTP 최초 성공 (web-2) | 160.5초 |
| 모든 백엔드 준비 (web-1) | 371.8초 |

VM 안 구간 (`/var/lib/spike-timestamps`, 초):

| 구간 | web-1 | web-2 | loadgen |
|---|---:|---:|---:|
| cloud-init 시작 → runcmd 시작 | 9.4 | 9.6 | 13.4 |
| egress 대기 | 0.1 | 0.1 | 0.1 |
| apt 설치 | **264.5** | 59.6 | 39.9 |
| docker build | 26.8 | 25.9 | – |
| 컨테이너 시작 → `/healthz` 성공 | 1.3 | 1.4 | – |
| k6 설치 | – | – | 1.9 |
| **합계** | **302.8** | **97.2** | **55.3** |

- web-1이 211초 늦은 것은 거의 전부 apt 패키지 다운로드(74.7 MB) 때문이다: web-1 3분 40초(339 kB/s), web-2 10초(7.9 MB/s). apt 재시도는 없었다
- 같은 미러 이름이 DNS 라운드로빈으로 서버 그룹 2개에 연결되는데, 한쪽이 두 VM 모두에서 느렸다. web-1이 배포 때 느린 쪽에 붙은 것으로 판단한다(속도가 일치함. 당시 연결 IP는 로그에 없어 추정)
- 의미: 재구축 시간의 대부분이 외부 다운로드라서, **우리 코드가 아니라 외부 미러가 재구축 시간을 흔든다**

### apt 미러 속도 비교 (1회)

web-1에서 같은 deb 파일(35.6 MB)을 3라운드(순서 바꿈) 받고 SHA512로 확인했다.

| 대상 | 시간 (3회) | 속도 |
|---|---|---|
| **국내 미러 A (카카오)** | **0.53 ~ 0.55초** | **65 ~ 67 MB/s** |
| 국내 미러 B (KAIST) | 0.70 ~ 1.25초 | 28 ~ 51 MB/s |
| 현재 미러, 빠른 그룹 | 4.3 ~ 5.0초 | 7.2 ~ 8.2 MB/s |
| 현재 미러, 느린 그룹 | 52초, 2회는 90초 상한 초과 | 0.27 ~ 0.68 MB/s |

- 카카오 미러가 가장 빠르고 고르다. apt 다운로드가 1~2초로 줄어도 설치(dpkg) 약 35~40초는 남으므로, 효과는 평균 단축보다 **편차 제거**가 크다 (web 1대 준비 약 85초 안팎으로 예상, 미검증)

### 배포 시간 (cloud-init 구간, 12-01 배포)

정상 전체 apply(11개 생성): `time terraform apply spike.tfplan` real **1m12.747s** (Terraform 명령 기준).
VM 안의 준비 과정은 `/var/lib/spike-timestamps`로 구간별로 측정했다.

| 구간 (초) | web-1 | web-2 | loadgen |
|---|---:|---:|---:|
| cloud-init 시작 → runcmd 시작 | 7.8 | 6.6 | 6.9 |
| egress 대기 | 0.1 | 0.1 | 0.1 |
| apt 설치 | 61.3 | 57.1 | 41.9 |
| docker build | 27.7 | 25.6 | – |
| 컨테이너 시작 → `/healthz` 성공 | 1.4 | 1.5 | – |
| k6 설치 | – | – | 1.9 |
| **합계** | **99.0** | **91.4** | **50.8** |

- 가장 긴 구간은 apt 설치(약 1분), 그다음 docker build(약 26~28초)
- apply 후 `terraform plan` 결과 **No changes** (코드와 배포 일치)
- 할당량: 배포 중 VM 사용량 3 = web 2 + loadgen 1 → **가상 라우터는 VM 할당량에 포함되지 않음**. 공용 IP는 Spike에서 3개 사용 (Source NAT 1 + SSH용 1 + LB용 1)
- 시간 단축 후보: 미리 빌드한 이미지 사용, 필요한 패키지를 넣은 템플릿 사용, apt 미러 고정 (→ 2단계 반영 사항)

## 2단계 반영 사항

1. **앱 이미지를 GHCR에서 pull**: public 이미지, 태그 고정. CI에서 빌드 → Trivy → push. VM 부팅 중 docker build(약 26초)와 PyPI 다운로드를 없앤다
2. **`apt_mirror` 변수, 기본값 카카오**: 현재 미러와 E를 각각 3회 이상 측정해 apt 구간 분포로 비교한다. 같은 코드에서 변수로 바꿔 개선 전후를 측정한다
3. **LB 2단 구성**: 가상 라우터 LB → 각 web의 HAProxy(`/healthz` 체크) → 양쪽 앱. HAProxy 구성에서 `docker pause`를 다시 측정해 30초 안에 제외되는지 확인한다

## 발견한 문제와 조치

| 문제 | 원인 | 조치 |
|---|---|---|
| 1차 apply에서 egress 규칙 일부(tcp 80/443) 생성 실패 (errorcode 530) | egress가 VM(가상 라우터 생성)보다 먼저 만들어짐. 동시 요청(`parallelism = 2`)도 원인 후보 (미확정) | egress에 `depends_on`(VM 이후) 추가, cloud-init에 외부 HTTPS 접속 대기 단계(최대 10분) 추가, destroy 후 재생성 |
| VPN에서 SSH·HTTP 접속 타임아웃 | VPN 클라이언트(10.8.0.x)가 OpenVPN 서버에서 단일 주소(10.0.0.x)로 SNAT됨. 방화벽은 10.8.0.0/24만 허용 | SSH·HTTP 방화벽 출발지를 SNAT 주소(/32)로 변경 |
| plan마다 egress 규칙 재생성 (영구 drift) | egress `cidr_list`는 출발지 CIDR인데 `0.0.0.0/0`으로 적어 CloudStack이 네트워크 CIDR로 저장 | `cidr_list = [var.network_cidr]`로 수정 (동작 동일) |
| plan 실패 출력에 API 키 노출 | provider가 오류 메시지에 요청 URL(apiKey 포함)을 출력 | 키 재발급, 출력 가림 처리, `api_url` 형식 검사, 작업 규칙 추가 |

## 작업 환경에서 생긴 문제와 조치 (재현을 위한 기록)

| 문제 | 원인 | 조치 |
|---|---|---|
| 사람이 직접 실행한 destroy가 전부 실패하고, 실패 출력에 API 키가 찍힘 | WSL DNS가 API 호스트의 IPv6(AAAA) 조회에서 약 10초 지연 후 실패 → provider가 `i/o timeout`. provider는 실패 시 요청 URL(키 포함)을 출력 | 키 재발급. [`tools/tf-safe.sh`](../../tools/tf-safe.sh)(출력 가림, 저장된 plan만 apply, DNS 사전 점검) 사용. [`tools/wsl-pin-api-host.sh`](../../tools/wsl-pin-api-host.sh)로 WSL에서 API 호스트를 IPv4로 고정 → plan 1.7초, DNS 지연 0 |
| netdrop 장애 주입 계획(INPUT 체인 규칙)이 효과 없는 방식이었음 | Docker 게시 포트는 DNAT되어 INPUT을 지나지 않음 | 실행 전 web의 규칙 구성을 확인해 raw PREROUTING으로 변경 |
| 장애 실험 첫 실행이 무효 | 실험 스크립트 버그(백그라운드 ssh가 돌아오지 않아 장애가 측정 구간 밖에서 주입됨) | 수정 후 재측정. 주입 직전 probe 동작 확인, 빈 구간이 있으면 "측정 무효"로 판정 |

## 한계

- SNAT 주소는 VPN 사용자 전체가 공유한다. 방화벽으로는 "VPN을 거쳐 온 접속"까지만 구분되고, 개인 단위 통제는 SSH 공개키 인증(비밀번호 로그인 끔)이 담당한다
- 가상 라우터 내부 상태는 볼 수 없다(`listRouters` 권한 없음). LB 판단은 클라이언트 측 측정으로만 한다
- docker.io는 Ubuntu 저장소 버전이라 재설치하면 버전이 바뀔 수 있다
- 측정은 대부분 1회(`docker stop`·destroy만 2회)다. 값은 그 1회의 결과이고 분포나 최악값이 아니다. 특히 E는 외부 미러에 따라 크게 흔들리므로 2단계에서 반복 측정한다
- D는 합성 API·LB 없는 직접 측정이라 실제 서비스 처리량으로 옮기지 않는다
