#!/usr/bin/env python3
"""S1 결과 그래프 3장을 원본 측정 파일에서 SVG로 그린다 (표준 라이브러리만, 6단계 검토 1-1 권고).

사용: python scenarios/S1-failure/plot_s1.py [출력 폴더=evidence/stage6]
입력 (gitignore된 원본, 저장소 루트 기준):
  scenarios/S1-failure/results/s6-W1-1.{csv,fault.txt}, s6-W1p-3.{csv,fault.txt}   probe (0.5초 간격, 타임아웃 2초)
  tools/results/stage6/s6-R4-{off,on}.{redisledger.csv,redischeck.txt,holds.txt,sentinel.csv,case.txt}
  tools/results/stage6/s6-D1.{dbledger.csv,inject.txt}
출력: s1-web-pause.svg, s1-redis-planned-failover.svg, s1-db-failover.svg
그림에는 IP·호스트 이름 접두사를 넣지 않는다 (노드는 web-1·web-2로만). 색: 기본 팔레트 1·2번(파랑·주황),
실패는 상태색(빨강) + ✕ 모양 + 범례 글자로 색에만 기대지 않는다.
"""
import csv
import html
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.join(ROOT, sys.argv[1] if len(sys.argv) > 1 else "evidence/stage6")
P = os.path.join(ROOT, "scenarios/S1-failure/results")
T = os.path.join(ROOT, "tools/results/stage6")

BLUE, ORANGE, RED = "#257de0", "#f47230", "#dc3c3d"
INK, INK2, GRID, BAND = "#191919", "#666666", "#e5e5e5", "#f4c7c7"
FONT = "Malgun Gothic, Apple SD Gothic Neo, Noto Sans KR, sans-serif"


class Svg:
    def __init__(self, w, h):
        self.w, self.h, self.e = w, h, []

    def add(self, s):
        self.e.append(s)

    def text(self, x, y, s, size=12, color=INK, anchor="start", weight="normal"):
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" text-anchor="{anchor}" '
                 f'font-weight="{weight}">{html.escape(s)}</text>')

    def line(self, x1, y1, x2, y2, color=GRID, width=1, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" stroke-width="{width}"{d}/>')

    def dot(self, x, y, color, r=3.5):
        self.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{color}" stroke="#ffffff" stroke-width="1"/>')

    def cross(self, x, y, color=RED, s=4.5):
        self.add(f'<path d="M{x - s:.1f},{y - s:.1f}L{x + s:.1f},{y + s:.1f}M{x - s:.1f},{y + s:.1f}L{x + s:.1f},{y - s:.1f}" '
                 f'stroke="{color}" stroke-width="2" stroke-linecap="round"/>')

    def rect(self, x, y, w, h, color, opacity=1.0):
        self.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{color}" fill-opacity="{opacity}"/>')

    def save(self, path):
        body = "\n".join(self.e)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                    f'viewBox="0 0 {self.w} {self.h}" font-family="{FONT}">\n'
                    f'<rect width="100%" height="100%" fill="#ffffff"/>\n{body}\n</svg>\n')
        print("저장:", os.path.relpath(path, ROOT))


class Panel:
    """가로 시간축 하나 + 이름 붙은 가로줄(lane) 여러 개"""

    def __init__(self, svg, x0, y0, w, lanes, t0, t1, lane_h=26, label_w=150):
        self.s, self.x0, self.y0, self.w = svg, x0 + label_w, y0, w - label_w
        self.lanes, self.t0, self.t1, self.lh = lanes, t0, t1, lane_h
        self.h = lane_h * len(lanes)
        for i, name in enumerate(lanes):
            y = self.ly(i)
            svg.line(self.x0, y, self.x0 + self.w, y)
            svg.text(self.x0 - 10, y + 4, name, 12, INK2, "end")

    def tx(self, t):
        return self.x0 + (t - self.t0) / (self.t1 - self.t0) * self.w

    def ly(self, i):
        return self.y0 + self.lh * (i + 0.5)

    def axis(self, step, unit="초"):
        y = self.y0 + self.h + 4
        self.s.line(self.x0, y, self.x0 + self.w, y, INK2)
        t = (int(self.t0 / step)) * step
        while t <= self.t1 + 1e-9:
            if t >= self.t0:
                x = self.tx(t)
                self.s.line(x, y, x, y + 4, INK2)
                self.s.text(x, y + 17, f"{t:+g}{unit}" if t else "0", 11, INK2, "middle")
            t += step

    def vline(self, t, label, color=INK, dash="4 3", row=0):
        x = self.tx(t)
        self.s.line(x, self.y0 - 4 - 14 * row, x, self.y0 + self.h + 4, color, 1.5, dash)
        # 오른쪽 30% 안의 선은 레이블을 선 왼쪽에 붙여 그림 밖으로 잘리지 않게 한다
        right = x > self.x0 + self.w * 0.7
        self.s.text(x - 4 if right else x + 4, self.y0 - 8 - 14 * row, label, 11, INK, "end" if right else "start")


