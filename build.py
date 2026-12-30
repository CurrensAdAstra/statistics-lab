#!/usr/bin/env python3
"""Statistics Lab 사이트 생성기.

content/wNN.md  →  docs/ (HTML 쪽 + JupyterLite 노트북)

  .venv/bin/python build.py --check w03      # 3주차 노트북만 실행해 오류·경고 확인
  .venv/bin/python build.py                  # 전체: 노트북 실행 + HTML 생성
  .venv/bin/python build.py --lite           # JupyterLite(docs/lite)를 지우고 처음부터 다시 빌드

원고 형식은 content/AUTHORING.md 참고.
"""
import argparse
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

import nbformat
from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook, new_output

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
OUT = ROOT / "docs"
NB_SRC = ROOT / "build" / "notebooks"
CACHE = ROOT / "build" / "cache"

SITE = "Statistics Lab"
SUBTITLE = "파이썬으로 배우는 통계학"
PARTS = [
    ("1", "Part I · 데이터와 기술통계"),
    ("2", "Part II · 확률과 분포"),
    ("3", "Part III · 표본과 추정"),
    ("4", "Part IV · 가설검정"),
    ("5", "Part V · 회귀와 모형"),
    ("6", "종합 실습"),
]
KERNEL = {"kernelspec": {"display_name": "Python (Pyodide)", "language": "python", "name": "python"},
          "language_info": {"name": "python"}}
SLOW_SECONDS = 6.0
# 모든 노트북의 첫 코드 셀 머리. 브라우저(Pyodide)의 matplotlib 이 수식 글자(로그 축 눈금 등)를 그릴 때
# 내는 내부 DeprecationWarning 이 빨간 글씨로 보이지 않게 한다.
PRELUDE = ("# 준비: 이 주차의 공통 코드 — 가장 먼저 실행한다\n"
           "import warnings\n"
           "warnings.filterwarnings(\"ignore\", category=DeprecationWarning)   # 브라우저 matplotlib 의 내부 경고 숨김\n\n")


# ---------------------------------------------------------------- 원고 읽기

def split_cells(lines):
    """마크다운 줄들을 (kind, text) 셀 목록으로 나눈다. ```python 울타리는 코드 셀."""
    cells, buf, code = [], [], None
    def flush():
        text = "\n".join(buf).strip("\n")
        if text.strip():
            cells.append(("markdown", text))
        buf.clear()
    for line in lines:
        if code is None and line.strip() == "```python":
            flush()
            code = []
        elif code is not None and line.strip() == "```":
            cells.append(("code", "\n".join(code).strip("\n")))
            code = None
        elif code is not None:
            code.append(line)
        else:
            buf.append(line)
    if code is not None:
        raise ValueError("닫히지 않은 ```python 울타리")
    flush()
    return cells


