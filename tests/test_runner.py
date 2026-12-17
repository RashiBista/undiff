import os
import time

from helpers import PY
from undiff.runner import RunResult, is_load_error, run


def cmd(code: str) -> str:
    return f'"{PY}" -c "{code}"'


def test_pass_and_fail(tmp_path):
    ok = run(cmd("print(1)"), tmp_path, dict(os.environ), timeout=30)
    assert (ok.code, ok.timed_out) == (0, False)
    assert ok.output.strip() == "1"
    bad = run(cmd("import sys; sys.exit(3)"), tmp_path, dict(os.environ), timeout=30)
    assert bad.code == 3


def test_output_keeps_last_200_lines(tmp_path):
    result = run(cmd("[print(i) for i in range(500)]"), tmp_path, dict(os.environ), timeout=30)
    lines = result.output.splitlines()
    assert len(lines) == 200 and lines[-1] == "499"


def test_timeout_kills_the_whole_tree(tmp_path):
    marker = tmp_path / "late.txt"
    child = f"import time; time.sleep(4); open(r'{marker}', 'w').write('x')"
    parent = (f"import subprocess, sys, time; "
              f"subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(30)")
    script = tmp_path / "parent.py"
    script.write_text(parent)
    started = time.time()
    result = run(f'"{PY}" "{script}"', tmp_path, dict(os.environ), timeout=1.5)
    assert result.timed_out and result.code is None
    assert time.time() - started < 10
    time.sleep(4)
    assert not marker.exists(), "the grandchild survived the timeout"


def test_load_error_detection():
    def r(code, out):
        return RunResult(code=code, seconds=0.1, output=out, timed_out=False)
    assert is_load_error("python -m pytest -q", r(2, "Interrupted: 1 error during collection"))
    assert is_load_error("python -m pytest -q", r(5, "no tests ran"))
    assert is_load_error("npm test", r(1, "SyntaxError: Unexpected token"))
    assert is_load_error("npm test", r(1, "Error: Cannot find module './x'"))
    assert is_load_error("npx tsc", r(2, "src/a.ts(3,1): error TS2304: Cannot find name"))
    assert not is_load_error("python -m pytest -q", r(1, "1 failed, 3 passed"))
    assert not is_load_error("make test", r(2, "assertion failed"))


def test_pytest_failures_are_judged_by_exit_code_only():
    """Review finding 11: a failing assertion that mentions SyntaxError is a real failure."""
    def r(code, out):
        return RunResult(code=code, seconds=0.1, output=out, timed_out=False)
    assert not is_load_error("python -m pytest -q", r(1, "assert 'SyntaxError' in message"))
