"""Terminal, JSON and Markdown output, plus the wording of every verdict."""
from __future__ import annotations

import json
from collections import Counter

from . import __version__
from .engine import (BREAKS, CANT_TELL, NOT_LOADED, NOTICED, OVER_LIMIT, SKIPPED, UNNOTICED, VERDICTS,
                     PieceResult, Report, _duration)

LABELS = {UNNOTICED: "UNNOTICED", NOT_LOADED: "NOT LOADED", CANT_TELL: "CAN'T TELL",
          BREAKS: "breaks loading", NOTICED: "noticed", SKIPPED: "skipped"}
TITLES = {UNNOTICED: "Unnoticed", NOT_LOADED: "Not loaded", CANT_TELL: "Can't tell",
          BREAKS: "Breaks loading", NOTICED: "Noticed", SKIPPED: "Skipped"}
COLORS = {UNNOTICED: "\033[1;31m", NOT_LOADED: "\033[31m", CANT_TELL: "\033[33m",
          BREAKS: "\033[36m", NOTICED: "\033[32m", SKIPPED: "\033[2m"}
RESET, DIM, BOLD = "\033[0m", "\033[2m", "\033[1m"

EXPLAIN = {
    UNNOTICED: "Unnoticed: undoing this piece leaves every test passing, so no test checks it.\n"
               "It may still be correct. Read it carefully, then add a test that fails without it,\n"
               "or remove it if it isn't needed.",
    NOT_LOADED: "Not loaded: the tests still pass even when this file is deliberately broken,\n"
                "so no test even loads it. Add tests that use this file, or check that your tests\n"
                "import your project from the folder being tested.",
    NOTICED: "Noticed: at least one test fails when this piece is undone. The tests protect it.",
    BREAKS: "Breaks loading: undoing this piece stops the code compiling or importing. The tests\n"
            "noticed, but only because nothing could run, so its behaviour may still be untested.",
    SKIPPED: "Skipped: not checked, for the reason shown (comments only, test file, documentation,\n"
             "binary file, over the run limit, or excluded by settings).",
    CANT_TELL: "Can't tell: a test run timed out or behaved inconsistently, so Undiff could not\n"
               "decide. Nothing is assumed. Try a longer --timeout or check for flaky tests.",
}


def task_text(r: PieceResult) -> str:
    """A plain instruction a person or coding agent can act on."""
    where = f"{r.piece.path} line{'s' if '-' in r.piece.describe_lines() or ',' in r.piece.describe_lines() else ''} {r.piece.describe_lines()}"
    if r.verdict == UNNOTICED:
        return (f"Undiff found that {where} can be undone and every test still passes. Add a test that "
                f"fails without this change, or remove the change if it isn't needed.")
    if r.verdict == NOT_LOADED:
        return (f"Undiff found that no test loads {r.piece.path} (changed at {where}). Add tests that use "
                f"this code, or make sure the tests import the project being tested.")
    if r.verdict == BREAKS:
        return (f"Undoing {where} stops the code loading, so the tests can't show whether its behaviour is "
                f"checked. Consider a test that exercises it directly.")
    if r.verdict == CANT_TELL:
        return f"Undiff could not judge {where} because a test run timed out. Check it by hand."
    return f"{where}: {TITLES[r.verdict].lower()}."


def _skip_summary(report: Report) -> str | None:
    reasons = Counter(r.reason or "other" for r in report.results if r.verdict == SKIPPED)
    if not reasons:
        return None
    total = sum(reasons.values())
    detail = ", ".join(f"{n} {reason}" for reason, n in reasons.most_common())
    return f"{total} skipped ({detail})."


def summary_sentence(report: Report) -> str:
    return (f"{len(report.unnoticed)} of {report.checked} pieces can be undone and every test still passes.")


def _sorted(report: Report) -> list[PieceResult]:
    order = {v: i for i, v in enumerate(VERDICTS)}
    return sorted(report.results, key=lambda r: order[r.verdict])


