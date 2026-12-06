#!/usr/bin/env python3
"""docs/REPORT.md → HTML → PDF (표준 라이브러리 + Edge headless). 추가 오픈소스 없음.

사용: python tools/md2pdf.py [입력=docs/REPORT.md] [출력=docs/REPORT.pdf] [--cover 표지.txt]
--cover: 제출용 표지 한 장을 맨 앞에 붙인다. 표지 파일은 한 줄에 한 항목(예: "학번: ...")이며,
개인정보가 들어가므로 저장소 밖에 두고 출력 PDF도 저장소 밖에 만든다. 본문은 표지 없는 PDF와 같다.
지원하는 Markdown: 제목(#~####), 문단, 굵게(**), 인라인 코드(`), 링크, 이미지(한 줄에 이미지만 있으면 번호 붙은 그림,
![설명](경로 "wide")면 가로 방향 쪽 한 장), 표(|), 목록(-, 1.; 들여쓰기 2단),
인용(>), 코드 블록(```), 가로줄(---), 앵커 줄(<a id="..."></a>, 다음 제목의 id가 됨). 리포트가 쓰는 범위만 다룬다.
이미지·링크 경로는 입력 파일 위치 기준이고, HTML을 입력과 같은 폴더에 임시로 만들어 상대 경로가 그대로 맞게 한다.
"""
import html
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ARGS = sys.argv[1:]
COVER = None
# 첫 장(제목·표지 표·목차) 뒤에서 쪽을 나눈다. 리포트 맨 앞에 표지 표가 있으면 첫 h2도 새 쪽에서 시작한다
FIRST_H2_BREAK = True
if "--cover" in ARGS:
    i = ARGS.index("--cover")
    COVER = os.path.abspath(ARGS[i + 1])
    del ARGS[i:i + 2]
SRC = os.path.abspath(ARGS[0] if len(ARGS) > 0 else os.path.join(ROOT, "docs", "REPORT.md"))
DST = os.path.abspath(ARGS[1] if len(ARGS) > 1 else os.path.splitext(SRC)[0] + ".pdf")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

