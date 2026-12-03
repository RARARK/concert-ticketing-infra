"""클라이언트 IP 해석 (1-1절 D4, 인프라 결정 I).

경로: 사용자 → 가상 라우터(XFF에 원래 출발지를 넣음) → HAProxy(`option forwardfor`, XFF 헤더 줄을 하나 더 추가)
→ 앱. HAProxy는 기존 줄에 덧붙이지 않고 새 줄을 추가하므로 **모든 XFF 줄을 순서대로 합친 뒤** 오른쪽부터 읽는다.

- 직접 연결한 상대(peer)가 신뢰 목록에 없으면 XFF를 무시하고 peer를 쓴다
- 오른쪽부터 읽으며 신뢰 목록에 없는 첫 주소가 원래 출발지다 (클라이언트가 위조한 왼쪽 값은 닿지 않음)
- gunicorn/uvicorn의 프록시 헤더 자동 처리는 꺼 둔다 (worker.py). 켜 두면 peer가 앱에 오기 전에 바뀐다
"""

from __future__ import annotations

import ipaddress
from typing import Iterable, Sequence

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def _parse(addr: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(addr.strip())
    except ValueError:
        return None


def _trusted(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, nets: Sequence[Network]) -> bool:
    return any(ip.version == n.version and ip in n for n in nets)


def resolve_client_ip(peer: str | None, xff_lines: Iterable[str], trusted: Sequence[Network]) -> str:
    peer = peer or ""
    peer_ip = _parse(peer)
    if peer_ip is None or not _trusted(peer_ip, trusted):
        return peer or "unknown"

    hops = [p.strip() for line in xff_lines for p in line.split(",") if p.strip()]
    candidate = peer
    for hop in reversed(hops):
        ip = _parse(hop)
        if ip is None:
            # 형식이 깨진 값부터는 믿지 않는다 → 지금까지 확인된 가장 가까운 주소
            break
        candidate = str(ip)
        if not _trusted(ip, trusted):
            break
    return candidate
