"""Read-only access to git: what to compare, and what changed.

Undiff never runs a git command that writes to the repository. GIT_OPTIONAL_LOCKS=0
stops even `git status` from refreshing the index file.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .model import FileChange, Segment
from .pieces import split_lines

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
DIFF_FLAGS = ["--no-ext-diff", "--no-textconv", "--no-color", "-M"]
HUNK_RE = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.M)


class GitError(Exception):
    """A problem with git or the repository, worded for the user."""


@dataclass(frozen=True)
class Comparison:
    kind: str          # uncommitted, branch, commit, range or since
    base: str          # commit (or empty tree) the change starts from
    head: str | None   # commit the change ends at; None means the working tree
    label: str         # how the choice is described to the user


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def explain_git_error(stderr: str, args: tuple[str, ...]) -> str:
    if "dubious ownership" in stderr:
        fix = re.search(r"git config --global --add safe\.directory \S+", stderr)
        command = fix.group(0) if fix else "git config --global --add safe.directory <folder>"
        return (
            "git refuses to read this folder because it belongs to another user account "
            '("dubious ownership").\n'
            f"If you trust it, run:\n  {command}\n"
            "then run undiff again. Undiff does not change git settings itself."
        )
    if "not a git repository" in stderr:
        return "This folder is not inside a git repository. Run undiff from inside your project's git repository."
    return f"git {args[0] if args else ''} failed: {stderr.strip()}"


def git(root: Path | str, *args: str, input: bytes | None = None, check: bool = True) -> bytes:
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotePath=false", "-c", "diff.autoRefreshIndex=false", "--no-pager", *args],
            cwd=root, env=_env(), input=input, capture_output=True,
        )
    except FileNotFoundError:
        raise GitError("git is not installed or not on PATH. Install git, then run undiff again.") from None
    if check and proc.returncode != 0:
        raise GitError(explain_git_error(proc.stderr.decode(errors="replace"), args))
    return proc.stdout


def repo_root(path: Path | str) -> Path:
    out = git(path, "rev-parse", "--show-toplevel").decode().strip()
    return Path(out)


def rev(root: Path, ref: str) -> str:
    out = git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
    sha = out.decode().strip()
    if not sha:
        raise GitError(f"git can't find '{ref}'. Check the branch, tag or commit name and try again.")
    return sha


def _short(sha: str) -> str:
    return sha[:7]


def _has_head(root: Path) -> bool:
    return bool(git(root, "rev-parse", "--verify", "--quiet", "HEAD", check=False).strip())


def _is_dirty(root: Path) -> bool:
    out = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignore-submodules=dirty")
    return bool(out.strip(b"\0"))


def _current_branch(root: Path) -> str | None:
    out = git(root, "symbolic-ref", "--short", "-q", "HEAD", check=False).decode().strip()
    return out or None


def _ref_exists(root: Path, ref: str) -> bool:
    return bool(git(root, "rev-parse", "--verify", "--quiet", ref, check=False).strip())


def _main_branch(root: Path) -> str | None:
    remote_head = git(root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", check=False)
    remote_head = remote_head.decode().strip()
    candidates = []
    if remote_head:
        candidates += [remote_head.split("/", 1)[-1], remote_head]
    candidates += ["main", "master", "origin/main", "origin/master"]
    for name in candidates:
        if _ref_exists(root, name):
            return name
    return None


def _first_parent(root: Path, sha: str) -> str:
    parts = git(root, "rev-list", "--parents", "-n", "1", sha).decode().split()
    if len(parts) > 1:
        return parts[1]
    if git(root, "rev-parse", "--is-shallow-repository").strip() == b"true":
        raise GitError("This is a shallow clone, so the parent of the commit isn't available. Fetch more "
                       "history (for example actions/checkout with fetch-depth: 0), then run undiff again.")
    return EMPTY_TREE


def resolve(root: Path, spec: str | None = None, commit: str | None = None) -> Comparison:
    """Choose what to compare, following section 6.2 of the product document."""
    if commit:
        sha = rev(root, commit)
        return Comparison("commit", _first_parent(root, sha), sha,
                          f"commit {_short(sha)} against its parent")
    if spec:
        if "..." in spec:
            a, b = spec.split("...", 1)
            a_sha, b_sha = rev(root, a or "HEAD"), rev(root, b or "HEAD")
            base = git(root, "merge-base", a_sha, b_sha).decode().strip()
            return Comparison("range", base, b_sha, f"{spec} (from where they split)")
        if ".." in spec:
            a, b = spec.split("..", 1)
            return Comparison("range", rev(root, a or "HEAD"), rev(root, b or "HEAD"), spec)
        return Comparison("since", rev(root, spec), None,
                          f"changes since {spec}, including uncommitted work")
    if not _has_head(root):
        raise GitError("This repository has no commits yet, so there is nothing to compare against. "
                       "Make a first commit, then run undiff.")
    head = rev(root, "HEAD")
    if _is_dirty(root):
        return Comparison("uncommitted", head, None, "your uncommitted changes against HEAD")
    branch, main = _current_branch(root), _main_branch(root)
    if branch and main and branch != main.split("/")[-1]:
        base = git(root, "merge-base", head, main, check=False).decode().strip()
        if base and base != head:
            return Comparison("branch", base, head,
                              f"branch {branch} against {main} (split at {_short(base)})")
    return Comparison("commit", _first_parent(root, head), head, "the last commit against its parent")


@dataclass
class _Entry:
    status: str
    path: str
    old_path: str | None
    mode_before: str
    mode_after: str
    sha_before: str
    sha_after: str


def _parse_raw(data: bytes) -> list[_Entry]:
    tokens = data.split(b"\0")
    entries, i = [], 0
    while i < len(tokens):
        token = tokens[i]
        if not token.startswith(b":"):
            i += 1
            continue
        m1, m2, s1, s2, status = token[1:].decode().split(" ")
        if status[0] in "RC":
            old, new = tokens[i + 1].decode(), tokens[i + 2].decode()
            i += 3
        else:
            old, new = None, tokens[i + 1].decode()
            i += 2
        entries.append(_Entry(status[0], new, old, m1, m2, s1, s2))
    return entries


def _hunks(section: bytes) -> list[Segment]:
    result = []
    for m in HUNK_RE.finditer(section):
        os_, oc, ns, nc = (int(v) if v is not None else 1 for v in m.groups())
        b0 = os_ if oc == 0 else os_ - 1
        a0 = ns if nc == 0 else ns - 1
        result.append(Segment(b0, b0 + oc, a0, a0 + nc))
    return result


def _sections(patch: bytes) -> list[bytes]:
    return re.split(rb"(?m)^diff --git ", patch)[1:]


def cat_blobs(root: Path, shas: list[str]) -> dict[str, bytes]:
    wanted = [s for s in dict.fromkeys(shas) if s and set(s) != {"0"}]
    if not wanted:
        return {}
    out = git(root, "cat-file", "--batch", input=("\n".join(wanted) + "\n").encode())
    blobs, pos = {}, 0
    for sha in wanted:
        nl = out.index(b"\n", pos)
        header = out[pos:nl].split()
        if len(header) < 3 or header[1] == b"missing":
            raise GitError(f"git could not read object {sha}.")
        size = int(header[2])
        blobs[sha] = out[nl + 1: nl + 1 + size]
        pos = nl + 1 + size + 1
    return blobs


def _is_binary(data: bytes | None) -> bool:
    return data is not None and b"\0" in data[:8000]


def changed_files(root: Path, cmp: Comparison) -> list[FileChange]:
    """Every changed file with its before and after bytes and its changed regions."""
    sides = [cmp.base] + ([cmp.head] if cmp.head else [])
    entries = _parse_raw(git(root, "diff", "--raw", "-z", *DIFF_FLAGS, *sides, "--"))
    patch = git(root, "diff", "-U0", *DIFF_FLAGS, *sides, "--")
    sections = _sections(patch)
    if len(sections) != len(entries):  # e.g. type changes split into two; read one file at a time
        sections = []
        for e in entries:
            paths = [e.path] + ([e.old_path] if e.old_path else [])
            found = _sections(git(root, "diff", "-U0", *DIFF_FLAGS, *sides, "--", *paths))
            sections.append(found[0] if found else b"")

    readable = [e for e in entries if not {e.mode_before, e.mode_after} & {"160000", "120000"}]
    blobs = cat_blobs(root, [e.sha_before for e in readable] +
                      ([e.sha_after for e in readable] if cmp.head else []))
    changes = []
    for e, section in zip(entries, sections):
        before = None if e.status == "A" else blobs.get(e.sha_before, b"")
        if e.status == "D":
            after = None
        elif cmp.head:
            after = blobs.get(e.sha_after, b"")
        else:
            path = root / e.path
            after = path.read_bytes() if path.is_file() else None
        skip = None
        modes = {e.mode_before, e.mode_after}
        if "160000" in modes:
            skip = "submodule"
        elif "120000" in modes:
            skip = "symbolic link"
        elif e.status == "T":
            skip = "file type changed"
        elif b"\nBinary files " in section or b"GIT binary patch" in section \
                or _is_binary(before) or _is_binary(after):
            skip = "binary file"
        changes.append(FileChange(e.path, e.old_path, e.status, before, after,
                                  [] if skip else _hunks(section), skip))

    if cmp.head is None:
        untracked = git(root, "ls-files", "-o", "--exclude-standard", "-z").split(b"\0")
        for raw in filter(None, untracked):
            path = raw.decode()
            full = root / path
            if raw.endswith(b"/") or full.is_symlink() or not full.is_file():
                continue  # nested repositories, links and folders are left out, as in the copies
            data = full.read_bytes()
            skip = "binary file" if _is_binary(data) else None
            n = len(split_lines(data))
            hunks = [] if skip or n == 0 else [Segment(0, 0, 0, n)]
            changes.append(FileChange(path, None, "A", None, data, hunks, skip))
    return changes
