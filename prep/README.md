# Interview prep sheets

Four sheets, generated from the markdown in this folder. Edit the markdown,
rebuild, and the study page and the PDF both follow.

| Sheet | Shape | Source |
|---|---|---|
| **Grafana scenarios** | 2 A4 pages, 26 scenarios, no reference sections | `grafana-scenarios.html` (hand-laid) |
| **PromQL cheat sheet** | 2 A4 pages: syntax, then 10 scenarios | `promql-onepager.html` (hand-laid) |
| **Linux cheat sheet** | 2 A4 pages: 206 commands, then 10 scenarios | `linux-onepager.html` (hand-laid) |
| **PromQL revision** | 8 pages, worked explanations | `promql-cheatsheet.md` |
| **Linux by symptom** | 12 pages, 15 scenarios | `linux-scenarios.md` |
| **Interview question bank** | Grafana, Docker/K8s, DB, RCA, HR, 72 self-test | `interview-questions.md` |

## Building

```bash
# markdown -> study page (search, section index, progress ticks, copy buttons)
python scripts/python/build_cheatsheet_page.py                    # all
python scripts/python/build_cheatsheet_page.py linux-scenarios    # one
```

The three printable sheets are hand-laid HTML rather than generated: fitting an
exact page count needs control over columns and type size that a markdown
pipeline cannot give. The PromQL and Linux sheets are built in two halves --
a dense reference page where every entry is a command or query with a one-line
gloss, then a scenario page. The Grafana sheet is scenarios throughout, since
Grafana questions arrive as symptoms rather than as syntax.

A scenario block is always the same three parts: the symptom as it would be
put to you, the config, query or command you would actually run, and the
answer to say out loud -- which is the part that decides the round.

## PDFs

```bash
chrome --headless --disable-gpu --no-sandbox   --virtual-time-budget=15000 --run-all-compositor-stages-before-draw   --no-pdf-header-footer --print-to-pdf="prep/PromQL-CheatSheet.pdf"   "file:///<abs-path>/prep/promql-onepager.html"
```

`--virtual-time-budget` is not optional: the pages load web fonts and run a
little JavaScript, and without it Chrome writes no file at all.

Every page carries a `@media print` block that drops the search box, the
section rail, the progress checkboxes and the copy buttons, and swaps the dark
code blocks for light ones — right on a screen, wrong on paper.
