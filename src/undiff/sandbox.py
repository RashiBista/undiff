"""Throwaway copies of the changed project. Undiff only ever writes inside these."""
from __future__ import annotations

import json
import os
import secrets
import shutil
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import gitio
from .gitio import Comparison
from .model import FileChange

PREFIX = "undiff-"
OWNER = "owner.json"
REPARSE_POINT = 0x400


def temp_parent() -> Path:
    return Path(os.environ.get("UNDIFF_TMPDIR") or tempfile.gettempdir())


def _is_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    if os.name == "nt":
        try:
            return bool(os.lstat(path).st_file_attributes & REPARSE_POINT)
        except OSError:
            return False
    return False


def _unlink_link(path: Path) -> None:
    try:
        os.unlink(path)
    except OSError:
        os.rmdir(path)  # a directory junction; removes the junction only


def safe_rmtree(path: Path) -> None:
    """Delete a tree without ever following links or junctions into the real project."""
    if not path.exists() and not _is_link(path):
        return
    if _is_link(path):
        _unlink_link(path)
        return
    for entry in os.scandir(path):
        p = Path(entry.path)
        if _is_link(p):
            _unlink_link(p)
        elif entry.is_dir(follow_symlinks=False):
            safe_rmtree(p)
        else:
            try:
                os.unlink(p)
            except PermissionError:
                os.chmod(p, stat.S_IWRITE)
                os.unlink(p)
    os.rmdir(path)


def _write_file(path: Path, data: bytes | None) -> None:
    if data is None:
        if path.exists() or _is_link(path):
            os.unlink(path)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def _inside(root: Path, target: Path) -> bool:
    """True when target's nearest existing folder resolves inside root (no escape through links)."""
    probe = target.parent
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    real_root = os.path.normcase(os.path.realpath(root))
    real = os.path.normcase(os.path.realpath(probe))
    return real == real_root or real.startswith(real_root + os.sep)


@dataclass
class Sandbox:
    path: Path
    originals: dict[str, bytes | None]
    touched: set[str] = field(default_factory=set)
    created: list[Path] = field(default_factory=list)

    def _write(self, rel: str, data: bytes | None) -> None:
        target = self.path / rel
        if not _inside(self.path, target):
            raise RuntimeError(f"Refusing to write outside the temporary copy: {rel}")
        if data is not None:
            missing, probe = [], target.parent
            while not probe.exists():
                missing.append(probe)
                probe = probe.parent
            self.created.extend(reversed(missing))
        _write_file(target, data)

    def apply(self, contents: dict[str, bytes | None]) -> None:
        for rel, data in contents.items():
            self.touched.add(rel)
            self._write(rel, data)

    def restore(self) -> None:
        for rel in sorted(self.touched):
            self._write(rel, self.originals.get(rel))
        self.touched.clear()
        for folder in reversed(self.created):  # deepest first; only folders apply() made
            try:
                folder.rmdir()
            except OSError:
                pass
        self.created.clear()

    def env(self) -> dict[str, str]:
        env = dict(os.environ)
        paths = [str(self.path)]
        if (self.path / "src").is_dir():
            paths.append(str(self.path / "src"))
        if env.get("PYTHONPATH"):
            paths.append(env["PYTHONPATH"])
        env["PYTHONPATH"] = os.pathsep.join(paths)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["UNDIFF"] = "1"
        return env


@dataclass
class SandboxSet:
    dir: Path
    boxes: list[Sandbox]
    links: list[Path] = field(default_factory=list)

    def cleanup(self) -> bool:
        """Remove the copies. Returns False if something stayed locked; a later run sweeps it up."""
        for link in self.links:
            if _is_link(link):
                _unlink_link(link)
        for attempt in range(4):
            try:
                safe_rmtree(self.dir)
                return True
            except OSError:
                time.sleep(0.5 * (attempt + 1))
        return False


def _populate_from_worktree(root: Path, dest: Path) -> None:
    listed = gitio.git(root, "ls-files", "-c", "-o", "--exclude-standard", "-z").split(b"\0")
    for raw in dict.fromkeys(filter(None, listed)):
        rel = raw.decode()
        src = root / rel
        if src.is_symlink() or not src.is_file():
            continue  # deleted files, submodules and links are left out
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)


def _populate_from_commit(root: Path, head: str, dest: Path) -> None:
    listing = gitio.git(root, "ls-tree", "-r", "-z", "--full-tree", head).split(b"\0")
    entries = []
    for raw in filter(None, listing):
        meta, rel = raw.split(b"\t", 1)
        mode, kind, sha = meta.decode().split(" ")
        if kind == "blob" and mode != "120000":
            entries.append((mode, sha, rel.decode()))
    for start in range(0, len(entries), 2000):
        chunk = entries[start:start + 2000]
        blobs = gitio.cat_blobs(root, [sha for _m, sha, _r in chunk])
        for mode, sha, rel in chunk:
            target = dest / rel
            _write_file(target, blobs[sha])
            if mode == "100755" and os.name != "nt":
                target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _make_link(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(src, dst, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi  # CPython on Windows: directory junctions need no special rights
        _winapi.CreateJunction(str(src), str(dst))


def create_sandboxes(root: Path, cmp: Comparison, changes: list[FileChange], count: int,
                     link: list[str]) -> SandboxSet:
    sweep_stale()
    base = temp_parent() / f"{PREFIX}{secrets.token_hex(4)}"
    base.mkdir(parents=True)
    (base / OWNER).write_text(json.dumps({"pid": os.getpid(), "created": time.time()}))
    originals: dict[str, bytes | None] = {fc.path: fc.after for fc in changes}
    for fc in changes:
        if fc.old_path:
            originals.setdefault(fc.old_path, None)
    sset = SandboxSet(base, [])
    try:
        first = base / "s0"
        first.mkdir()
        if cmp.head is None:
            _populate_from_worktree(root, first)
        else:
            _populate_from_commit(root, cmp.head, first)
        paths = [first]
        for i in range(1, count):
            shutil.copytree(first, base / f"s{i}", symlinks=True)
            paths.append(base / f"s{i}")
        names = list(dict.fromkeys((["node_modules"] if (root / "node_modules").is_dir() else []) + link))
        changed = [p for fc in changes for p in (fc.path, fc.old_path) if p]
        # Never share a folder that holds part of the change: undoing it would write into the real folder.
        names = [n for n in names if not any(p == n or p.startswith(n.rstrip("/") + "/") for p in changed)]
        for p in paths:
            for name in names:
                src, dst = root / name, p / name
                if src.is_dir() and not dst.exists():
                    _make_link(src, dst)
                    sset.links.append(dst)
            sset.boxes.append(Sandbox(p, originals))
    except BaseException:
        sset.cleanup()
        raise
    return sset


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return kernel32.GetLastError() == 5  # access denied: it exists
        code = ctypes.c_ulong()
        try:
            kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        finally:
            kernel32.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def sweep_stale(parent: Path | None = None) -> int:
    """Remove copies left behind by Undiff runs that were killed. Returns how many were removed."""
    parent = parent or temp_parent()
    removed = 0
    try:
        candidates = [d for d in parent.iterdir() if d.name.startswith(PREFIX) and d.is_dir()]
    except OSError:
        return 0
    for d in candidates:
        try:
            owner = json.loads((d / OWNER).read_text())
            stale = not pid_alive(int(owner["pid"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue  # not one of Undiff's copies (or unreadable): never delete it
        if stale:
            try:
                safe_rmtree(d)
                removed += 1
            except OSError:
                pass
    return removed
