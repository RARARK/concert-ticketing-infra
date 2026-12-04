#!/usr/bin/env bash
# db-2의 최신 백업 1개를 이 PC로 가져온다 (5B 지시서 6-1: 클라우드 밖 사본). Windows Git Bash에서 실행한다.
#
# 사용: tools/backup-fetch.sh
#   저장 위치: 저장소 밖 ~/concert-backups/ (환경변수 BACKUP_DIR로 변경). 예매·사용자 ID가 들어 있으므로 저장소에 두지 않는다
#   1. db-2에서 가장 최근 ticketing-<UTC 시각>.dump를 고른다 (/var/backups/concert, postgres 0700 → sudo로 임시 사본)
#   2. 원격 sha256 → scp → 로컬 sha256 비교. 다르면 로컬 파일을 지우고 실패
#   3. 로그 한 줄: $BACKUP_DIR/fetch.log (가져온 시각, 파일, 크기, sha256)
#   오래된 사본 정리는 사람이 한다 (자동 삭제 안 함)
# 복원 절차 (문서, 6~7단계에서 시간 측정): 로컬 사본 → ct_scp_to db-1 → sudo -u postgres pg_restore -d <새 DB> → 행 수 확인
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
dest="${BACKUP_DIR:-$HOME/concert-backups}"
case "$(cd "$(dirname "$dest")" 2> /dev/null && pwd)/$(basename "$dest")" in
  "$CT_REPO"/*) echo "backup-fetch: 저장소 안에는 두지 않는다: $dest" >&2; exit 2 ;;
esac
mkdir -p "$dest"
chmod 700 "$dest" 2> /dev/null || true

ct_load
[ -n "${CT_PORT[db-2]:-}" ] || { echo "backup-fetch: db-2가 output에 없다" >&2; exit 2; }

name=$(ct_ssh db-2 "sudo find /var/backups/concert -maxdepth 1 -name 'ticketing-*.dump' -printf '%f\n' | sort | tail -1" | tr -d '\r')
[[ "$name" =~ ^ticketing-[0-9]{8}T[0-9]{6}Z\.dump$ ]] || { echo "backup-fetch: 백업 파일이 없거나 이름이 이상하다: '$name'" >&2; exit 1; }
[ ! -e "$dest/$name" ] || { echo "이미 있다: $dest/$name"; exit 0; }

tmp="/tmp/backup-fetch-$$.dump"
remote_sum=$(ct_ssh db-2 "sudo install -o ubuntu -g ubuntu -m 0600 /var/backups/concert/$name $tmp && sha256sum $tmp | cut -d' ' -f1" | tr -d '\r')
cleanup() { ct_ssh db-2 "rm -f $tmp" 2> /dev/null || true; }
trap cleanup EXIT
ct_scp_from db-2 "$tmp" "$dest/$name.part"
local_sum=$(sha256sum "$dest/$name.part" | cut -d' ' -f1)
if [ "$local_sum" != "$remote_sum" ]; then
  rm -f "$dest/$name.part"
  echo "backup-fetch: sha256 불일치 (원격 $remote_sum, 로컬 $local_sum)" >&2
  exit 1
fi
mv "$dest/$name.part" "$dest/$name"
size=$(wc -c < "$dest/$name" | tr -d ' ')
echo "$(date --iso-8601=seconds) $name bytes=$size sha256=$local_sum" >> "$dest/fetch.log"
echo "가져옴: $dest/$name ($size B, sha256 일치)"
