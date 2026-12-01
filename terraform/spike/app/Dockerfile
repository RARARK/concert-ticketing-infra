# 기본 이미지: Debian 13(trixie). 2026-12-01 Trivy 0.76.1 비교에서 bookworm은 CRITICAL 2(수정 버전 없음),
# trixie는 CRITICAL 0 (evidence/stage1/trivy-summary.md). 태그로 고정하고, 스캔 시점 digest는 증빙에 기록한다.
FROM python:3.12.16-slim-trixie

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