def to_terminal(report: Report, color: bool, verbose: bool = False) -> str:
    c = (lambda code, text: f"{code}{text}{RESET}") if color else (lambda code, text: text)
    out: list[str] = []
    if report.status == "nothing":
        out.append("Nothing to check: only documentation, tests, comments or other skipped files changed.")
        skipped = _skip_summary(report)
        if skipped:
            out.append(skipped)
        return "\n".join(out)
    if report.status == "baseline_failed":
        out.append("Your tests fail on the change as it is, before anything is undone, so Undiff can't "
                   "judge it. Make the tests pass first, then run undiff again.")
        if report.baseline_output:
            out += ["", "Last lines of the test output:", report.baseline_output]
        return "\n".join(out)

    rows = [r for r in _sorted(report) if verbose or r.verdict != SKIPPED]
    width = max((len(f"{r.piece.path}:{r.piece.describe_lines()}") for r in rows), default=0)
    for r in rows:
        where = f"{r.piece.path}:{r.piece.describe_lines()}"
        line = f"  {c(COLORS[r.verdict], f'{LABELS[r.verdict]:<15}')}{where:<{width}}  {r.piece.excerpt}"
        notes = [n for n in (r.group, r.reason if r.verdict != SKIPPED else r.reason) if n]
        if r.together_ok is False:
            notes.append("needed together with other unnoticed pieces")
        if notes:
            line += c(DIM, f"  [{'; '.join(notes)}]")
        out.append(line)
    out.append("")
    out.append(c(BOLD, summary_sentence(report)))
    skipped = _skip_summary(report)
    if skipped:
        out.append(skipped + ("" if verbose else " Use --verbose to list them."))
    if any(r.reason == OVER_LIMIT for r in report.results) and report.estimate:
        out.append(f"Use --max-runs {report.estimate} to check every piece.")
    for warning in report.warnings:
        out.append(c(COLORS[CANT_TELL], f"Warning: {warning}"))
    out.append(c(DIM, f"{report.runs} test runs in {_duration(report.seconds)}."))
    return "\n".join(out)


def to_dict(report: Report) -> dict:
    counts = report.counts()
    return {
        "schema": 1,
        "undiff_version": __version__,
        "status": report.status,
        "compared": {"kind": report.comparison.kind, "base": report.comparison.base,
                     "head": report.comparison.head or "working tree", "label": report.comparison.label},
        "test_command": report.test_command,
        "runs": report.runs,
        "seconds": round(report.seconds, 2),
        "reliable": report.reliable,
        "summary": {"checked": report.checked, "unnoticed": counts[UNNOTICED],
                    "not_loaded": counts[NOT_LOADED], "noticed": counts[NOTICED],
                    "breaks_loading": counts[BREAKS], "skipped": counts[SKIPPED],
                    "cant_tell": counts[CANT_TELL]},
        "pieces": [{
            "id": r.piece.id, "file": r.piece.path, "lines": [list(x) for x in r.piece.lines],
            "verdict": r.verdict, "group": r.group, "together_ok": r.together_ok, "reason": r.reason,
            "excerpt": r.piece.excerpt,
            "noticed_by": r.output if r.verdict in (NOTICED, BREAKS) else None,
        } for r in report.results],
        "warnings": report.warnings,
        "baseline_output": report.baseline_output,
    }


def to_json(report: Report) -> str:
    return json.dumps(to_dict(report), indent=2, ensure_ascii=False)


def _md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("`", "'").replace("\n", " ")


def to_markdown(report: Report) -> str:
    out = ["### Undiff", "", f"Compared {report.comparison.label}, using `{_md_cell(report.test_command or '')}`.", ""]
    if report.status == "nothing":
        return "\n".join(out + ["Nothing to check: only documentation, tests or comments changed."])
    if report.status == "baseline_failed":
        return "\n".join(out + ["**The tests fail on the change as it is, so Undiff could not judge it.**"])
    out += [f"**{summary_sentence(report)}**", "", "| Result | File | Lines | Code |", "|---|---|---|---|"]
    for r in _sorted(report):
        if r.verdict == SKIPPED:
            continue
        out.append(f"| {TITLES[r.verdict]} | {_md_cell(r.piece.path)} | {r.piece.describe_lines()} | "
                   f"`{_md_cell(r.piece.excerpt)}` |")
    skipped = _skip_summary(report)
    if skipped:
        out += ["", skipped]
    for warning in report.warnings:
        out += ["", f"> **Warning:** {warning}"]
    return "\n".join(out) + "\n"
