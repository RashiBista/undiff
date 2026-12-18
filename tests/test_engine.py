"""End-to-end tests on tiny repositories. Each also checks the repository is left byte-for-byte unchanged."""
from pathlib import Path

import pytest

from helpers import PY, make_repo, snapshot, write
from undiff import gitio
from undiff.config import Settings
from undiff.engine import (BREAKS, CANT_TELL, NOT_LOADED, NOTICED, SKIPPED, UNNOTICED, WHOLE_CHANGE,
                           WHOLE_FILE, Engine)
from undiff.pieces import build_pieces

COMMAND = f'"{PY}" check.py'


@pytest.fixture(autouse=True)
def own_tmp(tmp_path, monkeypatch):
    (tmp_path / "tmp").mkdir()
    monkeypatch.setenv("UNDIFF_TMPDIR", str(tmp_path / "tmp"))


def check(repo: Path, **settings):
    before = snapshot(repo)
    cmp = gitio.resolve(repo)
    changes = gitio.changed_files(repo, cmp)
    pieces = build_pieces(changes, [], [])
    report = Engine(repo, cmp, changes, pieces, Settings(**settings), COMMAND).run()
    assert snapshot(repo) == before, "the user's repository was modified"
    assert list((repo.parent / "tmp").iterdir()) == [], "temporary copies were left behind"
    return report


def verdicts(report):
    return {r.piece.excerpt: r.verdict for r in report.results}


def test_tested_change_is_noticed(tmp_path):
    repo = make_repo(tmp_path / "r", {"calc.py": "def add(a, b):\n    return a - b\n",
                                      "check.py": "import calc\nassert calc.add(2, 2) == 4\n"})
    write(repo, {"calc.py": "def add(a, b):\n    return a + b\n"})
    report = check(repo)
    [r] = report.results
    assert r.verdict == NOTICED
    assert "AssertionError" in r.output
    assert report.runs == 3 and report.reliable


def test_untested_addition_is_unnoticed_as_whole_change(tmp_path):
    repo = make_repo(tmp_path / "r", {"calc.py": "def add(a, b):\n    return a + b\n",
                                      "check.py": "import calc\nassert calc.add(2, 2) == 4\n"})
    write(repo, {"calc.py": "def add(a, b):\n    return a + b\n\n\ndef unused():\n    return 1\n"})
    report = check(repo)
    [r] = report.results
    assert (r.verdict, r.group, r.together_ok) == (UNNOTICED, WHOLE_CHANGE, True)
    assert report.runs == 4  # baseline, undo everything, not-loaded check, control


def test_untested_file_is_grouped_and_tested_file_checked_per_piece(tmp_path):
    filler = "".join(f"# line {i}\n" for i in range(8))
    repo = make_repo(tmp_path / "r", {
        "calc.py": "def add(a, b):\n    return a - b\n",
        "util.py": "X = 0\n" + filler + "Y = 0\n",
        "check.py": "import calc, util\nassert calc.add(2, 2) == 4\n",
    })
    write(repo, {"calc.py": "def add(a, b):\n    return a + b\n", "util.py": "X = 1\n" + filler + "Y = 1\n"})
    for jobs in (1, 2):
        report = check(repo, jobs=jobs)
        got = {(r.piece.path, r.verdict, r.group) for r in report.results}
        assert got == {("calc.py", NOTICED, None), ("util.py", UNNOTICED, WHOLE_FILE)}
        assert len(report.results) == 3


def test_file_no_test_loads(tmp_path):
    repo = make_repo(tmp_path / "r", {"extra.py": "E = 0\n", "calc.py": "def add(a, b):\n    return a - b\n",
                                      "check.py": "import calc\nassert calc.add(2, 2) == 4\n"})
    write(repo, {"extra.py": "E = 1\n", "calc.py": "def add(a, b):\n    return a + b\n"})
    report = check(repo)
    assert {r.piece.path: r.verdict for r in report.results} == {"extra.py": NOT_LOADED, "calc.py": NOTICED}
    assert not report.warnings


def test_nothing_loaded_warns(tmp_path):
    repo = make_repo(tmp_path / "r", {"extra.py": "E = 0\n", "check.py": "assert True\n"})
    write(repo, {"extra.py": "E = 1\n"})
    report = check(repo)
    assert report.results[0].verdict == NOT_LOADED
    assert any("somewhere else" in w for w in report.warnings)


CLASS = '''class Rect:
    def __init__(self, w, h):
        self.w = w
        self.h = h

    def area(self):
        return self.w * self.h

    def perimeter(self):
        return 2 * (self.w + self.h)

    def describe(self):
        return f"{self.w}x{self.h}"
'''


