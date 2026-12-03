# 앱 이미지 (지시서 2절 계약). 기본 이미지: Debian 13(trixie). 2026-12-01 Trivy 0.76.1에서 CRITICAL 0
# (evidence/stage1/trivy-summary.md). 태그로 고정하고, 스캔 시점 digest는 증빙에 기록한다.
FROM python:3.12.16-slim-trixie

ARG APP_VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_VERSION=${APP_VERSION} \
    WEB_WORKERS=2 \
    PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt && pip check
COPY gunicorn.conf.py .
COPY ticketing/ ticketing/

# 비루트(숫자 UID). 실행은 read-only 루트 + /tmp만 tmpfs (지표 디렉터리도 /tmp 아래)
USER 10001:10001
EXPOSE 8000

# 컨테이너 상태 표시용. Redis·DB에 의존하지 않는다
HEALTHCHECK --interval=5s --timeout=2s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"]

CMD ["gunicorn", "-c", "gunicorn.conf.py", "ticketing.main:app"]
