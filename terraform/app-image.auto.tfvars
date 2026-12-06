# 지금 web에서 실행 중인 앱·프론트 이미지 (지시서 2-5). 시크릿 아님, 커밋한다.
# tools/deploy-web.sh가 모든 web 교체에 성공한 뒤에만 app_image 줄을 새 태그로 바꾼다.
# frontend_image를 넣으면 HAProxy가 /api/*·/healthz → 앱(8000), 그 외 → 프론트(8081)로 나눈다.
# 3단계 앱 MVP (2026-12-03, digest는 docs/private/stage3-result.md 6절. 배포 후 VM에서 받은 digest와 대조)
# 2026-12-05: S1 0단계 재구축용으로 직접 바꿈 (deploy-web.sh 경유 아님). 0.2.0-b95bdb0 → 0.2.1-de20d76 (6단계 C안
#   REDIS_MASTER_CHECK_SECONDS, 기본 0 = 끔 = 이전 동작). digest sha256:c8a61baf58fe8c55360929f4ee48ebb15e839fe413db0232db242cf0f438d3f4
#   (docs/private/stage6-app-result.md 5-4, ghcr에서 같은 값 확인). 재구축 전까지 VM은 0.2.0-b95bdb0이라 deploy-web.sh check가 불일치를 보인다
app_image      = "ghcr.io/rarark/concert-ticketing-app:0.2.1-de20d76"
frontend_image = "ghcr.io/rarark/concert-ticketing-frontend:0.2.1-fc42a3f"
