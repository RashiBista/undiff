import json

from undiff.engine import NOTICED, SKIPPED, UNNOTICED, WHOLE_FILE, PieceResult, Report
from undiff.gitio import Comparison
from undiff.html import to_html
from undiff.model import FileChange, Piece, Segment
from undiff.report import EXPLAIN, task_text, to_json, to_markdown, to_terminal


def sample():
    fc = FileChange("app/a.py", None, "M", b"x = 1\n<b>\n", b"x = 2\n<script>alert(1)</script>\n",
                    [Segment(0, 2, 0, 2)])
    p1 = Piece("p1", "app/a.py", [Segment(0, 1, 0, 1)], None, "x = 2")
    p2 = Piece("p2", "app/a.py", [Segment(1, 2, 1, 2)], None, "<script>alert(1)</script>")
    p3 = Piece("p3", "tests/t.py", [Segment(0, 1, 0, 1)], "test file", "assert x")
    report = Report(Comparison("uncommitted", "a" * 40, None, "your uncommitted changes against HEAD"),
                    "pytest -q", runs=5, seconds=12.5, baseline_seconds=2.0)
    report.results = [
        PieceResult(p1, NOTICED, output="E   AssertionError"),
        PieceResult(p2, UNNOTICED, group=WHOLE_FILE, together_ok=True),
        PieceResult(p3, SKIPPED, reason="test file"),
    ]
    return report, [fc]


def test_terminal_summary_and_order():
    report, _ = sample()
    text = to_terminal(report, color=False)
    assert "1 of 2 pieces can be undone and every test still passes." in text
    lines = [l for l in text.splitlines() if l.startswith("  ")]
    assert lines[0].lstrip().startswith("UNNOTICED") and "app/a.py:2" in lines[0]
    assert "1 skipped (1 test file)" in text
    assert "dead" not in text.lower() and "wrong" not in text.lower()


def test_json_has_stable_fields():
    report, _ = sample()
    data = json.loads(to_json(report))
    assert data["schema"] == 1
    assert data["compared"] == {"kind": "uncommitted", "base": "a" * 40, "head": "working tree",
                                "label": "your uncommitted changes against HEAD"}
    assert data["summary"] == {"checked": 2, "unnoticed": 1, "not_loaded": 0, "noticed": 1,
                               "breaks_loading": 0, "skipped": 1, "cant_tell": 0}
    piece = data["pieces"][1]
    assert piece == {"id": "p2", "file": "app/a.py", "lines": [[2, 2]], "verdict": "unnoticed",
                     "group": WHOLE_FILE, "together_ok": True, "reason": None,
                     "excerpt": "<script>alert(1)</script>", "noticed_by": None}
    assert data["pieces"][0]["noticed_by"] == "E   AssertionError"


def test_markdown_table():
    report, _ = sample()
    md = to_markdown(report)
    assert "| Result | File | Lines | Code |" in md
    assert md.index("Unnoticed") < md.index("Noticed")


def test_html_escapes_and_is_self_contained():
    report, changes = sample()
    page = to_html(report, changes)
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    for outside in ("<script src", "<link ", "url(", "@import"):
        assert outside not in page
    assert "Copy as a task" in page


def test_task_text_and_explanations():
    report, _ = sample()
    assert "app/a.py" in task_text(report.results[1]) and "line 2" in task_text(report.results[1])
    for verdict in ("unnoticed", "not_loaded", "noticed", "breaks_loading", "skipped", "cant_tell"):
        assert verdict in EXPLAIN
