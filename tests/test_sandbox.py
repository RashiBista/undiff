import json
import os
import subprocess

from helpers import commit, make_repo, snapshot, write
from undiff import gitio
from undiff.sandbox import create_sandboxes, sweep_stale


def boxes_for(repo, tmp_path, monkeypatch, count=1, link=()):
    monkeypatch.setenv("UNDIFF_TMPDIR", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir(exist_ok=True)
    cmp = gitio.resolve(repo)
    changes = gitio.changed_files(repo, cmp)
    return create_sandboxes(repo, cmp, changes, count, list(link))


def test_worktree_copy_has_tracked_and_untracked_but_not_ignored(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n", ".gitignore": "build/\n"})
    write(repo, {"a.py": "x = 2\n", "new.py": "n = 1\n", "build/out.txt": "junk"})
    sset = boxes_for(repo, tmp_path, monkeypatch)
    box = sset.boxes[0].path
    assert (box / "a.py").read_text() == "x = 2\n"
    assert (box / "new.py").exists()
    assert not (box / "build").exists()
    assert not (box / ".git").exists()
    sset.cleanup()
    assert not sset.dir.exists()


def test_commit_copy_comes_from_git(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    write(repo, {"a.py": "x = 2\n", "sub/b.py": "b = 1\n"})
    commit(repo)
    write(repo, {"a.py": "x = 3\n"})
    monkeypatch.setenv("UNDIFF_TMPDIR", str(tmp_path))
    cmp = gitio.resolve(repo, commit="HEAD")
    sset = create_sandboxes(repo, cmp, gitio.changed_files(repo, cmp), 2, [])
    for box in sset.boxes:
        assert (box.path / "a.py").read_text() == "x = 2\n"
        assert (box.path / "sub/b.py").read_text() == "b = 1\n"
    sset.cleanup()


def test_apply_and_restore(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    write(repo, {"a.py": "x = 2\n", "new/n.py": "n = 1\n"})
    sset = boxes_for(repo, tmp_path, monkeypatch)
    box = sset.boxes[0]
    box.apply({"a.py": b"x = 1\n", "new/n.py": None})
    assert (box.path / "a.py").read_text() == "x = 1\n"
    assert not (box.path / "new/n.py").exists()
    box.restore()
    assert (box.path / "a.py").read_text() == "x = 2\n"
    assert (box.path / "new/n.py").read_text() == "n = 1\n"
    sset.cleanup()


def test_node_modules_is_linked_and_survives_cleanup(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "r", {"a.js": "x\n", ".gitignore": "node_modules/\n"})
    write(repo, {"a.js": "y\n", "node_modules/lib/index.js": "module.exports = 1\n"})
    before = snapshot(repo)
    sset = boxes_for(repo, tmp_path, monkeypatch, count=2)
    for box in sset.boxes:
        assert (box.path / "node_modules/lib/index.js").read_text() == "module.exports = 1\n"
    sset.cleanup()
    assert snapshot(repo) == before


def test_env_puts_copy_first_on_pythonpath(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "r", {"src/pkg/__init__.py": "", "a.py": "x = 1\n"})
    write(repo, {"a.py": "x = 2\n"})
    monkeypatch.setenv("PYTHONPATH", "/somewhere/else")
    sset = boxes_for(repo, tmp_path, monkeypatch)
    box = sset.boxes[0]
    parts = box.env()["PYTHONPATH"].split(os.pathsep)
    assert parts == [str(box.path), str(box.path / "src"), "/somewhere/else"]
    assert box.env()["PYTHONDONTWRITEBYTECODE"] == "1"
    assert box.env()["UNDIFF"] == "1"
    sset.cleanup()


def test_stale_dirs_are_swept_but_live_ones_kept(tmp_path):
    dead = tmp_path / "undiff-dead"
    (dead / "s0").mkdir(parents=True)
    finished = subprocess.run(["git", "--version"], capture_output=True)  # any short-lived process
    proc = subprocess.Popen(["git", "--version"], stdout=subprocess.DEVNULL)
    proc.wait()
    (dead / "owner.json").write_text(json.dumps({"pid": proc.pid}))
    live = tmp_path / "undiff-live"
    live.mkdir()
    (live / "owner.json").write_text(json.dumps({"pid": os.getpid()}))
    assert finished.returncode == 0
    assert sweep_stale(tmp_path) == 1
    assert not dead.exists() and live.exists()


def test_sweep_never_deletes_by_age_alone(tmp_path):
    """Review finding 8: an unrelated old undiff-* folder must survive."""
    other = tmp_path / "undiff-0.1.0"
    other.mkdir()
    (other / "setup.py").write_text("x")
    os.utime(other, (0, 0))
    assert sweep_stale(tmp_path) == 0
    assert other.exists()


def test_writes_through_a_link_are_refused(tmp_path, monkeypatch):
    """Review finding 1, safety net: apply() refuses paths that resolve outside the copy."""
    import pytest
    repo = make_repo(tmp_path / "r", {"a.js": "x\n", ".gitignore": "node_modules/\n"})
    write(repo, {"a.js": "y\n", "node_modules/lib/index.js": "1\n"})
    sset = boxes_for(repo, tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match="outside"):
        sset.boxes[0].apply({"node_modules/lib/index.js": b"2\n"})
    assert (repo / "node_modules/lib/index.js").read_text() == "1\n"
    sset.cleanup()


def test_restore_removes_folders_that_apply_created(tmp_path, monkeypatch):
    """Review finding 12."""
    repo = make_repo(tmp_path / "r", {"pkg/mod.py": "x = 1\n"})
    write(repo, {"pkg/mod.py": None})
    sset = boxes_for(repo, tmp_path, monkeypatch)
    box = sset.boxes[0]
    box.apply({"pkg/mod.py": b"x = 1\n"})
    box.restore()
    assert not (box.path / "pkg").exists()
    sset.cleanup()
