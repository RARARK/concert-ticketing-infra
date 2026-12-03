"""Prometheus 지표 (지시서 3-6).

gunicorn worker가 여러 개라 기본 레지스트리를 쓰면 수집 요청마다 다른 worker의 숫자가 나온다.
`PROMETHEUS_MULTIPROC_DIR`가 있으면 다중 프로세스 모드로 모든 worker 값을 합쳐 내보낸다
(이미지에서 /tmp 아래로 지정: 읽기 전용 루트에서 /tmp만 tmpfs). 디렉터리 정리는 gunicorn.conf.py가 한다.
"""

from __future__ import annotations

import os

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest

REQUESTS = Counter(
    "ticketing_http_requests_total",
    "HTTP 요청 수 (경로는 라우트 템플릿)",
    ["method", "route", "status"],
)
LATENCY = Histogram(
    "ticketing_http_request_duration_seconds",
    "HTTP 요청 처리 시간 (앱 안에서 잰 값, gunicorn 대기 시간 제외)",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0, 2.5, 3.0, 5.0),
)
DEPENDENCY_ERRORS = Counter(
    "ticketing_dependency_errors_total",
    "Redis·DB 오류로 503을 돌려준 수",
    ["dependency"],
)
SEATS_RESPONSES = Counter(
    "ticketing_seats_responses_total",
    "좌석 상태 응답 (200 본문 / 304 변경 없음)",
    ["result"],
)


SEATS_CACHE = Counter(
    "ticketing_seats_cache_total",
    "좌석 상태 스냅샷 조회 (hit / miss: 다시 계산 / coalesced: 같은 worker의 계산 결과를 기다림). CACHE_ENABLED=true일 때만",
    ["result"],
)

# 선점·결제 카운터 (지시서 3-4·3-6). S2 "개선 전" 측정 대상: 중복 선점(선점 성공 수)과 결제 단계 유니크 위반
HOLDS = Counter(
    "ticketing_holds_total",
    "선점 시도 결과 (success / conflict_held: 이미 선점 / conflict_sold: 이미 예매)",
    ["lock_mode", "result"],
)
PAYMENTS = Counter(
    "ticketing_payments_total",
    "결제 결과 (success / already_booked: 같은 hold_id 재시도 / payment_failed: 402 / hold_expired / "
    "seat_taken: 유니크 위반 409 / deadline: 기한 초과 503)",
    ["lock_mode", "result"],
)
BOOKING_UNIQUE_VIOLATIONS = Counter(
    "ticketing_booking_unique_violations_total",
    "예매 확정 INSERT가 (concert_id, seat_id) 유니크 제약에 걸린 수 (다른 사람이 먼저 확정)",
    ["lock_mode"],
)


def render() -> tuple[bytes, str]:
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess

        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(), CONTENT_TYPE_LATEST
