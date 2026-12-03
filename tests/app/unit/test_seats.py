from ticketing.seats import (
    TOTAL_SEATS,
    build_status,
    etag_matches,
    hold_key,
    seed_layout,
    status_etag,
)

import pytest


def test_seed_layout_1000_seats_4_zones():
    rows = seed_layout()
    assert len(rows) == TOTAL_SEATS == 1000
    assert [r[0] for r in rows] == list(range(1, 1001))
    assert {z: sum(1 for r in rows if r[1] == z) for z in "ABCD"} == {"A": 250, "B": 250, "C": 250, "D": 250}
    assert len({(r[1], r[2], r[3]) for r in rows}) == 1000


def test_build_status_priority_and_order():
    ids = [1, 2, 3, 4]
    # MGET 결과: 선점 키가 있으면 hold_id 문자열, 없으면 None
    held = [None, "h-2", "h-3", None]
    # 3번은 선점 키가 남아 있어도 예매 완료가 우선
    assert build_status(ids, {3, 4}, held) == "AHSS"


def test_build_status_length_mismatch():
    with pytest.raises(ValueError):
        build_status([1, 2], set(), [None])


def test_compressed_size():
    ids = list(range(1, 1001))
    s = build_status(ids, set(range(1, 1001, 7)), [None] * 1000)
    assert len(s) == 1000


def test_etag_changes_with_content_only():
    a = "A" * 1000
    b = "H" + "A" * 999
    assert status_etag(a) == status_etag("A" * 1000)
    assert status_etag(a) != status_etag(b)


@pytest.mark.parametrize(
    "header,expected",
    [
        (None, False),
        ("", False),
        ('"abc"', True),
        ('W/"abc"', True),
        ('"x", "abc"', True),
        ("*", True),
        ('"abd"', False),
    ],
)
def test_etag_matches(header, expected):
    assert etag_matches(header, "abc") is expected


def test_hold_key():
    assert hold_key(1, 42) == "hold:1:42"
