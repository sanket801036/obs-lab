#!/usr/bin/env python3
"""Render a prep markdown file into a study page (and a printable PDF).

The markdown stays the single source of truth -- it is what GitHub shows and
what is easy to edit. This adds what a long reference needs to be usable:
one search box across every section, a section index with scroll-spy,
per-section progress you can tick off while revising, copy buttons on every
query, and syntax highlighting that colours the GALAT / SAHI comments so the
wrong-vs-right examples read at a glance.

    python scripts/python/build_cheatsheet_page.py                     # all sheets
    python scripts/python/build_cheatsheet_page.py promql-cheatsheet   # just one

Each prep/<name>.md becomes prep/<name>.html. The markdown stays editable and
is what GitHub renders; the HTML is the study page.
"""
import argparse
import html
import pathlib
import re

import markdown

ROOT = pathlib.Path(__file__).resolve().parents[2]
PREP = ROOT / "prep"
TPL = PREP / "template.html"

SHEETS = {
    "promql-cheatsheet": {
        "title": "PromQL Revision",
        "brand": "PromQL Revision",
        "subtitle": "Prometheus query language",
        "h1": "PromQL, for the room",
        "lede": "A revision sheet, not a textbook. Every query here has been run against a live "
                "12-service stack, so each one is something you can claim, open and explain.",
        "meta": ["15 sections", "12 traps", "Press / to search"],
    },
    "linux-scenarios": {
        "title": "Linux Scenario Commands",
        "brand": "Linux Scenarios",
        "subtitle": "Symptom to command",
        "h1": "Linux, by symptom",
        "lede": "Organised by symptom, not by tool. Each scenario gives the commands in the order "
                "you would actually run them, what to look for in the output, and what that "
                "finding rules in or out.",
        "meta": ["15 scenarios", "Symptom to command", "Press / to search"],
    },
    "standard-statements": {
        "title": "Standard Statements",
        "brand": "Standard Statements",
        "subtitle": "Jo bolna hi bolna hai",
        "h1": "Lines to have in your pocket",
        "lede": "Not tied to one question. Each of these can be dropped into almost any answer, "
                "and each one signals something a list of commands does not. One per answer is "
                "enough -- three makes it sound rehearsed.",
        "meta": ["54 statements", "10 sections", "Press / to search"],
    },
    "linux-answers": {
        "title": "Linux Scenario Answers",
        "brand": "Linux Answers",
        "subtitle": "Kaise bolna hai",
        "h1": "Linux answers, out loud",
        "lede": "Fifteen scenarios, each with the spoken answer in the order you would say it, "
                "and the cross-questions that follow with short answers. The flow is always the "
                "same: what I check first, what next, and the branch -- if X, then Y.",
        "meta": ["15 scenarios", "72 cross-questions", "Press / to search"],
    },
    "interview-questions": {
        "title": "Interview Question Bank",
        "brand": "Question Bank",
        "subtitle": "Grafana, Linux, K8s, RCA",
        "h1": "The other rounds",
        "lede": "Everything other than PromQL: Grafana administration, Linux, Docker and "
                "Kubernetes, automation, databases, logging, CI/CD, incident response, and "
                "72 self-test questions.",
        "meta": ["17 sections", "72 self-test questions", "Press / to search"],
    },
}

NL = chr(10)

# Regexes live here as named constants rather than inline, so the one place
# that needs escaping is the one place to look when markdown output changes.
CODE_RE = r'<pre><code(?: class="language-(?P<lang>[\w-]+)")?>(?P<code>.*?)</code></pre>'
H2_RE = r'(<h2[^>]*>.*?</h2>)'
TAG_RE = r'<[^>]+>'

# ------------------------------------------------------------- highlighting
PROMQL_FUNCS = r"""rate|irate|increase|delta|deriv|predict_linear|histogram_quantile|
sum|avg|min|max|count|count_values|topk|bottomk|quantile|stddev|stdvar|group|
abs|ceil|floor|round|clamp|clamp_min|clamp_max|exp|ln|log2|log10|sqrt|sgn|
absent|absent_over_time|present_over_time|changes|resets|
avg_over_time|min_over_time|max_over_time|sum_over_time|count_over_time|
stddev_over_time|last_over_time|quantile_over_time|
label_replace|label_join|vector|scalar|time|timestamp|sort|sort_desc|
holt_winters|double_exponential_smoothing|day_of_week|hour|
unwrap|json|logfmt|pattern|line_format|label_format|rollup_rate|
humanizePercentage|humanizeDuration"""
FUNCS = "|".join(x for x in re.split(r"[|\s]+", PROMQL_FUNCS) if x)

