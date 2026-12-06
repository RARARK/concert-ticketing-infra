#!/usr/bin/env python3
"""리포트 도식 4장을 SVG로 그린다 (표준 라이브러리만).

사용: python docs/diagrams/build_diagrams.py
출력: docs/diagrams/{architecture,request-flow,deploy-flow,scenario-flow}.svg
이름은 Terraform 자원·VM 이름(web-1, redis-1, db-1 …)과 맞춘다. 공용 IP·네트워크 ID·VM 접두사는 넣지 않는다
(사설 주소는 마지막 자리만 .11처럼 적는다).
"""
import html
import os

OUT = os.path.dirname(os.path.abspath(__file__))
FONT = "Malgun Gothic, Apple SD Gothic Neo, Noto Sans KR, sans-serif"
INK, INK2, LINE = "#191919", "#555555", "#8a8a8a"
BLUE, BLUE_BG = "#257de0", "#e8f1fc"
ORANGE, ORANGE_BG = "#f47230", "#fdeee6"
GREEN, GREEN_BG = "#2a9d5c", "#e6f4ec"
GRAY_BG, FRAME = "#f6f6f6", "#c9c9c9"
RED = "#dc3c3d"


class Svg:
    def __init__(self, w, h):
        self.w, self.h, self.e = w, h, []

    def add(self, s):
        self.e.append(s)

    def text(self, x, y, s, size=12, color=INK, anchor="start", weight="normal"):
        self.add(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}" '
                 f'font-weight="{weight}">{html.escape(s)}</text>')

    def box(self, x, y, w, h, title, lines=(), fill=GRAY_BG, stroke=FRAME, dash=None, tsize=13, lsize=11, rx=6):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="1.2"{d}/>')
        if title:
            self.text(x + 10, y + 19, title, tsize, INK, weight="bold")
        for i, s in enumerate(lines):
            self.text(x + 10, y + 19 + (i + 1) * (lsize + 5), s, lsize, INK2)

    def arrow(self, pts, color=LINE, dash=None, width=1.6, label=None, lpos=None, lanchor="middle", lcolor=None, both=False):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        p = " ".join(f"{x},{y}" for x, y in pts)
        mid = "arr" + color.strip("#")
        start = f' marker-start="url(#{mid}s)"' if both else ""
        self.add(f'<polyline points="{p}" fill="none" stroke="{color}" stroke-width="{width}"{d} '
                 f'marker-end="url(#{mid})"{start}/>')
        if label:
            lx, ly = lpos if lpos else ((pts[0][0] + pts[-1][0]) / 2, (pts[0][1] + pts[-1][1]) / 2 - 5)
            self.text(lx, ly, label, 10.5, lcolor or color, lanchor)

    def save(self, name):
        markers = []
        for c in (LINE, BLUE, ORANGE, GREEN, RED, INK2):
            i = c.strip("#")
            markers.append(f'<marker id="arr{i}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                           f'orient="auto"><path d="M0,0L10,5L0,10z" fill="{c}"/></marker>')
            markers.append(f'<marker id="arr{i}s" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="7" markerHeight="7" '
                           f'orient="auto"><path d="M10,0L0,5L10,10z" fill="{c}"/></marker>')
        path = os.path.join(OUT, name)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                    f'viewBox="0 0 {self.w} {self.h}" font-family="{FONT}">\n<defs>{"".join(markers)}</defs>\n'
                    f'<rect width="100%" height="100%" fill="#ffffff"/>\n' + "\n".join(self.e) + "\n</svg>\n")
        print("저장:", os.path.relpath(path))


def legend(s, x, y, items):
    for i, (color, dash, label) in enumerate(items):
        yy = y + i * 18
        d = f' stroke-dasharray="{dash}"' if dash else ""
        s.add(f'<line x1="{x}" y1="{yy}" x2="{x + 34}" y2="{yy}" stroke="{color}" stroke-width="2"{d}/>')
        s.text(x + 42, yy + 4, label, 11, INK2)