CSS = """
@page { size: A4; margin: 16mm 15mm 17mm 15mm;
  @bottom-center { content: counter(page); font-family: 'Malgun Gothic', sans-serif; font-size: 8.5pt; color: #888; } }
@page wide { size: A4 landscape; margin: 12mm 14mm 14mm 14mm; }
body { font-family: 'Malgun Gothic', 'Apple SD Gothic Neo', 'Noto Sans KR', sans-serif; font-size: 9.8pt; line-height: 1.56;
  color: #1f2328; word-break: keep-all; overflow-wrap: anywhere; }
h1 { font-size: 20pt; line-height: 1.35; margin: 0 0 10pt; color: #0b3d75; }
h2 { font-size: 16pt; margin: 0 0 10pt; padding: 6pt 10pt; color: #fff; background: #1f5fa8; border-radius: 3pt;
  break-before: page; break-after: avoid; }
h2.first { break-before: auto; }
h3 { font-size: 12.5pt; margin: 18pt 0 6pt; padding: 1pt 0 2pt 8pt; border-left: 4px solid #1f5fa8; color: #0b3d75;
  break-after: avoid; }
h4 { font-size: 10.8pt; margin: 12pt 0 4pt; color: #1f5fa8; break-after: avoid; }
p { margin: 4pt 0 6pt; }
strong { color: #0b2a4f; }
table { border-collapse: collapse; width: 100%; margin: 7pt 0 11pt; font-size: 8.9pt; line-height: 1.48; break-inside: auto; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
th, td { border: 1px solid #d0d7de; padding: 4pt 6pt; vertical-align: top; text-align: left; }
th { background: #e8f0fa; color: #0b3d75; font-weight: 700; }
tbody tr:nth-child(even) td { background: #f7f9fc; }
code { font-family: Consolas, 'D2Coding', monospace; font-size: 8.8pt; background: #eef1f4; padding: 0.5pt 3pt; border-radius: 2pt; }
pre { background: #f6f8fa; border: 1px solid #d0d7de; border-radius: 3pt; padding: 8pt 10pt; font-size: 8.6pt; line-height: 1.45;
  white-space: pre-wrap; break-inside: avoid; }
pre code { background: none; padding: 0; }
blockquote { margin: 8pt 0 10pt; padding: 6pt 10pt; border-left: 4px solid #5b9bd5; color: #24364a; background: #eef5fc;
  border-radius: 0 3pt 3pt 0; }
figure { margin: 10pt 0 14pt; text-align: center; break-inside: avoid; }
figure img { display: block; margin: 0 auto; max-width: 100%; max-height: 112mm; }
figure.shot img { width: auto; height: auto; border: 1px solid #c8d1dc; }
figure.diagram img { width: 100%; height: auto; }
figure.wide, .widepage { page: wide; margin: 0; }
figure.wide img { width: auto; max-height: 168mm; }
.widepage figure.wide img { max-height: 148mm; }
.widepage.withtext figure.wide img { max-height: 118mm; }
.widepage h3 { margin-top: 0; }
.widepage h2 + h3 { margin-top: 10pt; }
figure.diagram.wide img { width: 100%; }
.keep { break-inside: avoid; }
figcaption { margin-top: 5pt; font-size: 9pt; color: #555; }
figcaption b { color: #1f5fa8; }
img { max-width: 100%; }
ul, ol { margin: 4pt 0 8pt 0; padding-left: 20pt; }
li { margin: 2pt 0; }
li::marker { color: #1f5fa8; }
hr { display: none; }  /* 리포트의 ---는 장 사이 구분용이고 장(h2)은 새 쪽에서 시작하므로 PDF에서는 빈 쪽만 만든다 */
a { color: #1a5fb4; text-decoration: none; }
.cover { break-after: page; text-align: center; padding-top: 70mm; }
.cover h1 { font-size: 22pt; margin-bottom: 30mm; }
.cover p { font-size: 13pt; margin: 4mm 0; }
"""


def inline(s):
    """링크·이미지를 먼저 떼어 낸 뒤(링크 글자 안에 `코드`가 있어도 되게) 나머지를 처리한다"""
    out, i = [], 0
    for m in re.finditer(r"(!?)\[((?:[^\]`]|`[^`]*`)*)\]\(([^)\s]+)\)", s):
        out.append(code_split(s[i:m.start()]))
        if m.group(1):
            out.append(f'<img src="{html.escape(m.group(3))}" alt="{html.escape(m.group(2))}">')
        else:
            out.append(f'<a href="{html.escape(m.group(3))}">{code_split(m.group(2))}</a>')
        i = m.end()
    out.append(code_split(s[i:]))
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", "".join(out))  # 굵게는 코드·링크를 넘어 걸칠 수 있어 마지막에


def code_split(s):
    out, i = [], 0
    for m in re.finditer(r"`([^`]+)`", s):
        out.append(fmt(s[i:m.start()]))
        out.append("<code>" + html.escape(m.group(1)) + "</code>")
        i = m.end()
    out.append(fmt(s[i:]))
    return "".join(out)


def fmt(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"\\\*", "*", s)
    return s


def cells(line):
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    parts, cur, code = [], "", False
    for ch in line:
        if ch == "`":
            code = not code
        if ch == "|" and not code:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts]