def read_fault(name):
    with open(os.path.join(P, f"{name}.fault.txt"), encoding="utf-8") as f:
        return int(f.read().split()[1])


def web_pause():
    runs = [("s6-W1-1", "개선 전 inter 2s (W1-1): 실패 4건, 감지·제외 4.1초"),
            ("s6-W1p-3", "개선 후 inter 1s (W1′-3): 실패 3건, 감지·제외 3.4초")]
    lanes = ["web-1 앱 응답", "web-2 앱 응답", "실패 (2초 타임아웃)"]
    s = Svg(900, 360)
    s.text(20, 28, "web 앱 멈춤(docker pause) 전후 probe 응답 — 0.5초 간격, 장애 주입 기준", 15, INK, weight="bold")
    for k, (name, title) in enumerate(runs):
        inj = read_fault(name)
        y0 = 80 + k * 135
        s.text(20, y0 - 22, title, 13, INK, weight="bold")
        p = Panel(s, 20, y0, 860, lanes, -4, 8)
        p.vline(0, "pause", INK2)
        with open(os.path.join(P, f"{name}.csv"), encoding="utf-8") as f:
            for r in csv.DictReader(f):
                t = (int(r["sent_ms"]) - inj) / 1000
                if not -4 <= t <= 8:
                    continue
                if r["http_code"] == "200":
                    i = 0 if r["node"].endswith("-web-1") else 1
                    s.dot(p.tx(t), p.ly(i), BLUE if i == 0 else ORANGE)
                else:
                    s.cross(p.tx(t), p.ly(2))
        if k == 1:
            p.axis(1)
    s.text(20, 352, "원본: probe CSV(s6-W1-1, s6-W1p-3). 장애 구간 성공은 web-1 HAProxy가 backup(web-2 앱)으로 넘긴 것.", 11, INK2)
    s.save(os.path.join(OUT, "s1-web-pause.svg"))