def architecture():
    s = Svg(1180, 760)
    s.text(20, 30, "구성도: Solid Cloud Isolated Network (Terraform 루트 + 모듈 network·edge·web·vm·cloudinit)", 15, INK, weight="bold")

    # 바깥
    s.box(20, 70, 150, 70, "사용자", ["VPN 접속 (SNAT 10.0.0.10)", "브라우저 / k6"], fill="#ffffff")
    s.box(20, 170, 150, 70, "운영자 PC", ["WSL: tf-safe.sh", "Git Bash: SSH 공개키"], fill="#ffffff")
    s.box(20, 600, 150, 80, "외부 (egress)", ["GHCR 이미지 pull", "apt 미러 (카카오)", "tcp 80·443, dns, ntp만"], fill="#ffffff")

    # 가상 라우터
    s.box(210, 70, 170, 220, "가상 라우터", ["(CloudStack 제공, 단일)", "", "공용 IP ① LB용 :80", "공용 IP ② SSH용", "  :2201~2250 → 각 VM :22", "방화벽: 출발지", "  10.0.0.10/32만", "LB: VM 단위 라운드로빈", "  (연결 수준 검사)"],
          fill=ORANGE_BG, stroke=ORANGE)

    # 네트워크 틀
    s.box(410, 50, 750, 690, "", fill="#fbfbfb", stroke=FRAME, dash="6 4")
    s.text(420, 70, "Isolated Network 192.168.0.0/24  ·  각 VM ufw 기본 거부 + 역할별 출발지", 12, INK2, weight="bold")

    # web
    for i, (y, name, extra) in enumerate([(90, "web-1 (.11)", "Sentinel ①"), (250, "web-2 (.12)", "")]):
        s.box(430, y, 300, 140, name, [], fill=BLUE_BG, stroke=BLUE)
        s.box(442, y + 30, 128, 44, "HAProxy :8080", ["/healthz inter 1s fall 2"], fill="#ffffff", stroke=BLUE, tsize=11, lsize=9.5)
        s.box(590, y + 30, 128, 44, "app :8000", ["FastAPI, UID 10001"], fill="#ffffff", stroke=BLUE, tsize=11, lsize=9.5)
        s.box(442, y + 84, 128, 44, "frontend :8081", ["nginx-unprivileged"], fill="#ffffff", stroke=BLUE, tsize=11, lsize=9.5)
        if extra:
            s.box(590, y + 84, 128, 44, extra, ["redis-sentinel"], fill="#ffffff", stroke=GREEN, tsize=11, lsize=9.5)
        else:
            s.text(600, y + 108, "node_exporter", 10, INK2)
    s.box(430, 405, 300, 40, "web-3 (.13, 확장 실험 슬롯, web_count=3)", [], fill="#ffffff", stroke=BLUE, dash="5 4", tsize=11)

    # 가상 라우터 → HAProxy
    s.arrow([(380, 140), (405, 140), (405, 142), (442, 142)], BLUE, label=":8080", lpos=(412, 133), lanchor="start")
    s.arrow([(380, 160), (400, 160), (400, 302), (442, 302)], BLUE)
    # HAProxy → 자기 앱 / backup
    s.arrow([(570, 142), (590, 142)], BLUE)
    s.arrow([(570, 302), (590, 302)], BLUE)
    s.arrow([(570, 156), (580, 156), (580, 290), (590, 290)], BLUE, dash="5 3", label="DOWN이면 다른 web 앱 (backup)", lpos=(586, 244), lanchor="start")

    # Redis
    s.box(790, 90, 350, 150, "Redis 7.0 (VM 직접 설치, AOF everysec)", [], fill=GREEN_BG, stroke=GREEN)
    s.box(802, 120, 155, 64, "redis-1 (.21)", ["마스터 (시작 시)", "+ Sentinel ②"], fill="#ffffff", stroke=GREEN, tsize=11, lsize=10)
    s.box(973, 120, 155, 64, "redis-2 (.22)", ["복제본", "+ Sentinel ③"], fill="#ffffff", stroke=GREEN, tsize=11, lsize=10)
    s.arrow([(957, 152), (973, 152)], GREEN)
    s.text(802, 205, "Sentinel 3개 quorum 2, down-after 5초", 10.5, INK2)
    s.text(802, 222, "대기열 순번·입장, 좌석 선점 SET NX EX, 좌석 스냅샷", 10.5, INK2)

    # DB
    s.box(790, 270, 350, 150, "PostgreSQL 16 (VM 직접 설치)", [], fill=GREEN_BG, stroke=GREEN)
    s.box(802, 300, 155, 64, "db-1 (.31)", ["프라이머리", "UNIQUE(concert, seat)"], fill="#ffffff", stroke=GREEN, tsize=11, lsize=10)
    s.box(973, 300, 155, 64, "db-2 (.32)", ["hot standby", "10분 pg_dump cron"], fill="#ffffff", stroke=GREEN, tsize=11, lsize=10)
    s.arrow([(957, 322), (973, 322)], GREEN)
    s.arrow([(973, 345), (957, 345)], GREEN, dash="4 3")
    s.text(802, 385, "스트리밍 복제(비동기, 슬롯 db2) → / ← 백업", 10.5, INK2)
    s.text(802, 402, "승격: 사람이 db-promote.sh (fence → pg_promote)", 10.5, INK2)

    # 앱 → Redis / DB
    s.arrow([(718, 120), (760, 120), (760, 150), (802, 150)], GREEN, label="6379·26379", lpos=(721, 112), lanchor="start")
    s.arrow([(718, 280), (770, 280), (770, 330), (802, 330)], GREEN, label="5432", lpos=(724, 272), lanchor="start")

    # monitoring, loadgen
    s.box(790, 470, 350, 110, "monitoring (.41)", ["Prometheus v3.16.0 · Grafana 13.3.2 (127.0.0.1만)", "redis_exporter ×2 · postgres_exporter ×2",
                                                   "수집: node :9100, app :8000, HAProxy :8405", "접속: SSH 터널 → localhost:3000"],
          fill="#ffffff", stroke=FRAME)
    s.box(430, 480, 300, 100, "loadgen (.51, Medium)", ["k6 v2.4.0 → 공용 LB 주소 (Hairpin)", "probe 0.5초 간격 · 장부 도구", "내부 포트(6379·5432·8000) 직접 접근 차단"],
          fill="#ffffff", stroke=FRAME)
    s.arrow([(580, 480), (580, 465), (395, 465), (395, 240), (380, 240)], INK2, dash="3 3", label="부하 = 사용자와 같은 경로", lpos=(470, 460), lanchor="start", lcolor=INK2)

    # 사용자/운영자 → 가상 라우터
    s.arrow([(170, 105), (210, 105)], ORANGE, label=":80", lpos=(190, 98))
    s.arrow([(170, 205), (210, 205)], ORANGE, label="SSH", lpos=(190, 198))
    # egress
    s.arrow([(295, 290), (295, 640), (170, 640)], INK2, dash="3 3", label="egress", lpos=(300, 470), lanchor="start", lcolor=INK2)

    # SPOF 메모
    s.box(430, 610, 710, 110, "남는 SPOF와 한계", ["가상 라우터 1대 (RedundantRouter=false, 플랫폼 영역) · 단일 Zone(DKU)",
                                                 "DB 자동 승격 없음 (사람 판단) · HAProxy 응답 정지는 가상 라우터 LB가 못 뺌",
                                                 "web-1 또는 Redis VM이 꺼지면 Sentinel 2개만 남음 (quorum 2, 여유 없음)"],
          fill="#fff7f7", stroke=RED, lsize=11)

    legend(s, 20, 300, [(BLUE, None, "HTTP 요청"), (BLUE, "5 3", "장애 시 backup"), (GREEN, None, "데이터 (Redis·DB)"),
                        (ORANGE, None, "외부 진입 (VPN)"), (INK2, "3 3", "부하·egress")])
    s.save("architecture.svg")


