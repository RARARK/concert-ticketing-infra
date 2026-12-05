"""Grafana 대시보드 JSON 생성기 (4단계 지시서 3-1). 출력: config/grafana/dashboards/concert-s2.json

사용: python config/grafana/build_dashboard.py   (생성된 JSON도 커밋한다. 손으로 고치지 말고 이 파일을 고친다)
데이터 소스는 datasource.yml의 uid "prometheus". 지표 이름·라벨은 2026-12-03 e2-2 배포의 Prometheus에서 확인한 값이다
(route 라벨은 라우트 템플릿, HAProxy proxy는 fe_http·be_app, 노드는 instance_name 라벨).
SLO 기준선(기획서): 좌석 조회 p95 300ms, 선점 p95 500ms·p99 1s, 에러율 0.1%.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

OUT = Path(__file__).parent / "dashboards" / "concert-s2.json"
DS = {"type": "prometheus", "uid": "prometheus"}
RI = "$__rate_interval"
# 측정 대상 API만 (수집·헬스체크·버전 확인 제외)
API = 'route!~"/metrics|/healthz|/api/version"'

_id = 0


def _next_id() -> int:
    global _id
    _id += 1
    return _id


def row(title: str, y: int) -> dict:
    return {"type": "row", "title": title, "id": _next_id(), "collapsed": False,
            "gridPos": {"h": 1, "w": 24, "x": 0, "y": y}, "panels": []}


def ts(title: str, targets: list[tuple[str, str]], x: int, y: int, w: int = 8, h: int = 8,
       unit: str = "short", lines: list[tuple[float, str]] | None = None, desc: str = "",
       stack: bool = False, max_: float | None = None, soft_max: float | None = None) -> dict:
    """시계열 패널. lines = [(값, 색)]: SLO 기준선을 점선으로 그린다."""
    defaults: dict = {"unit": unit, "custom": {"lineWidth": 1, "fillOpacity": 10 if stack else 0,
                                                "showPoints": "never",
                                                "stacking": {"mode": "normal" if stack else "none"}}}
    if max_ is not None:
        defaults["max"] = max_
    if soft_max is not None:
        # 값이 모두 0이면 Grafana가 축을 0~100(percentunit이면 10000%)으로 잡는다 → 작은 상한을 주되 넘으면 늘어나게
        defaults["custom"]["axisSoftMin"] = 0
        defaults["custom"]["axisSoftMax"] = soft_max
    if lines:
        defaults["thresholds"] = {"mode": "absolute", "steps": [{"color": "transparent", "value": None}]
                                  + [{"color": c, "value": v} for v, c in lines]}
        defaults["custom"]["thresholdsStyle"] = {"mode": "dashed"}
    return {
        "type": "timeseries", "title": title, "description": desc, "id": _next_id(), "datasource": DS,
        "gridPos": {"h": h, "w": w, "x": x, "y": y},
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {"legend": {"displayMode": "table", "placement": "bottom", "calcs": ["mean", "max"]},
                    "tooltip": {"mode": "multi", "sort": "desc"}},
        "targets": [{"refId": chr(65 + i), "datasource": DS, "expr": e, "legendFormat": lf, "range": True}
                    for i, (e, lf) in enumerate(targets)],
    }


def stat(title: str, expr: str, x: int, y: int, w: int = 4, h: int = 4, unit: str = "short",
         red_at: float | None = None, desc: str = "") -> dict:
    steps = [{"color": "green", "value": None}]
    if red_at is not None:
        steps.append({"color": "red", "value": red_at})
    return {
        "type": "stat", "title": title, "description": desc, "id": _next_id(), "datasource": DS,
        "gridPos": {"h": h, "w": w, "x": x, "y": y},
        "fieldConfig": {"defaults": {"unit": unit, "thresholds": {"mode": "absolute", "steps": steps}},
                        "overrides": []},
        "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                    "colorMode": "value", "graphMode": "none", "textMode": "value"},
        "targets": [{"refId": "A", "datasource": DS, "expr": expr, "instant": True, "range": False}],
    }


def p(q: float, route_re: str) -> str:
    return (f"histogram_quantile({q}, sum by (le, route) "
            f"(rate(ticketing_http_request_duration_seconds_bucket{{{API},route=~\"{route_re}\"}}[{RI}])))")


def build() -> dict:
    panels: list[dict] = []
    y = 0

    # 1. SLO 요약: 선택한 시간 범위 전체 값 (캡처할 때 범위를 테스트 구간으로 고정)
    panels.append(row("SLO 요약 (선택한 시간 범위 전체)", y)); y += 1
    rng = "$__range"
    panels += [
        stat("에러율 (5xx)", f"(sum(increase(ticketing_http_requests_total{{{API},status=~\"5..\"}}[{rng}])) or vector(0)) "
             f"/ sum(increase(ticketing_http_requests_total{{{API}}}[{rng}]))", 0, y,
             unit="percentunit", red_at=0.001, desc="SLO 0.1% 이하. 앱이 센 값 (HAProxy·LB 단계 오류는 아래 HAProxy 패널)"),
        stat("좌석 조회 p95", f"histogram_quantile(0.95, sum by (le) (increase(ticketing_http_request_duration_seconds_bucket"
             f"{{route=\"/api/concerts/{{concert_id}}/seats\"}}[{rng}])))", 4, y, unit="s", red_at=0.3,
             desc="SLO 300ms. 버킷 경계(0.2·0.3·0.5s) 사이는 보간값"),
        stat("선점 p95", f"histogram_quantile(0.95, sum by (le) (increase(ticketing_http_request_duration_seconds_bucket"
             f"{{route=\"/api/holds\",method=\"POST\"}}[{rng}])))", 8, y, unit="s", red_at=0.5, desc="SLO 500ms"),
        stat("선점 p99", f"histogram_quantile(0.99, sum by (le) (increase(ticketing_http_request_duration_seconds_bucket"
             f"{{route=\"/api/holds\",method=\"POST\"}}[{rng}])))", 12, y, unit="s", red_at=1.0, desc="SLO 1s"),
        stat("예매 유니크 위반", f"sum(increase(ticketing_booking_unique_violations_total[{rng}])) or vector(0)", 16, y,
             red_at=1, desc="결제 단계에서 DB 유니크 제약이 막은 수 (LOCK_MODE=none의 중복 선점 결과). 중복 예매 자체는 0이어야 한다"),
        stat("의존성 오류 (503)", f"sum(increase(ticketing_dependency_errors_total[{rng}])) or vector(0)", 20, y, red_at=1,
             desc="Redis·DB 오류 또는 DB 풀 대기 초과. 종류는 앱 로그 dependency_error"),
    ]
    y += 4

    # 2. 앱
    panels.append(row("앱 (web별 /metrics 합계)", y)); y += 1
    panels += [
        ts("요청 수 (API별, req/s)", [(f"sum by (route) (rate(ticketing_http_requests_total{{{API}}}[{RI}]))", "{{route}}")],
           0, y, stack=True, unit="reqps"),
        ts("응답 코드 (req/s)", [(f"sum by (status) (rate(ticketing_http_requests_total{{{API}}}[{RI}]))", "{{status}}")],
           8, y, stack=True, unit="reqps", desc="409(선점 충돌)·402(결제 실패)는 정상 흐름. 5xx만 에러율"),
        ts("에러율 (5xx 비율)", [(f"(sum(rate(ticketing_http_requests_total{{{API},status=~\"5..\"}}[{RI}])) or vector(0)) "
                               f"/ sum(rate(ticketing_http_requests_total{{{API}}}[{RI}]))", "5xx 비율")],
           16, y, unit="percentunit", lines=[(0.001, "red")], soft_max=0.01, desc="점선: SLO 0.1%"),
    ]
    y += 8
    panels += [
        ts("p95 응답 시간 (API별)", [(p(0.95, ".*"), "{{route}}")], 0, y, w=12, unit="s",
           lines=[(0.3, "orange"), (0.5, "red")], desc="점선: 좌석 조회 300ms, 선점 500ms. 앱 안에서 잰 값 (gunicorn 대기 제외)"),
        ts("p99 응답 시간 (API별)", [(p(0.99, ".*"), "{{route}}")], 12, y, w=12, unit="s",
           lines=[(1.0, "red")], desc="점선: 선점 p99 1s"),
    ]
    y += 8
    panels += [
        ts("선점 결과 (/s)", [(f"sum by (lock_mode, result) (rate(ticketing_holds_total[{RI}]))", "{{lock_mode}} {{result}}")],
           0, y, w=6, stack=True),
        ts("결제 결과 (/s)", [(f"sum by (lock_mode, result) (rate(ticketing_payments_total[{RI}]))", "{{lock_mode}} {{result}}")],
           6, y, w=6, stack=True, desc="seat_taken = 유니크 위반 409"),
        ts("좌석 응답 200/304 (/s)", [(f"sum by (result) (rate(ticketing_seats_responses_total[{RI}]))", "{{result}}"),
                                    (f"sum by (result) (rate(ticketing_seats_cache_total[{RI}]))", "cache {{result}}")],
           12, y, w=6, desc="cache 계열은 CACHE_ENABLED=true일 때만"),
        ts("의존성 오류 (/s)", [(f"sum by (instance_name, dependency) (rate(ticketing_dependency_errors_total[{RI}]))",
                                "{{instance_name}} {{dependency}}")], 18, y, w=6, soft_max=5),
    ]
    y += 8

    # 2-1. 대기열 (5단계 지시서 3-4·4절, QUEUE_ENABLED=true일 때만 값이 있다). 지표 이름은 앱 세션 계획(2026-12-03) 기준,
    # 앱 구현 뒤 Prometheus에서 확인한다. 대기·입장 인원은 Redis 전체 값이라 web마다 같은 값을 보고한다 → sum이 아니라 max
    panels.append(row("대기열 (QUEUE_ENABLED=true일 때)", y)); y += 1
    panels += [
        ts("대기·입장 인원", [("max(ticketing_queue_waiting)", "대기"), ("max(ticketing_queue_active)", "입장")],
           0, y, w=6, lines=[(200, "red")], desc="점선: 동시 입장 상한 200 (QUEUE_CAPACITY). web마다 같은 값이라 max. 줄 서기·상태 확인 때만 갱신되므로 아무도 확인하지 않으면 마지막 값이 남는다"),
        ts("입장 속도 (/s)", [(f"sum(rate(ticketing_queue_admitted_total[{RI}]))", "입장")],
           6, y, w=6, lines=[(10, "red")], soft_max=12, desc="점선: 입장 속도 상한 초당 10명 (QUEUE_RATE_PER_SEC)"),
        ts("대기 시간 (줄 섬 → 입장)", [
            (f"histogram_quantile(0.5, sum by (le) (rate(ticketing_queue_wait_seconds_bucket[{RI}])))", "p50"),
            (f"histogram_quantile(0.95, sum by (le) (rate(ticketing_queue_wait_seconds_bucket[{RI}])))", "p95")],
           12, y, w=6, unit="s", desc="목표값 없음, 보고용 (지시서 4절 ②). 최종 값은 k6 QREC 집계(s2_queue.py)가 기준"),
        ts("미입장 거절 403 (/s)", [(f"sum by (route) (rate(ticketing_queue_not_admitted_total[{RI}]))", "{{route}}")],
           18, y, w=6, soft_max=5, desc="not_admitted: 업무 응답(오류 아님). 에러율 패널에는 5xx만 들어감"),
    ]
    y += 8
    panels += [
        ts("대기열 API p95 (enter·status)", [(p(0.95, ".*/queue/.*"), "{{route}}")], 0, y, w=12, unit="s",
           lines=[(0.3, "red")], desc="점선 300ms: 대기 상태 확인 SLO (지시서 4절 ①, 좌석 조회 p95와 따로 판정)"),
        ts("대기열 API 응답 코드 (/s)",
           [(f"sum by (route, status) (rate(ticketing_http_requests_total{{route=~\".*/queue/.*\"}}[{RI}]))",
             "{{route}} {{status}}")], 12, y, w=12, stack=True,
           desc="503 = Redis 장애 fail-closed (결정 8). 위 SLO 요약의 에러율(5xx)에 포함된다"),
    ]
    y += 8

    # 3. HAProxy (web별)
    panels.append(row("HAProxy (web별, be_app = local 앱 + backup 다른 web 앱)", y)); y += 1
    panels += [
        ts("수신 요청 (fe_http, req/s)", [(f"sum by (instance_name) (rate(haproxy_frontend_http_requests_total{{proxy=\"fe_http\"}}[{RI}]))",
                                          "{{instance_name}}")], 0, y, w=6, unit="reqps",
           desc="가상 라우터 LB가 web에 나눠 준 양. k6 송신 RPS와 합계 비교 (LB 손실 추정)"),
        ts("be_app 응답 코드 (/s)", [(f"sum by (instance_name, code) (rate(haproxy_backend_http_responses_total{{proxy=\"be_app\"}}[{RI}]))",
                                     "{{instance_name}} {{code}}")], 6, y, w=6),
        ts("서버 상태 (1 = UP)", [("haproxy_server_status{proxy=\"be_app\",state=\"UP\"}", "{{instance_name}} {{server}}")],
           12, y, w=6, max_=1),
        ts("현재 세션·큐 (be_app)", [("sum by (instance_name, server) (haproxy_server_current_sessions{proxy=\"be_app\"})",
                                     "{{instance_name}} {{server}} 세션"),
                                    ("sum by (instance_name) (haproxy_backend_current_queue{proxy=\"be_app\"})",
                                     "{{instance_name}} 큐")], 18, y, w=6,
           desc="큐가 쌓이면 앱 worker 포화"),
    ]
    y += 8
    # keepalive 경계 진단 (2026-12-03 결정): 앱(gunicorn keepalive 2초)이 닫는 연결을 HAProxy가 재사용하면
    # retry-on을 쓰지 않으므로 502로 실패한다. L1에서 이 값이 0인지 먼저 본다
    panels += [
        ts("be_app 응답·연결 오류, 재시도 (1분 증가량)",
           [("sum by (instance_name, server) (increase(haproxy_server_response_errors_total{proxy=\"be_app\"}[1m]))",
             "{{instance_name}} {{server}} 응답 오류"),
            ("sum by (instance_name, server) (increase(haproxy_server_connection_errors_total{proxy=\"be_app\"}[1m]))",
             "{{instance_name}} {{server}} 연결 오류"),
            ("sum by (instance_name, server) (increase(haproxy_server_retry_warnings_total{proxy=\"be_app\"}[1m]))",
             "{{instance_name}} {{server}} 재시도")],
           0, y, w=12, lines=[(1, "red")], soft_max=5,
           desc="0이어야 한다. 응답 오류가 오르면 앱 keepalive(2초)와 HAProxy 연결 재사용 경계를 먼저 의심 (지시서 8절 결정 9)"),
        ts("be_app 5xx (HAProxy가 만든 것 포함, /s)",
           [(f"sum by (instance_name, code) (rate(haproxy_backend_http_responses_total{{proxy=\"be_app\",code=\"5xx\"}}[{RI}]))",
             "{{instance_name}} {{code}}"),
            (f"sum by (instance_name) (rate(ticketing_http_requests_total{{{API},status=~\"5..\"}}[{RI}]))",
             "{{instance_name}} 앱이 센 5xx")],
           12, y, w=12, unit="reqps", soft_max=5,
           desc="HAProxy 5xx − 앱 5xx = HAProxy가 만든 502·503·504 (연결 끊김·timeout server 3초)"),
    ]
    y += 8

    # 4. 가용성 (5B 지시서 7절): redis_exporter·postgres_exporter(monitoring VM, instance_name = 대상 VM), 백업은 db-2
    # node_exporter textfile. 지표 이름은 2026-12-05 로컬(redis 7.0 복제 1쌍, postgres 16)에서 exporter를 긁어 확인
    panels.append(row("가용성 (Redis 복제·Sentinel 대상, PostgreSQL 복제, 백업)", y)); y += 1
    panels += [
        ts("Redis 역할 (1 = master)", [("max by (instance_name) (redis_instance_info{role=\"master\"} or redis_instance_info{exported_role=\"master\"}) "
                                         "or 0 * max by (instance_name) (redis_up)", "{{instance_name}}")],
           0, y, w=6, max_=1,
           desc="페일오버 때 redis-1 → 0, redis-2 → 1로 바뀐다. 둘 다 1인 구간 = 옛 마스터가 아직 강등 전. 클라우드에서는 Prometheus 대상 라벨 role=redis와 겹쳐 exporter 라벨이 exported_role로 바뀐다 (로컬은 role)"),
        ts("Redis 연결 클라이언트", [("redis_connected_clients", "{{instance_name}}")], 6, y, w=6,
           lines=[(256, "red")], soft_max=300,
           desc="점선 256 = 앱 풀 한도(web 2 × worker 2 × 64). 페일오버 뒤 재연결이 몰릴 때 본다 (5B 4-3, 결과 2-2)"),
        ts("Redis 복제: 오프셋 차이(bytes)·lag(초)",
           [("max by (instance_name) (redis_master_repl_offset) - on (instance_name) "
             "max by (instance_name) (redis_connected_slave_offset_bytes)", "{{instance_name}} → 복제본 오프셋 차이"),
            ("max by (instance_name) (redis_connected_slave_lag_seconds)", "{{instance_name}} 복제본 lag(초)")],
           12, y, w=6, soft_max=5,
           desc="마스터 기준. 페일오버 RPO = 이 차이만큼의 쓰기 (5B 4-4)"),
        ts("Redis exporter up · 복제 링크", [("redis_up", "{{instance_name}} up"),
                                            ("max by (instance_name) (redis_master_link_up)", "{{instance_name}} 링크(복제본)")],
           18, y, w=6, max_=1),
    ]
    y += 8
    panels += [
        ts("PostgreSQL 역할 (1 = 복제본)", [("pg_replication_is_replica", "{{instance_name}}"),
                                         ("pg_up", "{{instance_name}} up")], 0, y, w=6, max_=1,
           desc="승격하면 db-2가 0으로 바뀐다"),
        ts("PostgreSQL 복제 지연 (초)", [("pg_replication_lag_seconds", "{{instance_name}}")], 6, y, w=6,
           unit="s", lines=[(60, "red")], soft_max=5,
           desc="복제본 기준 (마지막 재생 이후 시간, 프라이머리에 쓰기가 없으면 0). 점선 60초 = RPO '복제본 승격 1분 이내'"),
        ts("PostgreSQL 연결 (ticketing DB)", [("sum by (instance_name) (pg_stat_database_numbackends{datname=\"ticketing\"})",
                                             "{{instance_name}}")], 12, y, w=6,
           lines=[(100, "red")], desc="점선 100 = max_connections 기본값"),
        ts("백업: 마지막 성공 이후 (분)", [("(time() - concert_backup_last_success_timestamp_seconds) / 60", "{{instance_name}}"),
                                       ("concert_backup_last_status", "{{instance_name}} 마지막 결과(1 성공)")],
           18, y, w=6, lines=[(10, "orange"), (20, "red")], soft_max=15,
           desc="db-2 cron 10분 주기. 20분을 넘으면 백업 두 번을 놓친 것 (RPO '백업 복원 10분 이내')"),
    ]
    y += 8

    # 5. 노드
    panels.append(row("노드 (web·redis·db·monitoring·loadgen)", y)); y += 1
    nodes = 'job="node"'
    panels += [
        ts("CPU 사용률", [(f"100 * (1 - avg by (instance_name) (rate(node_cpu_seconds_total{{{nodes},mode=\"idle\"}}[{RI}])))",
                          "{{instance_name}}")], 0, y, w=8, unit="percent", max_=100,
           lines=[(80, "red")], desc="점선 80%: loadgen이 넘으면 부하 생성기 한계 (지시서 3-2)"),
        ts("메모리 사용률", [(f"100 * (1 - node_memory_MemAvailable_bytes{{{nodes}}} / node_memory_MemTotal_bytes{{{nodes}}})",
                            "{{instance_name}}")], 8, y, w=8, unit="percent", max_=100),
        ts("네트워크 (수신 +, 송신 -)",
           [(f"sum by (instance_name) (rate(node_network_receive_bytes_total{{{nodes},device!~\"lo|docker.*|veth.*|br-.*\"}}[{RI}]))",
             "{{instance_name}} 수신"),
            (f"-sum by (instance_name) (rate(node_network_transmit_bytes_total{{{nodes},device!~\"lo|docker.*|veth.*|br-.*\"}}[{RI}]))",
             "{{instance_name}} 송신")], 16, y, w=8, unit="Bps"),
    ]
    y += 8

    # 내용 해시: grafana-dashboards.sh가 VM의 대시보드가 이 내용으로 바뀌었는지 확인하는 데 쓴다 (패널 수만으로는 못 가림)
    build = hashlib.sha256(json.dumps(panels, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
    return {
        "uid": "concert-s2",
        "title": "콘서트 티켓팅 — S2 측정",
        "description": f"4단계 개선 전·후 측정용 (config/grafana/build_dashboard.py로 생성, build {build})",
        "tags": ["concert", "s2"],
        "timezone": "browser",
        "editable": True,
        "refresh": "5s",
        "time": {"from": "now-30m", "to": "now"},
        "schemaVersion": 39,
        "version": 1,
        "panels": panels,
        "templating": {"list": []},
        "annotations": {"list": []},
    }


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    d = build()
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{OUT} 패널 {sum(1 for x in d['panels'] if x['type'] != 'row')}개")
