# 프론트 이미지 (앱 지시서 2절 계약 + D1): node에서 빌드 → nginx-unprivileged로 정적 파일 제공 (멀티스테이지)
FROM node:26.14.0-trixie-slim AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
ARG FRONTEND_VERSION=dev
ENV VITE_FRONTEND_VERSION=${FRONTEND_VERSION}
RUN npm run build

# 1.30.6(stable) 태그는 nginx CRITICAL 4건(수정 1.30.7, 아직 이미지 없음) → mainline 1.31.7 사용.
# 1.31.7에 남는 CRITICAL 1건(brotli-libs, CVE-2026-111497)은 Alpine 저장소의 수정 버전을 정확한 버전으로 고정해 설치한다
# (2026-12-03 Trivy 0.76.1). 저장소에서 이 버전이 빠지면 빌드가 실패하므로, 그때 버전을 확인해 바꾼다
FROM nginxinc/nginx-unprivileged:1.31.7-alpine3.24
USER root
RUN apk add --no-cache brotli-libs=1.2.1-r0
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist /usr/share/nginx/html
# 이미지 기본 비루트 사용자(nginx, UID 101)를 숫자로 명시
USER 101:101
EXPOSE 8081
HEALTHCHECK --interval=5s --timeout=2s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8081/ || exit 1
