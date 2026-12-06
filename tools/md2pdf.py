#!/usr/bin/env python3
"""docs/REPORT.md → HTML → PDF (표준 라이브러리 + Edge headless). 추가 오픈소스 없음.

사용: python tools/md2pdf.py [입력=docs/REPORT.md] [출력=docs/REPORT.pdf] [--cover 표지.txt]
--cover: 제출용 표지 한 장을 맨 앞에 붙인다. 표지 파일은 한 줄에 한 항목(예: "학번: ...")이며,
개인정보가 들어가므로 저장소 밖에 두고 출력 PDF도 저장소 밖에 만든다. 본문은 표지 없는 PDF와 같다.
지원하는 Markdown: 제목(#~####), 문단, 굵게(**), 인라인 코드(`), 링크, 이미지, 표(|), 목록(-, 1.; 들여쓰기 2단),
인용(>), 코드 블록(```), 가로줄(---). 리포트가 쓰는 범위만 다룬다.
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
if "--cover" in ARGS:
    i = ARGS.index("--cover")
    COVER = os.path.abspath(ARGS[i + 1])
    del ARGS[i:i + 2]
SRC = os.path.abspath(ARGS[0] if len(ARGS) > 0 else os.path.join(ROOT, "docs", "REPORT.md"))
DST = os.path.abspath(ARGS[1] if len(ARGS) > 1 else os.path.splitext(SRC)[0] + ".pdf")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

CSS = """
@page { size: A4; margin: 16mm 14mm 16mm 14mm; }
body { font-family: 'Malgun Gothic', 'Apple SD Gothic Neo', 'Noto Sans KR', sans-serif; font-size: 9.6pt; line-height: 1.55; color: #191919; }
h1 { font-size: 18pt; margin: 0 0 6pt; }
h2 { font-size: 14pt; margin: 18pt 0 6pt; padding-bottom: 3pt; border-bottom: 1.5px solid #257de0; break-before: page; }
h2.first { break-before: auto; }
h3 { font-size: 11.5pt; margin: 12pt 0 4pt; }
h4 { font-size: 10pt; margin: 10pt 0 3pt; }
p { margin: 4pt 0; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0; font-size: 8.6pt; break-inside: auto; }
tr { break-inside: avoid; }
th, td { border: 1px solid #c9c9c9; padding: 3pt 5pt; vertical-align: top; text-align: left; }
th { background: #eef3fa; }
code { font-family: Consolas, 'D2Coding', monospace; font-size: 8.6pt; background: #f2f2f2; padding: 0 2pt; border-radius: 2pt; }
pre { background: #f6f6f6; border: 1px solid #e0e0e0; padding: 6pt; font-size: 8.4pt; white-space: pre-wrap; break-inside: avoid; }
pre code { background: none; padding: 0; }
blockquote { margin: 6pt 0; padding: 4pt 8pt; border-left: 3px solid #c9c9c9; color: #444; background: #fafafa; }
img { max-width: 100%; break-inside: avoid; }
td img { max-width: 100%; }
ul, ol { margin: 3pt 0 3pt 16pt; padding: 0; }
li { margin: 1.5pt 0; }
hr { border: none; border-top: 1px solid #ddd; margin: 10pt 0; }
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
        m = re.match(r"^(#{1,4}) (.*)$", ln)
        if m:
            flush()
            n = len(m.group(1))
            cls = ""
            if n == 2 and not h2_seen:
                cls, h2_seen = ' class="first"', True
            out.append(f"<h{n}{cls}>{inline(m.group(2))}</h{n}>")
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
    return "\n".join(out)


def list_block(lines, i, out):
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
    try:
        subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={DST}",
                        "file:///" + tmp.replace("\\", "/")], check=True, capture_output=True, timeout=180)
    finally:
        os.remove(tmp)
    print("저장:", os.path.relpath(DST, ROOT), os.path.getsize(DST), "bytes")


if __name__ == "__main__":
    main()
