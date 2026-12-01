FROM python:3.12.16-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    WEB_WORKERS=2

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt && pip check
COPY main.py .

# 비루트(숫자 UID)
USER 10001:10001
EXPOSE 8000

# 컨테이너 상태 표시용. CloudStack LB의 백엔드 제외와는 별개다.
HEALTHCHECK --interval=5s --timeout=2s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"]

# access log는 부하 측정에 영향을 주지 않도록 끈다
CMD ["sh", "-c", "exec gunicorn main:app -k uvicorn_worker.UvicornWorker -b 0.0.0.0:8000 -w \"$WEB_WORKERS\" --timeout 30"]