TOKEN = re.compile(
    r"(?P<cm>\#[^\n]*)"
    r"|(?P<st>\"[^\"\n]*\"|'[^'\n]*')"
    r"|(?P<du>\[\s*\d+\s*[a-z]+\s*(?::\s*\d+\s*[a-z]+\s*)?\]|\b\d+(?:ms|[smhdwy])\b)"
    r"|(?P<fn>\b(?:" + FUNCS + r")\b(?=\s*\())"
    r"|(?P<kw>\b(?:by|without|on|ignoring|group_left|group_right|and|or|unless|offset|bool|"
    r"record|alert|expr|for|labels|annotations|groups|interval|SELECT|FROM|WHERE|ORDER|BY|"
    r"LIMIT|JOIN|GROUP|UPDATE|INSERT|EXPLAIN|ANALYZE)\b)"
    r"|(?P<nu>\b\d+(?:\.\d+)?(?:e[+-]?\d+)?\b)"
)

PLAIN_LANGS = {"bash", "sh", "text", ""}


def highlight(code: str, lang: str) -> str:
    """Tokenise once with a single regex, so no token can match inside another."""
    out, last = [], 0
    for m in TOKEN.finditer(code):
        out.append(html.escape(code[last:m.start()]))
        kind = m.lastgroup
        tok = m.group()
        cls = "t-" + kind
        if kind == "cm":
            upper = tok.upper()
            if "GALAT" in upper or "WRONG" in upper:
                cls += " bad"
            elif "SAHI" in upper or "RIGHT" in upper or "CORRECT" in upper:
                cls += " good"
        # in shell and prose blocks only comments and strings are meaningful
        if lang in PLAIN_LANGS and kind not in ("cm", "st"):
            out.append(html.escape(tok))
        else:
            out.append(f'<span class="{cls}">{html.escape(tok)}</span>')
        last = m.end()
    out.append(html.escape(code[last:]))
    return "".join(out)


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "section"


def build(stem: str, spec: dict) -> None:
    src = PREP / f"{stem}.md"
    out = PREP / f"{stem}.html"
    md_text = src.read_text(encoding="utf-8")

    # drop the markdown H1 -- the page carries its own lede
    if md_text.startswith("# "):
        md_text = md_text.split(NL, 1)[1] if NL in md_text else ""

    body = markdown.markdown(
        md_text,
        extensions=["tables", "fenced_code", "sane_lists", "attr_list", "md_in_html"],
    )

    def code_block(m: re.Match) -> str:
        lang = (m.group("lang") or "").lower()
        raw = html.unescape(m.group("code"))
        label = {"bash": "shell", "": ""}.get(lang, lang)
        tag = f'<span class="lang">{html.escape(label)}</span>' if label else ""
        return '<div class="cb">' + tag + f'<pre><code>{highlight(raw, lang)}</code></pre></div>'

    body = re.sub(CODE_RE, code_block, body, flags=re.S)
    body = body.replace("<table>", '<div class="tw"><table>')
    body = body.replace("</table>", "</table></div>")

    parts = re.split(H2_RE, body, flags=re.S)
    intro = parts[0]
    sections, nav = [], []
    for i in range(1, len(parts), 2):
        heading = html.unescape(re.sub(TAG_RE, "", parts[i]).strip())
        chunk = parts[i + 1] if i + 1 < len(parts) else ""
        num, _, rest = heading.partition(".")
        if num.strip().isdigit():
            idx, title = num.strip(), rest.strip()
        else:
            idx, title = str(len(sections) + 1), heading
        sid = slugify(f"{idx}-{title}")
        sections.append(
            f'<section id="{sid}">'
            f'<div class="shead"><span class="idx">{html.escape(idx)}</span>'
            f'<h2>{html.escape(title)}</h2>'
            f'<label class="mark"><input type="checkbox" id="done-{sid}">'
            f'<span>done</span></label></div>'
            f'<div class="sbody">{chunk}</div></section>'
        )
        nav.append(
            f'<li><a href="#{sid}"><span class="n">{html.escape(idx)}</span>'
            f'<span>{html.escape(title)}</span></a></li>'
        )

    meta = "".join(f"<span>{html.escape(m)}</span>" for m in spec["meta"])
    page = TPL.read_text(encoding="utf-8")
    for key, value in (
        ("{{TITLE}}", spec["title"]), ("{{BRAND}}", spec["brand"]),
        ("{{SUBTITLE}}", spec["subtitle"]), ("{{H1}}", spec["h1"]),
        ("{{LEDE}}", spec["lede"]), ("{{META}}", meta),
        ("{{NAV}}", NL.join(nav)), ("{{CONTENT}}", intro + NL.join(sections)),
    ):
        page = page.replace(key, value)
    out.write_text(page, encoding="utf-8")

    n_code = body.count('<div class="cb">')
    n_tab = body.count('<div class="tw">')
    print(f"{out.name:<28} {len(sections):>2} sections  {n_code:>2} code  "
          f"{n_tab:>2} tables  {len(page) / 1024:>3.0f} KB")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sheets", nargs="*", help="which sheets to build (default: all)")
    args = ap.parse_args()
    unknown = [x for x in args.sheets if x not in SHEETS]
    if unknown:
        ap.error(f"unknown sheet(s) {unknown}; known: {sorted(SHEETS)}")
    for stem in (args.sheets or sorted(SHEETS)):
        if not (PREP / f"{stem}.md").exists():
            print(f"{stem}.md missing, skipped")
            continue
        build(stem, SHEETS[stem])


if __name__ == "__main__":
    main()