def parse_week(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:
        raise ValueError(f"{path.name}: 머리말(--- … ---)이 없다")
    meta = {}
    for line in m.group(1).splitlines():
        if line.strip():
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    for key in ("week", "title", "part", "tag", "summary", "slug"):
        if key not in meta:
            raise ValueError(f"{path.name}: 머리말에 {key} 가 없다")

    sections, cur, fenced = [], None, False
    for line in m.group(2).splitlines():
        if line.strip().startswith("```"):
            fenced = not fenced
        if not fenced and re.match(r"## (common|goals|review|step:)", line):
            cur = [line[3:].strip(), []]
            sections.append(cur)
        elif cur is not None:
            cur[1].append(line)

    w = {"id": path.stem, "n": int(meta["week"]), **meta, "common": "", "goals": [], "steps": [], "review": None}
    for head, lines in sections:
        if head == "common":
            code = [c for k, c in split_cells(lines) if k == "code"]
            w["common"] = "\n\n".join(code)
        elif head == "goals":
            w["goals"] = [l[2:].strip() for l in lines if l.startswith("- ")]
        elif head.startswith("step:"):
            desc = []
            while lines and (lines[0].startswith(">") or not lines[0].strip()):
                l = lines.pop(0)
                if l.startswith(">"):
                    desc.append(l[1:].strip())
            w["steps"].append({"title": head[5:].strip(), "desc": " ".join(desc), "cells": split_cells(lines)})
        elif head == "review":
            w["review"] = parse_review(lines, path.name)
    if not w["steps"] or not w["review"]:
        raise ValueError(f"{path.name}: step 과 review 구역이 필요하다")
    return w


def parse_review(lines, name):
    r = {"points": [], "task": "", "quiz": [], "deep_title": "", "deep": [], "myths": [], "more": []}
    part, block = None, None
    for line in lines:
        if part == "깊이 보기" and line.strip() == "```":   # 식을 줄 그대로 보여 주는 울타리
            if block is None:
                block = []
            else:
                r["deep"].append(("pre", "\n".join(block)))
                block = None
            continue
        if block is not None:
            block.append(line)
            continue
        if line.startswith("### "):
            part = line[4:].strip()
            if part.startswith("깊이 보기"):
                part, _, r["deep_title"] = (x.strip() for x in part.partition("·"))
            continue
        s = line.strip()
        if not s:
            continue
        if part == "핵심 정리" and s.startswith("- "):
            r["points"].append(s[2:])
        elif part == "제출 실습":
            r["task"] = (r["task"] + " " + s).strip()
        elif part == "깊이 보기":
            r["deep"].append(("p", s))
        elif part == "흔한 오해" and s.startswith("- "):
            r["myths"].append(s[2:])
        elif part in ("확인 문제", "심화 문제"):
            quiz = r["quiz" if part == "확인 문제" else "more"]
            if s.startswith("Q:"):
                quiz.append([s[2:].strip(), ""])
            elif s.startswith("A:") and quiz:
                quiz[-1][1] = s[2:].strip()
            elif quiz:
                quiz[-1][1] += " " + s
    if block is not None:
        raise ValueError(f"{name}: 깊이 보기의 울타리가 닫히지 않았다")
    if not (r["points"] and r["task"] and r["quiz"]):
        raise ValueError(f"{name}: review 에 핵심 정리·제출 실습·확인 문제가 모두 있어야 한다")
    return r


# ---------------------------------------------------------------- 노트북

def step_notebook(w, i):
    s = w["steps"][i]
    cells = [new_markdown_cell(f"# {w['n']}주차 {i + 1}단계 · {s['title']}\n\n{s['desc']}")]
    if w["common"]:
        cells.append(new_code_cell(PRELUDE + w["common"]))
    cells += [new_markdown_cell(t) if k == "markdown" else new_code_cell(t) for k, t in s["cells"]]
    return new_notebook(cells=cells, metadata=KERNEL)


def full_notebook(w, step_nbs):
    cells = [new_markdown_cell(f"# {w['n']}주차. {w['title']}\n\n{w['summary']}")]
    if w["common"]:
        cells.append(new_code_cell(PRELUDE + w["common"]))
    for i, (s, nb) in enumerate(zip(w["steps"], step_nbs)):
        cells.append(new_markdown_cell(f"## {i + 1}단계 · {s['title']}\n\n{s['desc']}"))
        cells += nb.cells[2 if w["common"] else 1:]
    points = "\n".join(f"- {p}" for p in w["review"]["points"])
    cells.append(new_markdown_cell(f"## 마무리\n\n{points}"))
    return new_notebook(cells=cells, metadata=KERNEL)


def execute(nb, label):
    """노트북을 실행해 출력을 채운다. (문제 목록, 걸린 시간)을 돌려준다. 코드가 같으면 캐시를 쓴다."""
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    codes = [c.source for c in nb.cells if c.cell_type == "code"]
    key = hashlib.sha1(json.dumps(codes, ensure_ascii=False).encode()).hexdigest()
    cached = CACHE / f"{key}.json"
    code_cells = [c for c in nb.cells if c.cell_type == "code"]
    if cached.exists():
        data = json.loads(cached.read_text())
        for c, outs in zip(code_cells, data["outputs"]):
            c.outputs = [nbformat.from_dict(o) for o in outs]
        return data["problems"], data["seconds"]

    problems, t0 = [], time.time()
    client = NotebookClient(nb, timeout=120, kernel_name="python3", resources={"metadata": {"path": str(ROOT / "build")}})
    try:
        client.execute()
    except CellExecutionError as e:
        problems.append(f"{label}: 실행 오류\n{str(e)[-1500:]}")
    seconds = time.time() - t0
    for n, c in enumerate(code_cells):
        c.pop("execution_count", None)
        c["execution_count"] = None
        for o in c.outputs:
            o.pop("execution_count", None)
            if o.get("output_type") == "stream" and o.get("name") == "stderr":
                problems.append(f"{label}: 코드 셀 {n}의 경고/stderr\n{o['text'][-600:]}")
        c.outputs = [o for o in c.outputs if not (o.get("output_type") == "stream" and o.get("name") == "stderr")]
        if n > 0 and not c.outputs:
            problems.append(f"{label}: 코드 셀 {n}에 출력이 없다 (print 나 plt.show() 로 결과를 보여 줄 것)")
    for c in nb.cells:
        c.metadata.pop("execution", None)
    if seconds > SLOW_SECONDS + 3:   # 커널 시동 약 2~3초 포함
        problems.append(f"{label}: 실행이 {seconds:.1f}초 걸린다 — 브라우저(Pyodide)에서는 훨씬 느리다. 반복 횟수를 줄일 것")
    if not any("실행 오류" in p for p in problems):
        CACHE.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps({"outputs": [c.outputs for c in code_cells], "problems": problems, "seconds": seconds}))
    return problems, seconds


