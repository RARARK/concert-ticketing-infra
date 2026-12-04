# 지금 web에서 실행 중인 앱·프론트 이미지 (지시서 2-5). 시크릿 아님, 커밋한다.
# tools/deploy-web.sh가 모든 web 교체에 성공한 뒤에만 app_image 줄을 새 태그로 바꾼다.
# frontend_image를 넣으면 HAProxy가 /api/*·/healthz → 앱(8000), 그 외 → 프론트(8081)로 나눈다.
# 3단계 앱 MVP (2026-12-03, digest는 docs/private/stage3-result.md 6절. 배포 후 VM에서 받은 digest와 대조)
app_image      = "ghcr.io/rarark/concert-ticketing-app:0.2.0-b95bdb0"
frontend_image = "ghcr.io/rarark/concert-ticketing-frontend:0.1.0-c5dc286"