def convert(md):
    lines = md.split("\n")
    out, i, h2_seen = [], 0, False
    para = []
    fig_no = [0]
    anchor = [None]  # <a id> 줄에서 받아 다음 제목에 붙일 id

    def flush():
        if para:
            out.append("<p>" + "<br>".join(inline(x) for x in para) + "</p>")
            para.clear()

    while i < len(lines):
        ln = lines[i]
        if ln.startswith("```"):
            flush()
            j = i + 1
            buf = []
            while j < len(lines) and not lines[j].startswith("```"):
                buf.append(lines[j])
                j += 1
            out.append("<pre><code>" + html.escape("\n".join(buf)) + "</code></pre>")
            i = j + 1
            continue
        am = re.match(r'^<a id="([^"]+)"></a>\s*$', ln.strip())
        if am:  # 목차 링크용 앵커 줄: 글자로 찍지 않고 바로 다음 제목의 id로 붙인다(쪽 나눔 뒤로 함께 가게)
            flush()
            anchor[0] = am.group(1)
            i += 1
            continue
        m = re.match(r"^(#{1,4}) (.*)$", ln)
        if m:
            flush()
            n = len(m.group(1))
            cls = ""
            if n == 2 and not h2_seen and not FIRST_H2_BREAK:
                cls, h2_seen = ' class="first"', True
            idattr = f' id="{html.escape(anchor[0])}"' if anchor[0] else ""
            anchor[0] = None
            out.append(f"<h{n}{cls}{idattr}>{inline(m.group(2))}</h{n}>")
            i += 1
            continue
        fm = re.match(r'^!\[([^\]]*)\]\(([^)\s]+)(?: "(wide)")?\)\s*$', ln.strip())
        if fm:  # 한 줄에 이미지만 있으면 번호 붙은 그림으로 크게 넣는다
            flush()
            fig_no[0] += 1
            kind = "diagram" if fm.group(2).lower().endswith(".svg") else "shot"
            if fm.group(3):  # ![설명](경로 "wide"): 가로로 긴 그림은 가로 방향 쪽 한 장에 크게
                kind += " wide"
            out.append(f'<figure class="{kind}"><img src="{html.escape(fm.group(2))}" alt="{html.escape(fm.group(1))}">'
                       f"<figcaption><b>그림 {fig_no[0]}.</b> {inline(fm.group(1))}</figcaption></figure>")
            i += 1
            continue
        if ln.strip() == "<br>":  # 표지 여백용 빈 줄
            flush()
            out.append("<br>")
            i += 1
            continue
        if ln.strip() == "---":
            flush()
            out.append("<hr>")
            i += 1
            continue
        if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|?\s*$", lines[i + 1]):
            flush()
            head = cells(ln)
            rows = []
            j = i + 2
            while j < len(lines) and lines[j].startswith("|"):
                rows.append(cells(lines[j]))
                j += 1
            t = ["<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr></thead><tbody>"]
            for r in rows:
                t.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>")
            out.append("".join(t) + "</tbody></table>")
            i = j
            continue
        if ln.startswith(">"):
            flush()
            buf = []
            while i < len(lines) and lines[i].startswith(">"):
                buf.append(lines[i][1:].strip())
                i += 1
            out.append("<blockquote>" + "<br>".join(inline(x) for x in buf) + "</blockquote>")
            continue
        if re.match(r"^\s*([-*]|\d+\.) ", ln):
            flush()
            i = list_block(lines, i, out)
            continue
        if ln.strip() == "":
            flush()
            i += 1
            continue
        para.append(ln.strip())
        i += 1
    flush()
    return "\n".join(keep_with_next(out))


