# -*- coding: utf-8 -*-
"""把 docs/使用说明书/*.md 生成单文件 HTML（图片内嵌）和 PDF（用本机 Edge / Chrome 无界面打印）。

    python installer/make_manual.py [输出目录]        # 默认输出到 docs/使用说明书/

只用标准库。Markdown 只支持说明书里用到的写法：# 标题、段落、- / 1. 列表、表格、![说明](img/x.png)、
**粗体**、`代码`、``` 代码块、> 提示框、---。
"""
from __future__ import annotations

import base64
import html
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "docs" / "使用说明书"
DOCS = ["操作员使用说明书", "管理员使用说明书"]

CSS = """
@page { size: A4; margin: 16mm 14mm 16mm 14mm; }
body { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", sans-serif; color: #1F2937;
       font-size: 11pt; line-height: 1.65; max-width: 980px; margin: 0 auto; padding: 24px; }
h1 { font-size: 22pt; color: #0A5F67; border-bottom: 3px solid #0E7C86; padding-bottom: 6px; margin-top: 0; }
h2 { font-size: 16pt; color: #0A5F67; margin-top: 30px; border-left: 5px solid #0E7C86; padding-left: 10px;
     page-break-after: avoid; }
h3 { font-size: 13pt; margin-top: 20px; page-break-after: avoid; }
p { margin: 6px 0 10px 0; }
figure { margin: 12px 0 18px 0; text-align: center; page-break-inside: avoid; }
figure img { max-width: 100%; max-height: 150mm; width: auto; border: 1px solid #D5DBE1; border-radius: 6px; box-shadow: 0 1px 4px rgba(0,0,0,.08); }
figcaption { font-size: 9.5pt; color: #6B7280; margin-top: 4px; }
table { border-collapse: collapse; width: 100%; margin: 8px 0 14px 0; font-size: 10.5pt; page-break-inside: avoid; }
th, td { border: 1px solid #D5DBE1; padding: 5px 8px; vertical-align: top; text-align: left; }
th { background: #EEF2F5; }
pre { background: #F3F5F7; border: 1px solid #D5DBE1; border-radius: 6px; padding: 8px 12px; font-size: 10pt;
      font-family: Consolas, "Cascadia Mono", monospace; page-break-inside: avoid; white-space: pre-wrap; }
td.num { width: 34px; text-align: center; }
.badge { display: inline-block; min-width: 20px; height: 20px; line-height: 20px; border-radius: 10px;
         background: #E11D48; color: white; font-weight: bold; font-size: 9.5pt; text-align: center; }
code { background: #F1F4F7; border-radius: 3px; padding: 1px 4px; font-family: Consolas, monospace; font-size: 10pt; }
blockquote { margin: 10px 0; padding: 8px 12px; background: #E3F2F3; border-left: 4px solid #0E7C86;
             border-radius: 4px; page-break-inside: avoid; }
blockquote.warn { background: #FEF3C7; border-left-color: #D97706; }
ul, ol { margin: 4px 0 10px 0; padding-left: 26px; }
li { margin: 2px 0; }
hr { border: none; border-top: 1px dashed #D5DBE1; margin: 22px 0; }
.toc { background: #F8FAFC; border: 1px solid #E5E9ED; border-radius: 6px; padding: 10px 18px; }
.toc a { color: #0A5F67; text-decoration: none; }
.cover-meta { color: #6B7280; font-size: 10pt; }
"""


def inline(s: str, base: Path) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\(\((\d+)\)\)", r'<span class="badge">\1</span>', s)      # ((3)) → 红色编号圆点
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', s)
    return s


def img_tag(alt: str, src: str, base: Path) -> str:
    p = (base / src)
    if p.exists():
        data = base64.b64encode(p.read_bytes()).decode("ascii")
        uri = f"data:image/png;base64,{data}"
    else:
        uri = src
    return f'<figure><img src="{uri}" alt="{html.escape(alt)}"><figcaption>{html.escape(alt)}</figcaption></figure>'