def build_notebooks(w, verbose=True):
    """주차의 단계별·전체 노트북을 build/notebooks/wNN/ 에 쓴다."""
    problems, step_nbs = [], []
    d = NB_SRC / w["id"]
    d.mkdir(parents=True, exist_ok=True)
    for i in range(len(w["steps"])):
        nb = step_notebook(w, i)
        p, sec = execute(nb, f"{w['id']} {i + 1}단계")
        problems += p
        if verbose:
            print(f"  {w['id']} {i + 1}단계  {sec:5.1f}s  {'문제 ' + str(len(p)) if p else 'ok'}", flush=True)
        nbformat.write(nb, d / f"step{i + 1}.ipynb")
        step_nbs.append(nb)
    nbformat.write(full_notebook(w, step_nbs), d / f"{w['slug']}.ipynb")
    return problems


# ---------------------------------------------------------------- HTML

def esc(s):
    return html.escape(s, quote=True)


def inline(s):
    """`코드` 와 **굵게** 만 지원하는 한 줄 서식."""
    s = esc(s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)


FAVICON = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' "
           "rx='7' fill='%234338ca'/%3E%3Ctext x='16' y='23' text-anchor='middle' font-family='Georgia,serif' font-style='italic' "
           "font-size='20' font-weight='700' fill='%23ffffff'%3E%CF%83%3C/text%3E%3C/svg%3E")


def page(title, weeks, body, current=None):
    toc = "\n".join(
        f'          <li><a href="{w["id"]}.html"{" aria-current=\"page\"" if w["id"] == current else ""}>'
        f'<span class="toc-num">{w["n"]}</span><span>{esc(w["title"])}</span></a></li>' for w in weeks)
    nav = "\n".join(
        f'        <a href="{w["id"]}.html"{" aria-current=\"page\"" if w["id"] == current else ""} '
        f'title="{esc(w["tag"])} · {esc(w["title"])}">{w["n"]}</a>' for w in weeks)
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)}</title>
  <link rel="icon" href="{FAVICON}">
  <link rel="stylesheet" href="css/style.css">
</head>
<body>
  <div class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="index.html"><span class="logo" aria-hidden="true">σ</span><span>{SITE}</span></a>
      <details class="toc">
        <summary><span class="toc-num">목차</span><span class="toc-title">{SUBTITLE} · {len(weeks)}주</span><span class="toc-caret" aria-hidden="true">▾</span></summary>
        <ol class="toc-menu">
{toc}
        </ol>
      </details>
      <nav class="chapnav" aria-label="주차 바로가기">
{nav}
      </nav>
    </div>
  </div>

  <div class="page">
{body}
  </div>
