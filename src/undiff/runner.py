"""Run a command with a time limit, and stop only the processes Undiff started."""
from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

KEEP_LINES = 200
POLL = 0.5
PYTEST_LOAD_CODES = {2, 4, 5}
LOAD_PATTERNS = re.compile(
    r"SyntaxError|IndentationError|ImportError while importing|errors? during collection|"
    r"Cannot find module|error TS\d+|could not compile|\[build failed\]|build failed|"
    r"ModuleNotFoundError: No module named"
)

_live: set[subprocess.Popen] = set()
_lock = threading.Lock()
_stopping = threading.Event()


@dataclass
class RunResult:
    code: int | None
    seconds: float
    output: str
    timed_out: bool

    @property
    def passed(self) -> bool:
        return self.code == 0 and not self.timed_out


def _kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def kill_all() -> None:
    """Stop every process tree Undiff started that is still running."""
    with _lock:
        procs = list(_live)
    for proc in procs:
        _kill_tree(proc)


def stop_all() -> None:
    """Interrupt: stop running trees and refuse to start new ones until reset()."""
    _stopping.set()
    kill_all()


def reset() -> None:
    _stopping.clear()


def _tail(data: bytes) -> str:
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    lines = text.splitlines()
    return "\n".join(lines[-KEEP_LINES:])


def run(command: str, cwd: Path, env: dict[str, str], timeout: float | None) -> RunResult:
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    started = time.monotonic()
    proc = subprocess.Popen(command, shell=True, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs)
    with _lock:
        _live.add(proc)
    if _stopping.is_set():
        _kill_tree(proc)
    deadline = None if timeout is None else started + timeout
    try:
        while True:
            # Short waits return control to Python so Ctrl-C is handled promptly on every platform.
            wait = POLL if deadline is None else max(0.0, min(POLL, deadline - time.monotonic()))
            try:
                out, _ = proc.communicate(timeout=wait)
                return RunResult(proc.returncode, time.monotonic() - started, _tail(out), False)
            except subprocess.TimeoutExpired:
                if deadline is not None and time.monotonic() >= deadline:
                    break
        _kill_tree(proc)
        try:
            out, _ = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            out = b""
        return RunResult(None, time.monotonic() - started, _tail(out), True)
    except BaseException:
        _kill_tree(proc)
        raise
    finally:
        with _lock:
            _live.discard(proc)


def is_load_error(command: str, result: RunResult) -> bool:
    """True when a failure looks like the code would not compile or import, not a failing test."""
    if result.passed or result.timed_out:
        return False
    if "pytest" in command:
        return result.code in PYTEST_LOAD_CODES  # pytest's exit code is reliable; its output may quote anything
    return bool(LOAD_PATTERNS.search(result.output))