def test_class_members_get_their_own_verdicts(tmp_path):
    repo = make_repo(tmp_path / "r", {"check.py": "import shapes\nassert shapes.Rect(2, 3).area() == 6\n"})
    write(repo, {"shapes.py": CLASS})
    report = check(repo)
    assert verdicts(report) == {
        "class Rect:": BREAKS, "def __init__(self, w, h):": NOTICED, "def area(self):": NOTICED,
        "def perimeter(self):": UNNOTICED, "def describe(self):": UNNOTICED,
    }
    assert all(r.together_ok for r in report.results if r.verdict == UNNOTICED)
    assert report.runs == 9


def test_pieces_that_are_only_redundant_together(tmp_path):
    filler = "".join(f"# filler {i}\n" for i in range(10))
    repo = make_repo(tmp_path / "r", {"flags.py": "A = 0\n" + filler + "B = 0\n",
                                      "check.py": "import flags\nassert flags.A or flags.B\n"})
    write(repo, {"flags.py": "A = 1\n" + filler + "B = 1\n"})
    report = check(repo)
    assert [r.verdict for r in report.results] == [UNNOTICED, UNNOTICED]
    assert [r.together_ok for r in report.results] == [False, False]
    assert any("not all at once" in w for w in report.warnings)


def test_failing_baseline_stops(tmp_path):
    repo = make_repo(tmp_path / "r", {"calc.py": "X = 1\n", "check.py": "import calc\nassert calc.X == 1\n"})
    write(repo, {"calc.py": "X = 2\n"})
    report = check(repo)
    assert report.status == "baseline_failed"
    assert "AssertionError" in report.baseline_output


def test_flaky_tests_make_results_unreliable(tmp_path):
    counter = (tmp_path / "count.txt").as_posix()
    flaky = (f"import os\np = '{counter}'\nn = int(open(p).read()) + 1 if os.path.exists(p) else 1\n"
             f"open(p, 'w').write(str(n))\nassert n < 3\n")
    repo = make_repo(tmp_path / "r", {"calc.py": "X = 1\n", "check.py": flaky})
    write(repo, {"calc.py": "X = 1\nY = 2\n"})
    report = check(repo)
    assert not report.reliable
    assert any("can't be trusted" in w for w in report.warnings)


def test_run_limit_skips_what_it_cannot_reach(tmp_path):
    repo = make_repo(tmp_path / "r", {"check.py": "import shapes\nassert shapes.Rect(2, 3).area() == 6\n"})
    write(repo, {"shapes.py": CLASS})
    report = check(repo, max_runs=5)
    reasons = [r.reason for r in report.results if r.verdict == SKIPPED]
    assert reasons and all(reason == "over run limit" for reason in reasons)
    assert report.runs <= 5


def test_timeout_gives_cant_tell(tmp_path):
    repo = make_repo(tmp_path / "r", {"calc.py": "SLOW = False\n",
                                      "check.py": "import calc, time\nif not calc.SLOW: time.sleep(20)\n"})
    write(repo, {"calc.py": "SLOW = True\n"})
    report = check(repo, timeout=2)
    assert report.results[0].verdict == CANT_TELL


def test_nothing_to_check(tmp_path):
    repo = make_repo(tmp_path / "r", {"README.md": "a\n", "check.py": "assert True\n"})
    write(repo, {"README.md": "b\n"})
    report = check(repo)
    assert report.status == "nothing" and report.runs == 0


def test_untracking_a_linked_folder_never_touches_the_real_one(tmp_path):
    """Review finding 1: undoing deleted files under node_modules must not write through the link."""
    repo = make_repo(tmp_path / "r", {"node_modules/lib.js": "module.exports = 1\n", "calc.py": "X = 1\n",
                                      "check.py": "import calc\nassert calc.X == 1\n"})
    from helpers import commit, git
    git(repo, "rm", "-r", "-q", "--cached", "node_modules")
    write(repo, {".gitignore": "node_modules/\n"})
    commit(repo, "stop tracking node_modules")
    report = check(repo)  # clean tree: compares the last commit; check() asserts nothing changed
    assert (repo / "node_modules/lib.js").read_text() == "module.exports = 1\n"
    assert report.status == "ok"


def test_compile_precheck_ignores_files_this_python_cannot_parse(tmp_path):
    """Review finding 6: the compile pre-check must not judge code this Python can't parse."""
    from undiff.model import FileChange
    newer = FileChange("new.py", None, "M", b"a = 1\n", b"a = (\n", [], None)   # stands in for newer syntax
    normal = FileChange("old.py", None, "M", b"a = 1\n", b"a = 2\n", [], None)
    engine = Engine(tmp_path, None, [newer, normal], [], Settings(), COMMAND)
    assert engine._precheck({"new.py": b"b = (\n"}) is None
    assert "fail to compile" in engine._precheck({"old.py": b"b = (\n"})