</body>
</html>
"""


def part_name(w):
    return dict(PARTS)[w["part"]]


def week_pager(weeks, k):
    a = []
    if k > 0:
        a.append(f'<a class="prev" href="{weeks[k - 1]["id"]}.html">← {weeks[k - 1]["n"]}주차</a>')
    if k + 1 < len(weeks):
        a.append(f'<a class="next" href="{weeks[k + 1]["id"]}.html">{weeks[k + 1]["n"]}주차 →</a>')
    return f'<nav class="pager" aria-label="주차 이동">{" ".join(a)}</nav>'


def week_pages(w):
    """[(파일, 탭 이름, 제목)] — 개요, 단계들, 정리."""
    pages = [(f"{w['id']}.html", "개요", w["title"])]
    pages += [(f"{w['id']}-{i + 1}.html", f"{i + 1}단계", s["title"]) for i, s in enumerate(w["steps"])]
    pages.append((f"{w['id']}-review.html", "정리", "핵심 정리와 확인 문제"))
    return pages


def head(w, weeks, k, eyebrow, pos, h1, lead):
    tabs = "\n".join(
        f'        <li><a href="{f}"{" aria-current=\"page\"" if j == pos else ""} title="{esc(t)}">{name}</a></li>'
        for j, (f, name, t) in enumerate(week_pages(w)))
    return f"""    <header class="page-head">
      <div class="page-head-top">
        <span class="eyebrow">{esc(eyebrow)}</span>
        {week_pager(weeks, k)}
      </div>
      <ol class="stepnav" aria-label="{w['n']}주차 안에서 이동">
{tabs}
      </ol>
      <h1>{esc(h1)}</h1>
      <div class="lead"><p>{inline(lead)}</p></div>
    </header>
