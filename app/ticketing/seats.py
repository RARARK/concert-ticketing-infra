"""좌석 상태 압축 문자열·ETag (지시서 3-3, 1-1절 D6). 순수 함수만 둔다 (단위 테스트 대상).

layout 순서(좌석 id 오름차순)대로 1글자씩: A=빈 좌석, H=선점, S=예매 완료.
"""

from __future__ import annotations

import hashlib
from typing import Collection, Sequence

AVAILABLE = "A"
HELD = "H"
SOLD = "S"

ZONES = ("A", "B", "C", "D")
ROWS_PER_ZONE = 10
SEATS_PER_ROW = 25
SEATS_PER_ZONE = ROWS_PER_ZONE * SEATS_PER_ROW  # 250
TOTAL_SEATS = len(ZONES) * SEATS_PER_ZONE  # 1,000


def seed_layout() -> list[tuple[int, str, int, int]]:
    """시드 좌석 (id, zone, row_no, seat_no). id는 1부터 결정적으로 붙인다."""
    out = []
    sid = 0
    for zone in ZONES:
        for row in range(1, ROWS_PER_ZONE + 1):
            for no in range(1, SEATS_PER_ROW + 1):
                sid += 1
                out.append((sid, zone, row, no))
    return out


def hold_key(concert_id: int, seat_id: int) -> str:
    """좌석 선점 키 (1-1절 D5). 값은 hold_id."""
    return f"hold:{concert_id}:{seat_id}"


def build_status(seat_ids: Sequence[int], sold: Collection[int], held_flags: Sequence[object]) -> str:
    """seat_ids 순서대로 상태 문자열을 만든다. held_flags[i]가 참이면 선점(MGET 결과 그대로 받음).

    예매 완료(S)가 선점(H)보다 우선한다: 확정 직후 hold 키가 아직 남아 있어도 S로 보인다.
    """
    if len(held_flags) != len(seat_ids):
        raise ValueError("held_flags 길이가 seat_ids와 다르다")
    sold_set = sold if isinstance(sold, (set, frozenset)) else set(sold)
    return "".join(
        SOLD if sid in sold_set else (HELD if held else AVAILABLE)
        for sid, held in zip(seat_ids, held_flags)
    )


def status_etag(status: str) -> str:
    """D6: 상태 문자열의 해시. TTL 만료로 좌석이 풀려도 내용이 바뀌면 ETag도 바뀐다."""
    return hashlib.blake2b(status.encode("ascii"), digest_size=8).hexdigest()


def etag_matches(if_none_match: str | None, etag: str) -> bool:
    """If-None-Match 헤더가 현재 ETag와 맞는지 (약한 비교, 목록·`*` 지원)."""
    if not if_none_match:
        return False
    for token in if_none_match.split(","):
        token = token.strip()
        if token == "*":
            return True
        if token.startswith("W/"):
            token = token[2:]
        if token.strip('"') == etag:
            return True
    return False
