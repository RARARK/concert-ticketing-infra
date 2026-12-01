#!/usr/bin/env bash
# S1 장애 probe: 일정 간격으로 HTTP 요청을 "백그라운드로 발사"해 한 줄씩 CSV로 기록한다.
# 이전 요청이 끝나기를 기다리지 않으므로, 응답이 멈추는 장애(docker pause)에서도 발사 간격이 유지된다.
#
# 사용: probe.sh <URL> <출력.csv> [지속초=300] [간격ms=500] [타임아웃초=2]
# 예:   ./probe.sh http://10.0.x.x/ results/c-stop-1.csv 300
# 중단: Ctrl-C (진행 중인 요청을 기다린 뒤 종료)
#
# CSV 열:
#   seq        요청 번호 (0부터)
#   sent_ms    발사 시각 (epoch ms, 이 VM 시계)
#   done_ms    완료 시각 (epoch ms)
#   http_code  HTTP 코드 (연결 실패·타임아웃은 000)
#   curl_exit  curl 종료 코드 (0 성공, 7 연결 거부, 28 타임아웃, 52 빈 응답, 56 수신 실패 등)
#   node       응답한 web 이름 (응답 본문의 node, 실패 시 빈 값)
#   latency_ms curl time_total (ms)
set -u

url="${1:?URL 필요}"
out="${2:?출력 CSV 경로 필요}"
duration_s="${3:-300}"
interval_ms="${4:-500}"
timeout_s="${5:-2}"

mkdir -p "$(dirname "$out")"
echo "seq,sent_ms,done_ms,http_code,curl_exit,node,latency_ms" > "$out"

now_ms() { date +%s%3N; }

one_request() {
  local seq="$1" sent="$2" body code tt rc node done_ms
  # 본문 끝에 "\n<코드> <time_total>"을 붙여 한 번에 받는다
  body=$(curl -s -m "$timeout_s" -w '\n%{http_code} %{time_total}' "$url" 2>/dev/null)
  rc=$?
  done_ms=$(now_ms)
  code=$(printf '%s\n' "$body" | tail -n1 | awk '{print $1}')
  tt=$(printf '%s\n' "$body" | tail -n1 | awk '{printf "%.1f", $2 * 1000}')
  node=$(printf '%s\n' "$body" | sed -n 's/.*"node":"\([^"]*\)".*/\1/p' | head -n1)
  # 한 줄(PIPE_BUF 이하) append는 원자적이라 동시 기록에도 줄이 섞이지 않는다
  echo "$seq,$sent,$done_ms,${code:-000},$rc,$node,${tt:-}" >> "$out"
}

trap 'echo "중단: 진행 중인 요청 대기" >&2; wait; exit 0' INT TERM

start=$(now_ms)
end=$(( start + duration_s * 1000 ))
seq=0
echo "probe 시작: $url → $out (${duration_s}s, ${interval_ms}ms 간격, 타임아웃 ${timeout_s}s)" >&2
while :; do
  target=$(( start + seq * interval_ms ))
  [ "$target" -ge "$end" ] && break
  # 다음 발사 시각까지 대기 (누적 오차가 생기지 않도록 시작 시각 기준으로 계산)
  wait_ms=$(( target - $(now_ms) ))
  if [ "$wait_ms" -gt 0 ]; then
    sleep "$(awk "BEGIN{printf \"%.3f\", $wait_ms/1000}")"
  fi
  one_request "$seq" "$(now_ms)" &
  seq=$(( seq + 1 ))
done
wait
echo "probe 종료: ${seq}회 발사" >&2
