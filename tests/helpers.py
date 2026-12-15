"""Helpers for building small git repositories in tests."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}

PY = sys.executable


def git(repo: Path, *args: str) -> str:
    env = dict(os.environ, **GIT_ENV)
    result = subprocess.run(
        ["git", "-c", "init.defaultBranch=main", *args],
        cwd=repo, env=env, capture_output=True, check=True,
    )
    return result.stdout.decode()


def write(repo: Path, files: dict[str, str | bytes | None]) -> None:
    for name, content in files.items():
        path = repo / name
        if content is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        data = content.encode() if isinstance(content, str) else content
        path.write_bytes(data)


def commit(repo: Path, message: str = "change") -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD").strip()


def make_repo(path: Path, files: dict[str, str | bytes | None]) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q")
    write(path, files)
    commit(path, "base")
    return path


def snapshot(repo: Path) -> dict[str, str]:
    """Hash every file under the repository, including .git."""
    result = {}
    for root, _dirs, names in os.walk(repo):
        for name in names:
            full = Path(root) / name
            result[full.relative_to(repo).as_posix()] = hashlib.sha256(full.read_bytes()).hexdigest()
    return result