def convert(md: str, base: Path) -> str:
    lines = md.splitlines()
    out, i = [], 0
    toc = []
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            i += 1
            continue
        if s.startswith("```"):
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append("<pre>" + html.escape(chr(10).join(buf)) + "</pre>")
            continue
        m = re.match(r"^(#{1,3})\s+(.*)$", s)
        if m:
            lvl, text = len(m.group(1)), m.group(2)
            hid = f"s{len(toc)}"
            if lvl == 2:
                toc.append((hid, text))
            out.append(f'<h{lvl} id="{hid}">{inline(text, base)}</h{lvl}>')
            i += 1
            continue
        if s == "[目录]":
            out.append("<!--TOC-->")
            i += 1
            continue
        if s == "---":
            out.append("<hr>")
            i += 1
            continue
        m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", s)
        if m:
            out.append(img_tag(m.group(1), m.group(2), base))
            i += 1
            continue
        if s.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip()[1:].strip())
                i += 1
            cls = ' class="warn"' if buf and buf[0].startswith("注意") else ""
            out.append(f"<blockquote{cls}>" + "<br>".join(inline(b, base) for b in buf) + "</blockquote>")
            continue
        if s.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            head, body = rows[0], [r for r in rows[1:] if not all(re.match(r"^:?-+:?$", c) for c in r)]
            t = ["<table><thead><tr>" + "".join(f"<th>{inline(c, base)}</th>" for c in head) + "</tr></thead><tbody>"]
            for r in body:
                cells = []
                for j, c in enumerate(r):
                    if j == 0 and re.match(r"^\d+$", c):
                        cells.append(f'<td class="num"><span class="badge">{c}</span></td>')
                    else:
                        cells.append(f"<td>{inline(c, base)}</td>")
                t.append("<tr>" + "".join(cells) + "</tr>")
            t.append("</tbody></table>")
            out.append("".join(t))
            continue
        if re.match(r"^(-|\d+\.)\s+", s):
            ordered = bool(re.match(r"^\d+\.", s))
            tag = "ol" if ordered else "ul"
            items = []
            while i < len(lines) and re.match(r"^(-|\d+\.)\s+", lines[i].strip()):
                items.append(re.sub(r"^(-|\d+\.)\s+", "", lines[i].strip()))
                i += 1
            out.append(f"<{tag}>" + "".join(f"<li>{inline(x, base)}</li>" for x in items) + f"</{tag}>")
            continue
        buf = []
        while i < len(lines) and lines[i].strip() and not re.match(r"^(#|!\[|>|\||-\s|\d+\.\s|---$)", lines[i].strip()):
            buf.append(lines[i].strip())
            i += 1
        out.append("<p>" + inline(" ".join(buf), base) + "</p>")
    body = "\n".join(out)
    if toc:
        t = '<div class="toc"><b>目录</b><ul style="list-style:none;padding-left:8px">' + "".join(f'<li><a href="#{h}">{html.escape(x)}</a></li>' for h, x in toc) + "</ul></div>"
        body = body.replace("<!--TOC-->", t)
    return body


def browser() -> str:
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if Path(p).exists():
            return p
    return shutil.which("msedge") or shutil.which("chrome") or ""


def build(out_dir: Path) -> list:
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    for name in DOCS:
        src = SRC / f"{name}.md"
        if not src.exists():
            continue
        md = src.read_text(encoding="utf-8")
        title = next((l[2:].strip() for l in md.splitlines() if l.startswith("# ")), name)
        page = (f'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
                f"<style>{CSS}</style></head><body>{convert(md, SRC)}</body></html>")
        h = out_dir / f"{name}.html"
        h.write_text(page, encoding="utf-8")
        made.append(h)
        exe = browser()
        if exe:
            pdf = out_dir / f"{name}.pdf"
            tmp = out_dir / "_edge_profile"
            r = subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                                f"--user-data-dir={tmp}", f"--print-to-pdf={pdf}", h.resolve().as_uri()],
                               capture_output=True, timeout=180)
            shutil.rmtree(tmp, ignore_errors=True)
            if pdf.exists():
                made.append(pdf)
            else:
                print(f"[PDF] {name} 生成失败：{r.stderr[-300:]!r}")
        print("生成", ", ".join(p.name for p in made if p.stem == name))
    return made


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else SRC)
