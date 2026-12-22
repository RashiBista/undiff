import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from helpers import PY, make_repo, snapshot, write

SRC = str(Path(__file__).resolve().parents[1] / "src")


def undiff(repo, *args, tmp):
    env = dict(os.environ, PYTHONPATH=SRC, UNDIFF_TMPDIR=str(tmp), NO_COLOR="1", TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp))
    return subprocess.run([PY, "-m", "undiff", *args], cwd=repo, env=env, capture_output=True, text=True,
                          encoding="utf-8")


@pytest.fixture
def tmp(tmp_path):
    d = tmp_path / "tmp"
    d.mkdir()
    return d


def project(tmp_path, change):
    repo = make_repo(tmp_path / "r", {"calc.py": "def add(a, b):\n    return a + b\n",
                                      "check.py": "import calc\nassert calc.add(2, 2) == 4\n"})
    write(repo, {"calc.py": change})
    return repo


UNTESTED = "def add(a, b):\n    return a + b\n\n\ndef unused():\n    return 1\n"


def test_advice_mode_exits_0_and_strict_exits_1(tmp_path, tmp):
    repo = project(tmp_path, UNTESTED)
    before = snapshot(repo)
    result = undiff(repo, "--test", f'"{PY}" check.py', tmp=tmp)
    assert result.returncode == 0, result.stderr
    assert "1 of 1 pieces can be undone and every test still passes." in result.stdout
    assert "Checking your uncommitted changes against HEAD" in result.stderr
    assert "undiff-report-r.html" in result.stdout
    assert (tmp / "undiff-report-r.html").exists()
    strict = undiff(repo, "--test", f'"{PY}" check.py', "--strict", "--no-html", tmp=tmp)
    assert strict.returncode == 1
    assert snapshot(repo) == before


def test_json_to_stdout_is_pure_json(tmp_path, tmp):
    repo = project(tmp_path, UNTESTED)
    result = undiff(repo, "--test", f'"{PY}" check.py', "--json", "-", "--no-html", tmp=tmp)
    data = json.loads(result.stdout)
    assert data["summary"]["unnoticed"] == 1


def test_piped_output_is_utf8(tmp_path, tmp):
    repo = project(tmp_path, 'LABEL = "café · menu"\n\n\n' + UNTESTED)
    env = dict(os.environ, PYTHONPATH=SRC, UNDIFF_TMPDIR=str(tmp), PYTHONIOENCODING="")
    result = subprocess.run([PY, "-m", "undiff", "--test", f'"{PY}" check.py', "--json", "-", "--no-html"],
                            cwd=repo, env=env, capture_output=True)
    data = json.loads(result.stdout.decode("utf-8"))
    assert any("café · menu" in p["excerpt"] for p in data["pieces"])


def test_failing_baseline_exits_2(tmp_path, tmp):
    repo = project(tmp_path, "def add(a, b):\n    return a * 3\n")
    result = undiff(repo, "--test", f'"{PY}" check.py', tmp=tmp)
    assert result.returncode == 2
    assert "fail on the change as it is" in result.stdout


def test_nothing_to_check_exits_0(tmp_path, tmp):
    repo = make_repo(tmp_path / "r", {"README.md": "a\n", "check.py": "assert True\n"})
    write(repo, {"README.md": "b\n"})
    result = undiff(repo, "--test", f'"{PY}" check.py', "--strict", tmp=tmp)
    assert result.returncode == 0
    assert "Nothing to check" in result.stdout


def test_no_test_command_and_not_a_repo(tmp_path, tmp):
    repo = make_repo(tmp_path / "r", {"a.txt": "a\n"})
    write(repo, {"a.txt": "b\n"})
    result = undiff(repo, tmp=tmp)
    assert result.returncode == 2 and "--test" in result.stderr
    elsewhere = tmp_path / "plain"
    elsewhere.mkdir()
    result = undiff(elsewhere, tmp=tmp)
    assert result.returncode == 2 and "not inside a git repository" in result.stderr


def test_explain(tmp_path, tmp):
    result = undiff(tmp_path, "--explain", "unnoticed", tmp=tmp)
    assert result.returncode == 0 and "test" in result.stdout.lower()


def test_interrupt_cleans_up_and_exits_130(tmp_path, tmp):
    marker = (tmp_path / "late.txt").as_posix()
    slow = ("import os, time\n"
            "if os.environ.get('UNDIFF'):\n"
            f"    time.sleep(8)\n    open('{marker}', 'w').write('x')\n")
    repo = make_repo(tmp_path / "r", {"calc.py": "X = 1\n", "check.py": slow})
    write(repo, {"calc.py": "X = 2\n"})
    before = snapshot(repo)
    env = dict(os.environ, PYTHONPATH=SRC, UNDIFF_TMPDIR=str(tmp), NO_COLOR="1")
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    proc = subprocess.Popen([PY, "-m", "undiff", "--test", f'"{PY}" check.py', "--no-html"], cwd=repo,
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    deadline = time.time() + 30
    while time.time() < deadline and not any(tmp.glob("undiff-*/s0/check.py")):
        time.sleep(0.2)
    time.sleep(1.5)  # let the slow test start
    proc.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
    out, err = proc.communicate(timeout=20)
    assert proc.returncode == 130, err.decode(errors="replace")
    assert list(tmp.iterdir()) == []
    assert snapshot(repo) == before
    time.sleep(8)
    assert not Path(marker).exists(), "the test process kept running after the interrupt"


def test_unexpected_error_exits_2_not_1(tmp_path, monkeypatch, capsys):
    """Review finding 4: a crash must never look like 'unnoticed pieces found'."""
    from undiff import cli
    from undiff.engine import Engine
    repo = project(tmp_path, UNTESTED)
    monkeypatch.chdir(repo)
    def boom(self):
        raise OSError("disk on fire")
    monkeypatch.setattr(Engine, "run", boom)
    assert cli.main(["--test", "x", "--strict"]) == 2
    assert "disk on fire" in capsys.readouterr().err