def request_flow():
    parts = ["사용자 (SPA)", "가상 라우터 LB", "web HAProxy", "app (FastAPI)", "Redis (Sentinel)", "PostgreSQL"]
    xs = [90, 270, 430, 590, 790, 990]
    s = Svg(1100, 760)
    s.text(20, 30, "요청 처리 흐름: 대기열 → 좌석 조회 → 선점 → 결제 → 확정", 15, INK, weight="bold")
    for x, p in zip(xs, parts):
        s.box(x - 75, 50, 150, 34, p, [], fill=BLUE_BG if "app" in p or "HAProxy" in p else (GREEN_BG if "Redis" in p or "Postgre" in p else GRAY_BG),
              stroke=FRAME, tsize=12)
        s.add(f'<line x1="{x}" y1="84" x2="{x}" y2="740" stroke="{FRAME}" stroke-dasharray="4 4"/>')

    y = 110

    def msg(a, b, text, color=BLUE, dash=None, note=None):
        nonlocal y
        s.arrow([(xs[a] + (6 if b > a else -6), y), (xs[b] + (-6 if b > a else 6), y)], color, dash=dash)
        lx = (xs[a] + xs[b]) / 2
        s.text(lx, y - 5, text, 11, INK, "middle")
        if note:
            s.text(lx, y + 12, note, 9.5, INK2, "middle")
            y += 12
        y += 30

    def section(title):
        nonlocal y
        s.add(f'<rect x="10" y="{y - 14}" width="1080" height="20" fill="#f2f2f2"/>')
        s.text(16, y + 1, title, 11.5, INK, weight="bold")
        y += 26

    section("① 줄 서기·입장 (QUEUE_ENABLED, 동시 상한 200 · 입장 초당 10명 · 상태 확인 5초)")
    msg(0, 1, "POST /api/queue/{공연}/enter")
    msg(1, 2, ":8080 (VM 단위 라운드로빈)")
    msg(2, 3, "자기 앱 우선 (DOWN이면 다른 web 앱)")
    msg(3, 4, "Lua 1회: 순번 INCR + 입장 처리 (Redis TIME)", GREEN, note="순번·입장 시각 = 공정성 판단 근거")
    msg(3, 0, "순번 / 입장 토큰 (5초마다 상태 확인)", INK2, dash="4 3")
    section("② 좌석 조회 (1.5초 폴링, CACHE_ENABLED)")
    msg(0, 3, "GET /api/concerts/{공연}/seats (If-None-Match)")
    msg(3, 4, "스냅샷(1초) 읽기 · worker 안 동시 계산 1번", GREEN)
    msg(3, 0, "1,000석 = 1,056 bytes 문자열, 안 바뀌면 304", INK2, dash="4 3")
    section("③ 선점 (LOCK_MODE=redis)")
    msg(0, 3, "POST /api/holds")
    msg(3, 4, "SET hold:{공연}:{좌석} hold_id NX EX 300", GREEN, note="원자적: 한 좌석에 1명만 성공, 나머지 409")
    section("④ 결제 → 확정")
    msg(0, 3, "POST /api/payments (hold_id)")
    s.text(xs[3] + 10, y - 8, "모의 결제 (응답 기한 2.5초 < HAProxy timeout 3초)", 10.5, INK2)
    y += 16
    msg(3, 4, "선점 확인 (값 = 내 hold_id)", GREEN)
    msg(3, 5, "INSERT bookings — UNIQUE(concert_id, seat_id), UNIQUE(hold_id)", GREEN, note="중복 예매는 DB가 막음 · 같은 hold_id 재시도는 기존 예매를 200으로")
    msg(3, 4, "선점 해제 (Lua: 값이 내 hold_id일 때만 DEL)", GREEN)
    msg(3, 0, "201 확정 → 다음 폴링에 좌석 S(예매 완료)로 반영", INK2, dash="4 3")
    s.text(16, 745, "장애 시: Redis·DB 연결·명령 1초 제한 → 503.  /healthz는 Redis·DB와 무관 → HAProxy가 앱 멈춤만 감지", 11, RED)
    s.save("request-flow.svg")


