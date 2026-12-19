"""A single self-contained HTML report. It loads nothing from the network."""
from __future__ import annotations

import html
from collections import defaultdict

from .engine import SKIPPED, VERDICTS, Report
from .model import FileChange
from .pieces import split_lines
from .report import EXPLAIN, TITLES, _skip_summary, summary_sentence, task_text

CSS = """
:root{--bg:#fbfbfa;--fg:#1d1d1b;--mute:#6b6b66;--line:#e4e3df;--card:#fff;
--unnoticed:#c2410c;--not_loaded:#b91c1c;--cant_tell:#a16207;--breaks_loading:#0e7490;--noticed:#15803d;--skipped:#78716c;
--add:#ecfdf3;--del:#fef2f2}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--fg:#ecebe8;--mute:#a3a29d;--line:#2e2e2b;--card:#1e1e1c;
--unnoticed:#fb923c;--not_loaded:#f87171;--cant_tell:#facc15;--breaks_loading:#22d3ee;--noticed:#4ade80;--skipped:#a8a29e;
--add:#12301f;--del:#3a1616}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1040px;margin:0 auto;padding:32px 20px 64px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:15px;margin:28px 0 10px;font-family:ui-monospace,Consolas,monospace}
.meta{color:var(--mute);font-size:13px}.summary{font-size:18px;font-weight:600;margin:20px 0 6px}
.warn{border-left:3px solid var(--cant_tell);padding:6px 12px;margin:10px 0;background:var(--card)}
.filters{display:flex;flex-wrap:wrap;gap:8px;margin:18px 0}
.filters button{border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:999px;padding:4px 12px;cursor:pointer;font:inherit;font-size:13px}
.filters button[aria-pressed=false]{opacity:.45}
.piece{background:var(--card);border:1px solid var(--line);border-radius:8px;margin:10px 0;overflow:hidden}
.head{display:flex;gap:10px;align-items:center;padding:8px 12px;flex-wrap:wrap}
.badge{font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:var(--v)}
.where{font-family:ui-monospace,Consolas,monospace;font-size:13px}.note{color:var(--mute);font-size:13px}
.copy{margin-left:auto;border:1px solid var(--line);background:transparent;color:var(--fg);border-radius:6px;padding:2px 10px;cursor:pointer;font:inherit;font-size:12px}
pre{margin:0;padding:8px 0;overflow-x:auto;font:12.5px/1.45 ui-monospace,Consolas,monospace;border-top:1px solid var(--line)}
pre span{display:block;padding:0 12px;white-space:pre}.d{background:var(--del)}.a{background:var(--add)}
details{border-top:1px solid var(--line);padding:6px 12px;font-size:13px}details pre{border:0}
.piece{border-left:4px solid var(--v)}
"""

JS = """
const state={};
document.querySelectorAll('.filters button').forEach(b=>{state[b.dataset.v]=b.getAttribute('aria-pressed')==='true';
b.addEventListener('click',()=>{state[b.dataset.v]=!state[b.dataset.v];b.setAttribute('aria-pressed',state[b.dataset.v]);
document.querySelectorAll('.piece').forEach(p=>{p.hidden=!state[p.dataset.v]});});});
document.querySelectorAll('.piece').forEach(p=>{p.hidden=!state[p.dataset.v]});
document.querySelectorAll('.copy').forEach(b=>b.addEventListener('click',async()=>{const t=b.dataset.task;
try{await navigator.clipboard.writeText(t)}catch(e){const a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();document.execCommand('copy');a.remove()}
const old=b.textContent;b.textContent='Copied';setTimeout(()=>b.textContent=old,1500)}));
"""

e = html.escape


def _diff_lines(fc: FileChange | None, segments) -> str:
    if fc is None:
        return ""
    def lines(data):
        return [l.decode("utf-8", "replace").rstrip("\r\n") for l in split_lines(data or b"")]
    before, after = lines(fc.before), lines(fc.after)
    out = []
    for s in segments:
        out += [f'<span class="d">- {e(l)}</span>' for l in before[s.b0:s.b1]]
        out += [f'<span class="a">+ {e(l)}</span>' for l in after[s.a0:s.a1]]
    return f"<pre>{''.join(out)}</pre>" if out else ""


def to_html(report: Report, changes: list[FileChange]) -> str:
    files = {fc.path: fc for fc in changes}
    counts = report.counts()
    title = f"Undiff report: {report.comparison.label}"
    parts = [f"<!DOCTYPE html><html lang=en><head><meta charset=utf-8>"
             f"<meta name=viewport content='width=device-width,initial-scale=1'>"
             f"<title>{e(title)}</title><style>{CSS}</style></head><body><main>",
             "<h1>Undiff report</h1>",
             f"<div class=meta>Compared {e(report.comparison.label)} · tests: <code>{e(report.test_command or '')}</code>"
             f" · {report.runs} test runs</div>"]
    if report.status == "nothing":
        parts.append("<p class=summary>Nothing to check: only documentation, tests or comments changed.</p>")
    elif report.status == "baseline_failed":
        parts.append("<p class=summary>The tests fail on the change as it is, so Undiff could not judge it.</p>"
                     f"<pre>{e(report.baseline_output or '')}</pre>")
    else:
        parts.append(f"<p class=summary>{e(summary_sentence(report))}</p>")
        skipped = _skip_summary(report)
        if skipped:
            parts.append(f"<div class=meta>{e(skipped)}</div>")
    for warning in report.warnings:
        parts.append(f"<div class=warn><strong>Warning:</strong> {e(warning)}</div>")

    parts.append("<div class=filters>")
    for v in VERDICTS:
        if counts[v]:
            pressed = "false" if v == SKIPPED else "true"
            parts.append(f"<button data-v={v} aria-pressed={pressed} style='--v:var(--{v})' title='{e(EXPLAIN[v])}'>"
                         f"{TITLES[v]} · {counts[v]}</button>")
    parts.append("</div>")

    order = {v: i for i, v in enumerate(VERDICTS)}
    by_file = defaultdict(list)
    for r in report.results:
        by_file[r.piece.path].append(r)
    for path in sorted(by_file, key=lambda p: min(order[r.verdict] for r in by_file[p])):
        parts.append(f"<h2>{e(path)}</h2>")
        for r in sorted(by_file[path], key=lambda r: r.piece.lines[0] if r.piece.lines else (0, 0)):
            notes = [n for n in (r.group, r.reason) if n]
            if r.together_ok is False:
                notes.append("needed together with other unnoticed pieces")
            parts.append(f"<section class=piece data-v={r.verdict} style='--v:var(--{r.verdict})'><div class=head>"
                         f"<span class=badge>{TITLES[r.verdict]}</span>"
                         f"<span class=where>lines {e(r.piece.describe_lines())}</span>"
                         f"<span class=note>{e('; '.join(notes))}</span>")
            if r.verdict != SKIPPED:
                parts.append(f"<button class=copy data-task='{e(task_text(r), quote=True)}'>Copy as a task</button>")
            parts.append("</div>")
            parts.append(_diff_lines(files.get(path), r.piece.segments))
            if r.output:
                parts.append(f"<details><summary>Test output when undone</summary><pre>{e(r.output)}</pre></details>")
            parts.append("</section>")
    parts.append(f"<script>{JS}</script></main></body></html>")
    return "".join(parts)
