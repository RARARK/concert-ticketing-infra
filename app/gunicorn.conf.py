# gunicorn 설정. 실행: gunicorn -c gunicorn.conf.py ticketing.main:app
import os
import shutil

bind = "0.0.0.0:8000"
workers = int(os.environ.get("WEB_WORKERS", "2"))
worker_class = "ticketing.worker.Worker"
timeout = 30
graceful_timeout = 10
# 접근 로그는 앱이 한 줄씩 남긴다 (경로·상태·지연·사용자·클라이언트 IP). gunicorn 접근 로그는 끈다
accesslog = None
errorlog = "-"
# gunicorn 27의 제어 소켓은 쓰지 않는다 (기본 경로가 읽기 전용 루트라 시작 때 오류가 남)
control_socket_disable = True


def on_starting(server):
    # 다중 프로세스 지표 디렉터리: 이전 실행의 파일이 남으면 값이 섞이므로 비운다
    d = os.environ.get("PROMETHEUS_MULTIPROC_DIR")
    if d:
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)


def child_exit(server, worker):
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess

        multiprocess.mark_process_dead(worker.pid)
