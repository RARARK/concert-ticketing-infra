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

## 결과

| ID | 항목 | 결과 |
|---|---|---|
| A | fmt·validate·Checkov | fmt·validate 통과. Checkov는 CI 실행 후 기재 |
| B | LB 분산 | **통과** — 100/100 성공, web-1 50 / web-2 50 완전 교대 |
| C | 장애 감지·제외 | `docker stop`: **실패 0건, 1초 이내 전환, 복구 4.1초** → 30초 SLO 충족. `docker pause`(응답 정지)는 미측정 |
| C-2 | LB 헬스체크 지원 | provider 0.5.0: **미지원**(스키마에 리소스·속성 없음). CloudStack API: `createLBHealthCheckPolicy` 호출 가능. 실제 동작 여부는 C 결과 후 결정 |
| D | web 1대 처리 성능 | 미측정 |
| E | 삭제 후 재생성 시간 | 미측정 (참고: 정상 전체 apply 1m12.747s) |

### B. 가상 라우터 LB 분산

- Windows(VPN)에서 LB 공용 IP로 `curl.exe` 100회 순차 요청: HTTP 200 100/100, web-1 50 / web-2 50, 연속 99쌍 모두 응답 서버가 바뀜(라운드로빈)
- 지연(VPN 포함): median 29.0ms, p95 46.1ms, max 76.8ms
- LB 응답에 `connection: close`가 붙어 **요청마다 TCP 연결이 새로 만들어짐**. web에 직접 요청하면 keep-alive 유지 → LB 경유 측정과 web 직접 측정은 그대로 비교하지 않는다
- Hairpin: 같은 네트워크의 loadgen → LB 공용 IP 10/10 성공 → 장애 실험(C)은 loadgen에서 수행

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
- 주의: `docker stop`은 연결이 즉시 거부되는 장애다. 응답이 멈추는 장애(`docker pause`)는 별도로 측정한다
- 도구: [`scenarios/S1-failure/`](../../scenarios/S1-failure/) (첫 실행은 스크립트 버그로 장애 주입이 측정 구간 밖에서 일어나 무효 처리, 수정 후 재측정)

### 배포 시간 (cloud-init 구간)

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
- 시간 단축 후보: 미리 빌드한 이미지 사용, 필요한 패키지를 넣은 템플릿 사용

## 발견한 문제와 조치

| 문제 | 원인 | 조치 |
|---|---|---|
| 1차 apply에서 egress 규칙 일부(tcp 80/443) 생성 실패 (errorcode 530) | egress가 VM(가상 라우터 생성)보다 먼저 만들어짐. 동시 요청(`parallelism = 2`)도 원인 후보 (미확정) | egress에 `depends_on`(VM 이후) 추가, cloud-init에 외부 HTTPS 접속 대기 단계(최대 10분) 추가, destroy 후 재생성 |
| VPN에서 SSH·HTTP 접속 타임아웃 | VPN 클라이언트(10.8.0.x)가 OpenVPN 서버에서 단일 주소(10.0.0.x)로 SNAT됨. 방화벽은 10.8.0.0/24만 허용 | SSH·HTTP 방화벽 출발지를 SNAT 주소(/32)로 변경 |
| plan마다 egress 규칙 재생성 (영구 drift) | egress `cidr_list`는 출발지 CIDR인데 `0.0.0.0/0`으로 적어 CloudStack이 네트워크 CIDR로 저장 | `cidr_list = [var.network_cidr]`로 수정 (동작 동일) |
| plan 실패 출력에 API 키 노출 | provider가 오류 메시지에 요청 URL(apiKey 포함)을 출력 | 키 재발급, 출력 가림 처리, `api_url` 형식 검사, 작업 규칙 추가 |

## 한계

- SNAT 주소는 VPN 사용자 전체가 공유한다. 방화벽으로는 "VPN을 거쳐 온 접속"까지만 구분되고, 개인 단위 통제는 SSH 공개키 인증(비밀번호 로그인 끔)이 담당한다
- 가상 라우터 내부 상태는 볼 수 없다(`listRouters` 권한 없음). LB 판단은 클라이언트 측 측정으로만 한다
- docker.io는 Ubuntu 저장소 버전이라 재설치하면 버전이 바뀔 수 있다