def r4_panel_data(name):
    with open(os.path.join(T, f"{name}.case.txt"), encoding="utf-8") as f:
        inj = int(re.search(r"inject: \w+ (\d+)", f.read()).group(1))
    with open(os.path.join(T, f"{name}.redischeck.txt"), encoding="utf-8") as f:
        present = []
        for part in f.readline().split()[1:]:
            a, _, b = part.partition("-")
            present.append((int(a), int(b or a)))
    ok = lambda n: any(a <= n <= b for a, b in present)
    lost = []
    with open(os.path.join(T, f"{name}.redisledger.csv"), encoding="utf-8") as f:
        for row in csv.reader(f):
            if row and row[0] == "w" and row[3] == "ok" and not ok(int(row[2])):
                lost.append((int(row[1]) - inj) / 1000)
    with open(os.path.join(T, f"{name}.holds.txt"), encoding="utf-8") as f:
        txt = f.read()
    n = int(re.search(r"없음\(손실\) (\d+)건", txt).group(1))
    a, b = map(int, re.search(r"손실 시각 폭: (\d+) ~ (\d+)", txt).groups())
    ev = {}
    with open(os.path.join(T, f"{name}.sentinel.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            e = r["event"]
            if e in ("+switch-master", "+convert-to-slave") and e not in ev and int(r["since_inject_ms"]) >= 0:
                ev[e] = int(r["since_inject_ms"]) / 1000
    return lost, n, ((a - inj) / 1000, (b - inj) / 1000), ev


def redis_r4():
    # 앱 감시 작업 로그 시각 (결과 2-6: redis_master_switch 4줄, 주입 기준 초). 앱 로그는 원본 파일이 아니라 결과 문서 값
    app_switch = [1.30, 1.32, 1.86, 1.86]
    runs = [("s6-R4-off", "개선 전 (REDIS_MASTER_CHECK_SECONDS=0)"), ("s6-R4-on", "개선 후 (1초마다 마스터 확인)")]
    lanes = ["선점 장부 손실 구간", "Redis 장부 손실 (대조군)"]
    s = Svg(900, 420)
    s.text(20, 28, "Redis 계획된 전환(SENTINEL FAILOVER): 성공 응답 뒤 사라진 쓰기 — 전환 명령 기준", 15, INK, weight="bold")
    for k, (name, title) in enumerate(runs):
        lost, n, (a, b), ev = r4_panel_data(name)
        y0 = 110 + k * 160
        s.text(20, y0 - 54, f"{title}: 선점 손실 {n}건 / Redis 장부 손실 {len(lost)}건", 13, INK, weight="bold")
        p = Panel(s, 20, y0, 860, lanes, -2, 14, lane_h=30)
        bw = max(p.tx(b) - p.tx(a), 2)
        s.rect(p.tx(a), p.ly(0) - 9, bw, 18, RED, 0.85)
        label = f"{n}건, {b - a:.1f}초 구간"
        if bw > 140:  # 띠가 넓으면 안쪽에 흰 글씨 (강등 선 레이블과 겹치지 않게)
            s.text(p.tx(a) + 8, p.ly(0) + 4, label, 11, "#ffffff", weight="bold")
        else:
            s.text(p.tx(b) + 6, p.ly(0) + 4, label, 11, INK)
        for t in lost:
            if -2 <= t <= 14:
                s.add(f'<line x1="{p.tx(t):.1f}" y1="{p.ly(1) - 8:.1f}" x2="{p.tx(t):.1f}" y2="{p.ly(1) + 8:.1f}" '
                      f'stroke="{RED}" stroke-width="1" stroke-opacity="0.6"/>')
        p.vline(ev["+switch-master"], f"새 마스터 {ev['+switch-master']:.1f}초", INK, row=2)
        p.vline(ev["+convert-to-slave"], f"옛 마스터 강등 {ev['+convert-to-slave']:.1f}초", INK, row=0)
        if name.endswith("on"):
            for t in app_switch:
                p.s.line(p.tx(t), p.y0 - 18, p.tx(t), p.y0 + p.h + 2, BLUE, 1.5)
            s.text(p.tx(app_switch[-1]) + 6, p.y0 - 22, "앱 worker 4개 풀 이동 1.3~1.9초 (파란 선)", 11, INK)
        if k == 1:
            p.axis(2)
    s.text(20, 400, "원본: 선점 장부(LB → 앱, 손실은 구간·건수만 남음), Redis 장부(앱 연결 코드, 감시 작업 없음 = 대조군), Sentinel 로그.", 11, INK2)
    s.text(20, 414, "앱 worker 풀 이동 시각은 앱 로그 redis_master_switch 4줄(결과 문서 2-6).", 11, INK2)
    s.save(os.path.join(OUT, "s1-redis-planned-failover.svg"))


def db_failover():
    with open(os.path.join(T, "s6-D1.inject.txt"), encoding="utf-8") as f:
        inj = int(f.read().split()[2])
    lanes = ["대기열 진입", "선점", "결제"]
    steps = {"enter": 0, "hold": 1, "pay": 2}
    s = Svg(900, 330)
    s.text(20, 28, "DB 프라이머리 정지 → 수동 승격: DB 장부 요청(초당 1건) — db-1 정지 요청 기준", 15, INK, weight="bold")
    p = Panel(s, 20, 150, 860, lanes, -10, 180, lane_h=32, label_w=110)
    events = [(4.7, "첫 실패", 0), (97.8, "사람 인지", 0), (135.4, "승격 시작", 1), (147.2, "승격 완료", 2),
              (158.0, "첫 결제 성공", 3), (166.0, "web-2 전환", 4)]
    for t, label, row in events:
        p.vline(t, f"{label} {t:g}초", INK2, row=row)
    with open(os.path.join(T, "s6-D1.dbledger.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            t = (int(r["ts_ms"]) - inj) / 1000
            if not -10 <= t <= 180 or r["step"] not in steps:
                continue
            i = steps[r["step"]]
            if r["code"] in ("200", "201"):
                s.dot(p.tx(t), p.ly(i), BLUE, 3)
            else:
                s.cross(p.tx(t), p.ly(i), RED, 3.5)
    p.axis(20)
    s.dot(30, 300, BLUE, 4)
    s.text(40, 304, "성공", 11, INK)
    s.cross(85, 300, RED, 4)
    s.text(95, 304, "실패 (선점 503)", 11, INK)
    s.text(20, 322, "원본: DB 장부 CSV(s6-D1), 승격 로그, 앱 전환 기록. 장애 중 대기열 진입(Redis)은 계속 성공, 선점에서 막혀 결제 시도 없음.", 11, INK2)
    s.save(os.path.join(OUT, "s1-db-failover.svg"))


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    web_pause()
    redis_r4()
    db_failover()