def deploy_flow():
    s = Svg(1180, 520)
    s.text(20, 30, "배포 흐름: 코드 → CI → 이미지 → 사람이 확인한 plan → cloud-init → 무중단 앱 교체", 15, INK, weight="bold")
    cols = [
        (20, "① 개발 (로컬)", ["Docker Compose", "(app·redis·postgres)", "pytest 76개", "tests/cloudinit 렌더링"], GRAY_BG, FRAME),
        (220, "② GitHub Actions", ["ci.yml: fmt -check ·", "  validate · Checkov", "  (+ CKV_DKU_1~5) · gitleaks", "app-ci.yml: pytest",
                                   "image.yml: build →", "  Trivy(CRITICAL 실패) →", "  read-only 실행 → GHCR"], BLUE_BG, BLUE),
        (440, "③ 사람 PC (VPN, WSL)", ["tools/tf-safe.sh", "plan -out=x.tfplan", "→ 사람이 plan 확인", "→ apply x.tfplan만", "(출력 apiKey 가림,", " -auto-approve 거부,", " 시각 기록)"],
         ORANGE_BG, ORANGE),
        (660, "④ CloudStack", ["network · edge(공용 IP·", "  방화벽·포트포워딩·LB·", "  egress) · VM 8대", "user_data = cloud-init",
                               "(templatefile, 비밀번호는", " random_password → 0600)"], GREEN_BG, GREEN),
        (880, "⑤ cloud-init (각 VM)", ["egress 대기 → apt(카카오)", "→ 역할별 설치", "  (HAProxy·Redis·PG·…)", "→ 이미지 pull (digest)", "→ /healthz → done",
                                       "메타데이터 비root 차단"], "#ffffff", FRAME),
    ]
    for x, t, lines, fill, stroke in cols:
        s.box(x, 60, 190, 200, t, lines, fill=fill, stroke=stroke, lsize=11)
    for x in (220, 440, 660, 880):
        s.arrow([(x - 28, 160), (x - 2, 160)], INK2)
    s.arrow([(1072, 160), (1098, 160)], INK2)
    s.text(1104, 165, "서비스", 12, INK, weight="bold")

    s.box(20, 300, 1140, 100, "앱 교체 (tools/deploy-web.sh, user_data 변경으로 VM을 다시 만들지 않음)",
          ["web-1부터 한 대씩: 이미지 pull → HAProxy 런타임 API(로컬 유닉스 소켓)로 자기 앱 drain → 처리 중 요청 0 확인 → 컨테이너 교체 → 로컬 /healthz",
           "→ HAProxy가 UP으로 봄 → ready → HAProxy 경유 버전·노드 확인 → 다음 web.  하나라도 실패하면 바꾼 web을 모두 이전 이미지로 되돌림",
           "실험 플래그(LOCK_MODE·CACHE_ENABLED·QUEUE_ENABLED …)도 같은 방식으로 교체 → 개선 전후를 같은 코드·같은 VM에서 측정 (교체 중 실패 0/19)"],
          fill="#ffffff", stroke=BLUE, lsize=11)
    s.box(20, 420, 1140, 80, "재구축 (destroy → apply)  ·  RTO 근거",
          ["plan -destroy -out → apply (사람) → plan -out → apply (사람) → measure_rebuild.sh가 apply 시작부터 LB 경유 좌석 조회 연속 성공까지 1초 간격 확인",
           "S1 2회째: destroy 65초 + apply 86초, apply 시작 → 데이터 경로 준비 215.5초, 두 번째 plan No changes"],
          fill="#ffffff", stroke=GREEN, lsize=11)
    s.save("deploy-flow.svg")