"""


def lite_url(app, path):
    return f"lite/{app}/index.html?path={quote(path, safe='')}"


def render_week(w, weeks, k):
    pages = week_pages(w)
    n_steps = len(w["steps"])
    out = {}

    # 개요
    goals = ""
    if w["goals"]:
        goals = "      <h2>학습 목표</h2>\n      <ul>\n" + "\n".join(f"        <li>{inline(g)}</li>" for g in w["goals"]) + "\n      </ul>\n"
    items = "\n".join(
        f'        <li><a href="{w["id"]}-{i + 1}.html">{i + 1}단계 · {esc(s["title"])}</a><p>{inline(s["desc"])}</p></li>'
        for i, s in enumerate(w["steps"]))
    full = f"{w['id']}/{w['slug']}.ipynb"
    body = head(w, weeks, k, f"{w['n']}주차 · {part_name(w)} · {w['tag']}", 0, w["title"], w["summary"]) + f"""
    <article class="notes narrow">
{goals}      <h2>실습 단계</h2>
      <p>한 쪽에 한 단계씩 실행한다. 각 단계의 노트북은 그 단계만으로 처음부터 끝까지 실행된다.</p>
      <ol class="step-list">
{items}
        <li><a href="{w['id']}-review.html">정리 · 핵심 정리와 확인 문제</a><p>핵심 정리를 읽고 제출 실습과 확인 문제를 푼다.</p></li>
      </ol>
      <p class="hero-actions">
        <a class="btn primary" href="{w['id']}-1.html">1단계 시작 →</a>
        <a class="btn" href="{lite_url('lab', full)}" target="_blank" rel="noopener">전체 노트북을 JupyterLab으로 열기 ↗</a>
        <a class="btn" href="lite/files/{full}" download>.ipynb 받기</a>
      </p>
    </article>"""
    out[pages[0][0]] = page(f"{w['n']}주차 · {w['title']} — {SITE}", weeks, body, w["id"])

    # 단계
    for i, s in enumerate(w["steps"]):
        prev_f, prev_name, _ = pages[i]
        next_f, next_name, _ = pages[i + 2]
        nb_path = f"{w['id']}/step{i + 1}.ipynb"
        jump = f'<a href="{prev_f}">← {prev_name}</a> <a href="{next_f}">{next_name} →</a>'
        body = head(w, weeks, k, f"{w['n']}주차 · {i + 1}단계 / {n_steps}단계 · {w['title']}", i + 1, s["title"], s["desc"]) + f"""
    <main>
      <section class="machine">
        <div class="toolbar">
          <a class="btn small" href="{lite_url('lab', nb_path)}" target="_blank" rel="noopener">새 탭에서 크게 열기 ↗</a>
          <a class="btn small" href="lite/files/{nb_path}" download="{w['id']}-step{i + 1}.ipynb">.ipynb 받기</a>
          <nav class="pager step-jump" aria-label="단계 이동">{jump}</nav>
        </div>
        <div class="term-window">
          <div class="term-bar" aria-hidden="true"><span class="dots"><i></i><i></i><i></i></span><span>{nb_path} · {i + 1}단계 · JupyterLite — 내 브라우저 안에서 실행된다</span></div>
          <iframe class="nb-frame" src="{lite_url('notebooks', nb_path)}" title="노트북 — {esc(s['title'])}" loading="lazy"></iframe>
        </div>
        <div class="hint">
          <p>노트북에는 미리 실행한 결과가 들어 있다. 위에서부터 셀을 하나씩 <code>Shift+Enter</code>로 실행하거나, 노트북 도구 막대의 <code>▶▶</code>(커널 다시 시작 후 모두 실행)를 누른다. 값을 바꿔 다시 실행해 결과가 어떻게 달라지는지 본다.</p>
          <p>첫 실행 때는 파이썬 실행 환경(Pyodide)과 numpy·scipy·matplotlib를 내려받느라 시간이 더 걸린다. 고친 노트북은 자기 브라우저 저장소에만 남는다.</p>
        </div>
      </section>
    </main>
    <nav class="step-foot" aria-label="이전·다음"><a class="btn prev" href="{prev_f}">← {prev_name}</a><a class="btn primary next" href="{next_f}">{next_name} →</a></nav>"""
        out[pages[i + 1][0]] = page(f"{w['n']}주차 {i + 1}단계 · {s['title']} — {SITE}", weeks, body, w["id"])

    # 정리
    r = w["review"]
    def questions(items):
        return "\n".join(f"      <details><summary>{j + 1}. {inline(q)}</summary><p>{inline(a)}</p></details>"
                         for j, (q, a) in enumerate(items))
    points = "\n".join(f"        <li>{inline(p)}</li>" for p in r["points"])
    quiz = questions(r["quiz"])
    extra = ""
    if r["deep"]:
        extra += f"\n      <h2>깊이 보기 · {inline(r['deep_title'])}</h2>\n" + "\n".join(
            f"      <pre><code>{esc(t)}</code></pre>" if k == "pre" else f"      <p>{inline(t)}</p>" for k, t in r["deep"])
    if r["myths"]:
        extra += "\n      <h2>흔한 오해</h2>\n      <ul>\n" + "\n".join(f"        <li>{inline(m)}</li>" for m in r["myths"]) + "\n      </ul>"
    if r["more"]:
        extra += "\n      <h2>심화 문제</h2>\n" + questions(r["more"])
    if k + 1 < len(weeks):
        nxt = f'<a class="btn primary next" href="{weeks[k + 1]["id"]}.html">{weeks[k + 1]["n"]}주차 →</a>'
    else:
        nxt = '<a class="btn primary next" href="index.html">처음으로 →</a>'
    body = head(w, weeks, k, f"{w['n']}주차 · 정리 · {w['title']}", n_steps + 1, "핵심 정리와 확인 문제", w["summary"]) + f"""
    <article class="notes narrow">
      <h2>핵심 정리</h2>
      <ul>
{points}
      </ul>
      <h2>제출 실습</h2>
      <p>{inline(r['task'])}</p>
      <h2>확인 문제</h2>
{quiz}{extra}
    </article>
    <nav class="step-foot" aria-label="이전·다음"><a class="btn prev" href="{pages[-2][0]}">← {pages[-2][1]}</a>{nxt}</nav>"""
    out[pages[-1][0]] = page(f"{w['n']}주차 정리 — {SITE}", weeks, body, w["id"])
    return out


def render_index(weeks):
    blocks = []
    for key, name in PARTS:
        cards = "\n".join(f"""        <a class="chap-card" href="{w['id']}.html">
          <div class="chap-card-top">
            <span class="chap-num">{w['n']}주차</span>
            <span class="chap-tag">{esc(w['tag'])}</span>
          </div>
          <h3>{esc(w['title'])}</h3>
          <p>{inline(w['summary'])}</p>
          <div class="chap-meta">실습 {len(w['steps'])}단계 <span aria-hidden="true">→</span></div>
        </a>""" for w in weeks if w["part"] == key)
        if cards:
            blocks.append(f"""      <section class="part-block">
        <h2>{esc(name)}</h2>
        <div class="chap-grid">
{cards}
        </div>
      </section>""")
    first = weeks[0]["id"]
    body = f"""    <header class="hero">
      <div class="hero-text">
        <p class="eyebrow">{SUBTITLE} · {len(weeks)}주</p>
        <h1>통계를 실행하며 배우는 수업</h1>
        <p class="lead">기술통계와 확률분포부터 추정·가설검정·회귀·베이즈 추론까지, 개념을 읽고 Jupyter 노트북의 값을 바꿔 가며 결과를 확인합니다.</p>
        <div class="hero-actions">
          <a class="btn primary" href="{first}.html">1주차 실습 시작</a>
          <a class="btn" href="#weeks">전체 강의 목차</a>
        </div>
        <p class="hero-stats">브라우저에서 실행하려면 인터넷 연결이 필요합니다. 각 주차에서 .ipynb 파일도 받을 수 있습니다.</p>
      </div>
      <div class="hero-term">
        <div class="term-bar"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span><span>8주차 예제 · 중심극한정리</span></div>
        <pre><span class="p">In [1]</span> rng = np.random.default_rng(0)
       xbar = rng.exponential(1, (10000, 30)).mean(axis=1)