def keep_with_next(out):
    """소제목(h3·h4, 굵은 글씨로 시작하는 짧은 문단)이 쪽 끝에 홀로 남지 않게 다음 블록과 묶는다.
    다음 블록이 긴 표·가로 쪽 그림·다른 제목이면 묶지 않는다(통째로 넘어가 빈 곳이 커지므로)."""
    res, i = [], 0
    while i < len(out):
        cur = out[i]
        head = cur.startswith(("<h3", "<h4")) or re.fullmatch(r"<p><strong>[^<]{1,60}</strong>[^<]{0,40}</p>", cur)
        if head and i + 1 < len(out):
            nxt = out[i + 1]
            long_table = (nxt.startswith("<table") and nxt.count("<tr>") > 9) or nxt.count("<li>") > 15  # 긴 목록(목차 등)도 묶지 않음
            if ' wide"' in nxt[:40]:  # 가로 쪽 그림이면 소제목도 그 쪽으로 함께 옮긴다
                # 바로 앞이 장 제목(h2)뿐이면 그것도 함께(장 제목만 있는 빈 쪽 방지)
                pre = res.pop() if res and res[-1].startswith("<h2") else ""
                # 그림 뒤 짧은 설명(다음 제목 전까지, 글자 수 제한)도 같은 가로 쪽에 둔다(몇 줄짜리 빈 쪽 방지)
                j, tail = i + 2, []
                while (j < len(out) and out[j].startswith(("<p>", "<ul>", "<ol>", "<blockquote>"))
                       and len(re.sub(r"<[^>]+>", "", "".join(tail + [out[j]]))) <= 700):
                    tail.append(out[j])
                    j += 1
                cls = "widepage withtext" if tail else "widepage"
                res.append(f'<div class="{cls}">{pre}{cur}{nxt}{"".join(tail)}</div>')
                i = j
                continue
            if not (long_table or nxt.startswith(("<h2", "<h3"))):
                res.append(f'<div class="keep">{cur}{nxt}</div>')
                i += 2
                continue
        res.append(cur)
        i += 1
    return res


def list_block(lines, i, dest):
    """목록 하나를 한 덩어리 문자열로 dest에 넣는다(keep_with_next가 블록 단위로 묶을 수 있게)"""
    out = []
    i = _list_items(lines, i, out)
    dest.append("".join(out))
    return i


def _list_items(lines, i, out):
    stack = []  # (indent, tag)
    while i < len(lines):
        m = re.match(r"^(\s*)([-*]|\d+\.) (.*)$", lines[i])
        if not m:
            if lines[i].strip() == "" or not lines[i].startswith(" "):
                break
            out.append(" " + inline(lines[i].strip()))
            i += 1
            continue
        ind = len(m.group(1))
        tag = "ol" if m.group(2)[0].isdigit() else "ul"
        if not stack or ind > stack[-1][0]:
            out.append(f"<{tag}>")
            stack.append((ind, tag))
        else:
            while stack and ind < stack[-1][0]:
                out.append(f"</li></{stack.pop()[1]}>")
            out.append("</li>")
        out.append("<li>" + inline(m.group(3)))
        i += 1
    while stack:
        out.append(f"</li></{stack.pop()[1]}>")
    return i


def main():
    with open(SRC, encoding="utf-8") as f:
        md = f.read()
    body = convert(md)
    title = re.search(r"^# (.*)$", md, re.M)
    if COVER:
        with open(COVER, encoding="utf-8") as f:
            lines = [x.strip() for x in f if x.strip()]
        body = ('<div class="cover"><h1>' + inline(title.group(1) if title else "REPORT") + "</h1>"
                + "".join(f"<p>{html.escape(x)}</p>" for x in lines) + "</div>" + body)
    page = (f'<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>{html.escape(title.group(1) if title else "REPORT")}'
            f"</title><style>{CSS}</style></head><body>{body}</body></html>")
    tmp = os.path.join(os.path.dirname(SRC), "_report_print.html")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    if os.path.exists(DST):
        try:
            os.remove(DST)  # 다른 프로그램이 열고 있으면 Edge가 조용히 실패하므로 먼저 지워 확인한다
        except OSError:
            sys.exit(f"출력 파일을 지울 수 없음(다른 프로그램에서 열려 있음?): {DST}")
    try:
        subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={DST}",
                        "file:///" + tmp.replace("\\", "/")], check=True, capture_output=True, timeout=180)
    finally:
        os.remove(tmp)
    if not os.path.exists(DST):
        sys.exit("PDF가 만들어지지 않음 (Edge 실행 확인)")
    print("저장:", os.path.relpath(DST, ROOT), os.path.getsize(DST), "bytes")


if __name__ == "__main__":
    main()