def scenario_flow():
    s = Svg(1180, 600)
    s.text(20, 30, "시나리오 대응 흐름", 15, INK, weight="bold")
    steps = ["주입", "감지", "전환", "검증", "기록·개선"]
    s.text(20, 62, "S1 장애", 13, INK, weight="bold")
    rows = [
        ("web 앱 멈춤", ["docker pause", "web-1 앱"], ["HAProxy /healthz", "inter 1s × fall 2", "3.3~3.4초"], ["같은 web HAProxy가", "다른 web 앱으로"], ["probe 0.5초 · 2초", "에러율 0.8%"], ["inter 2s → 1s", "(Terraform 기본값)"]),
        ("Redis 마스터", ["stop · VM 정지 ·", "SIGSTOP · FAILOVER"], ["Sentinel 3개", "down-after 5초", "quorum 2"], ["복제본 승격 6.1~8.4초", "앱은 Sentinel에 질문", "+ 1초마다 마스터 확인"], ["장부 RPO 0 /", "계획 전환 55 → 6"], ["포스트모템:", "조용한 선점 손실"]),
        ("DB 프라이머리", ["db-1 VM 정지"], ["사람이 알아챔", "(503·백업 실패 지표)", "+97.8초"], ["db-promote.sh:", "fence → pg_promote", "→ deploy-web db-host"], ["RTO 153/157초", "RPO 0, 에러율 58.8%"], ["개선 후보:", "Grafana 알림"]),
    ]
    xs = [20, 170, 370, 570, 790, 990]
    for i, h in enumerate(["계층"] + steps):
        s.text(xs[i] + (0 if i == 0 else 8), 82, h, 11.5, INK2, weight="bold")
    y = 92
    for name, *cells in rows:
        s.box(xs[0], y, 140, 80, name, [], fill="#ffffff", stroke=FRAME)
        for j, c in enumerate(cells):
            fill = [GRAY_BG, ORANGE_BG, BLUE_BG, GREEN_BG, "#ffffff"][j]
            s.box(xs[j + 1], y - 8, 180 if j < 4 else 170, 88, "", c, fill=fill, stroke=FRAME, lsize=11)
            if j < 4:
                s.arrow([(xs[j + 1] + 182, y + 36), (xs[j + 2] - 2, y + 36)], INK2)
        y += 100
    s.text(20, y + 24, "S2 성장 (평소 100명 → 오픈 1,000명)", 13, INK, weight="bold")
    y += 36
    s2 = [("부하", ["k6 L1·L2·L3", "0 → 1,000 VU / 10초"]), ("측정", ["k6(사용자) +", "Prometheus(서버)"]), ("병목", ["web CPU 100%", "→ DB 연결 풀 고갈 → 503"]),
          ("개선 (플래그 누적)", ["캐시·원자 선점 → 대기열", "→ web 3대 (web_count)"]), ("결정", ["대기열로 SLO 5/5", "운영 web 2대, 증설 0"])]
    x = 20
    for t, lines in s2:
        s.box(x, y, 200, 76, t, lines, fill=BLUE_BG if t.startswith("개선") else GRAY_BG, stroke=FRAME, lsize=11)
        if t != "결정":
            s.arrow([(x + 202, y + 38), (x + 236, y + 38)], INK2)
        x += 236
    s.text(20, y + 112, "공통: 개선은 환경변수·Terraform 변수로 켜고 끔 → 같은 코드에서 전후 비교.  회차 사이 reset-test-data.sh로 정리, 판정 기준은 실험 전에 정함(사후 기준은 표시)", 11, INK2)
    s.save("scenario-flow.svg")


if __name__ == "__main__":
    architecture()
    request_flow()
    deploy_flow()
    scenario_flow()