<span class="p">In [2]</span> print(round(xbar.mean(), 3), round(xbar.std(), 3))
{HERO_OUT}

<span class="p">In [3]</span> print(round(1 / np.sqrt(30), 3))   # σ/√n
0.183</pre>
      </div>
    </header>

    <main id="weeks">
{chr(10).join(blocks)}
    </main>

    <footer class="site-foot">
      <p>선수 지식: 고등학교 수준의 수학(함수·미적분 기초), 파이썬 기초(변수·리스트·함수). 통계 지식은 가정하지 않습니다.</p>
      <p>실습 도구: Python · NumPy · SciPy · Matplotlib · pandas — 설치 없이 브라우저(JupyterLite)에서 실행됩니다.</p>
      <p>모든 예제 데이터는 노트북 안에서 난수 시드로 만들거나 직접 적어 넣은 것이어서 내려받을 파일이 없습니다.</p>
    </footer>"""
    return page(f"{SITE} — {SUBTITLE}", weeks, body)


def hero_output():
    import numpy as np
    xbar = np.random.default_rng(0).exponential(1, (10000, 30)).mean(axis=1)
    return f"{round(float(xbar.mean()), 3)} {round(float(xbar.std()), 3)}"


HERO_OUT = ""


# ---------------------------------------------------------------- 실행

def main():
    global HERO_OUT, OUT
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", nargs="+", metavar="wNN", help="이 주차들의 노트북만 실행해 확인한다 (사이트는 쓰지 않는다)")
    ap.add_argument("--lite", action="store_true", help="JupyterLite(docs/lite)를 지우고 처음부터 다시 빌드한다")
    ap.add_argument("--only", nargs="+", metavar="wNN", help="이 주차들만으로 사이트를 만든다 (시험용)")
    ap.add_argument("--out", help="출력 폴더 (기본: docs)")
    args = ap.parse_args()

    files = sorted(CONTENT.glob("w[0-9][0-9].md"))
    pick = args.check or args.only
    if pick:
        files = [f for f in files if f.stem in pick]
    if args.out:
        OUT = Path(args.out).resolve()
    weeks = sorted((parse_week(f) for f in files), key=lambda w: w["n"])

    problems = []
    for w in weeks:
        problems += build_notebooks(w)
    if problems:
        print("\n".join(["", "문제:"] + [f"- {p}" for p in problems]))
    if args.check:
        print("\n확인 끝:", "문제 없음" if not problems else f"문제 {len(problems)}건")
        sys.exit(1 if problems else 0)

    HERO_OUT = hero_output()
    OUT.mkdir(exist_ok=True)
    for old in OUT.glob("*.html"):
        old.unlink()
    shutil.copytree(ROOT / "assets", OUT, dirs_exist_ok=True)
    (OUT / ".nojekyll").write_text("")
    (OUT / "index.html").write_text(render_index(weeks), encoding="utf-8")
    count = 1
    for k, w in enumerate(weeks):
        for name, text in render_week(w, weeks, k).items():
            (OUT / name).write_text(text, encoding="utf-8")
            count += 1
    print(f"HTML {count}쪽 → {OUT}")

    # JupyterLite: 노트북을 담아 docs/lite 를 만든다 (바뀐 것만 다시 만든다)
    contents = ROOT / "build" / "contents"
    shutil.rmtree(contents, ignore_errors=True)
    for w in weeks:
        shutil.copytree(NB_SRC / w["id"], contents / w["id"])
    if args.lite:
        shutil.rmtree(OUT / "lite", ignore_errors=True)
    subprocess.run([str(Path(sys.executable).parent / "jupyter"), "lite", "build", "--contents", str(contents),
                    "--output-dir", str(OUT / "lite"), "--lite-dir", str(ROOT / "build" / "lite")], check=True, cwd=ROOT / "build")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
