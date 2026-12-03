import pytest

from ticketing.clientip import resolve_client_ip
from ticketing.config import parse_trusted_proxies

# 인프라 app.env와 같은 형식 (web 슬롯 .11~.14)
TRUSTED = parse_trusted_proxies("127.0.0.1/32,192.168.0.1/32,192.168.0.11/32,192.168.0.12/32,192.168.0.13/32,192.168.0.14/32")


@pytest.mark.parametrize(
    "peer,lines,expected",
    [
        # 로컬 HAProxy 경유: 가상 라우터가 넣은 값 + HAProxy가 새 줄로 넣은 192.168.0.1
        ("127.0.0.1", ["10.0.0.10", "192.168.0.1"], "10.0.0.10"),
        # backup 경로: 다른 web의 HAProxy가 직접 연결
        ("192.168.0.12", ["10.0.0.10", "192.168.0.1"], "10.0.0.10"),
        # 클라이언트가 XFF를 위조해 보낸 경우: 오른쪽부터 읽으므로 위조값에 닿지 않는다
        ("127.0.0.1", ["1.2.3.4", "10.0.0.10", "192.168.0.1"], "10.0.0.10"),
        ("127.0.0.1", ["1.2.3.4, 10.0.0.10", "192.168.0.1"], "10.0.0.10"),
        # 신뢰하지 않는 상대가 직접 연결하면 XFF를 무시
        ("10.0.0.99", ["1.2.3.4"], "10.0.0.99"),
        # XFF 없음
        ("127.0.0.1", [], "127.0.0.1"),
        # 전부 신뢰 목록 (로컬 시험): 가장 왼쪽의 확인된 주소
        ("127.0.0.1", ["192.168.0.1"], "192.168.0.1"),
        # 형식이 깨진 값부터는 믿지 않는다
        ("127.0.0.1", ["garbage", "192.168.0.1"], "192.168.0.1"),
        # peer가 IP가 아님 (테스트 클라이언트 등)
        ("testclient", ["1.2.3.4"], "testclient"),
        (None, [], "unknown"),
    ],
)
def test_resolve_client_ip(peer, lines, expected):
    assert resolve_client_ip(peer, lines, TRUSTED) == expected
