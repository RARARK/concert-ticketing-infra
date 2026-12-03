"""gunicorn용 uvicorn worker. 프록시 헤더 자동 처리를 끈다 (1-1절 D4).

uvicorn은 기본으로 127.0.0.1에서 온 요청의 X-Forwarded-For를 믿고 클라이언트 주소를 바꾼다.
그러면 앱이 직접 연결한 상대(로컬 HAProxy인지, 다른 web의 HAProxy인지)를 알 수 없게 되고,
로컬 경로와 backup 경로의 처리가 달라진다. 클라이언트 IP는 clientip.py가 TRUSTED_PROXIES로 직접 해석한다.
"""

from uvicorn_worker import UvicornWorker


class Worker(UvicornWorker):
    CONFIG_KWARGS = {**UvicornWorker.CONFIG_KWARGS, "proxy_headers": False}
