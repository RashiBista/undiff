"""The staged undo-and-retest engine (product document, section 7.6)."""
from __future__ import annotations

import concurrent.futures as cf
import queue
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import runner
from .config import Settings
from .gitio import Comparison
from .model import FileChange, Piece
from .pieces import undo
from .sandbox import create_sandboxes

UNNOTICED, NOT_LOADED, NOTICED = "unnoticed", "not_loaded", "noticed"
BREAKS, SKIPPED, CANT_TELL = "breaks_loading", "skipped", "cant_tell"
VERDICTS = [UNNOTICED, NOT_LOADED, CANT_TELL, BREAKS, NOTICED, SKIPPED]
WHOLE_CHANGE = "the whole change can be undone"
WHOLE_FILE = "the whole file can be undone"
OVER_LIMIT = "over run limit"
BASELINE_LIMIT = 1800.0
RESERVED = 2  # joint check and control run always get their runs
CANARY = b"undiff canary )]} ((( <<<< this file was broken on purpose by undiff >>>>\n"
OUTPUT_LINES = 40

PASS, FAIL, LOAD, TIMEOUT, BUDGET = "pass", "fail", "load", "timeout", "budget"


@dataclass
class Outcome:
    kind: str
    output: str = ""
    seconds: float = 0.0


@dataclass
class PieceResult:
    piece: Piece
    verdict: str
    reason: str | None = None
    group: str | None = None
    together_ok: bool | None = None
    output: str | None = None


@dataclass
class Report:
    comparison: Comparison
    test_command: str | None
    results: list[PieceResult] = field(default_factory=list)
    status: str = "ok"            # ok, nothing or baseline_failed
    runs: int = 0
    seconds: float = 0.0
    baseline_seconds: float | None = None
    baseline_output: str | None = None
    reliable: bool = True
    warnings: list[str] = field(default_factory=list)
    estimate: int | None = None

    def counts(self) -> dict[str, int]:
        counts = {v: 0 for v in VERDICTS}
        for r in self.results:
            counts[r.verdict] += 1
        return counts

    @property
    def checked(self) -> int:
        return sum(1 for r in self.results if r.verdict not in (SKIPPED,))

    @property
    def unnoticed(self) -> list[PieceResult]:
        return [r for r in self.results if r.verdict in (UNNOTICED, NOT_LOADED)]


def _tail(text: str, n: int = OUTPUT_LINES) -> str:
    return "\n".join(text.splitlines()[-n:])


def _duration(seconds: float) -> str:
    if seconds < 90:
        return f"{max(1, round(seconds))} s"
    if seconds < 5400:
        return f"{round(seconds / 60)} min"
    return f"{seconds / 3600:.1f} h"


class Engine:
    def __init__(self, root: Path, cmp: Comparison, changes: list[FileChange], pieces: list[Piece],
                 settings: Settings, test_command: str, progress: Callable[[str], None] | None = None):
        self.root, self.cmp, self.changes, self.pieces = root, cmp, changes, pieces
        self.settings, self.command = settings, test_command
        self.progress = progress or (lambda message: None)
        self.files = {fc.path: fc for fc in changes}
        self.runs = 0
        self.timeout: float | None = settings.timeout
        self._lock = threading.Lock()
        self._cache: dict[frozenset[str], Outcome] = {}
        self._compiles: dict[str, bool] = {}

    # --- running -----------------------------------------------------------------------------
    def _take_run(self, reserved: bool) -> bool:
        with self._lock:
            limit = self.settings.max_runs
            if not reserved and limit and self.runs + RESERVED >= limit:
                return False
            self.runs += 1
            return True

    def _contents(self, pieces: list[Piece]) -> dict[str, bytes | None]:
        by_file: dict[str, list[Piece]] = defaultdict(list)
        for p in pieces:
            by_file[p.path].append(p)
        return {path: undo(self.files[path], ps) for path, ps in by_file.items()}

    def _after_compiles(self, path: str) -> bool:
        """Only trust the compile check for files this interpreter can parse as they are."""
        if path not in self._compiles:
            after = self.files[path].after if path in self.files else None
            try:
                compile(after or b"", path, "exec", dont_inherit=True)
                self._compiles[path] = True
            except (SyntaxError, ValueError):
                self._compiles[path] = False
        return self._compiles[path]

    def _precheck(self, contents: dict[str, bytes | None]) -> str | None:
        for path, data in contents.items():
            if data is not None and path.endswith(".py") and self._after_compiles(path):
                try:
                    compile(data, path, "exec", dont_inherit=True)
                except (SyntaxError, ValueError) as exc:
                    return f"Undoing this makes {path} fail to compile: {exc}"
        return None

    def _attempt(self, contents: dict[str, bytes | None], *, precheck: bool = True,
                 reserved: bool = False) -> Outcome:
        if precheck:
            problem = self._precheck(contents)
            if problem:
                return Outcome(LOAD, problem)
        if not self._take_run(reserved):
            return Outcome(BUDGET)
        box = self._boxes.get()
        try:
            box.apply(contents)
            env = box.env()
            if self.settings.build:
                built = runner.run(self.settings.build, box.path, env, self.timeout)
                if built.timed_out:
                    return Outcome(TIMEOUT, built.output)
                if not built.passed:
                    return Outcome(LOAD, built.output)
            result = runner.run(self.command, box.path, env, self.timeout)
        finally:
            box.restore()
            self._boxes.put(box)
        if result.timed_out:
            kind = TIMEOUT
        elif result.passed:
            kind = PASS
        elif runner.is_load_error(self.command, result):
            kind = LOAD
        else:
            kind = FAIL
        return Outcome(kind, result.output, result.seconds)

    def _try_pieces(self, pieces: list[Piece]) -> Outcome:
        key = frozenset(p.id for p in pieces)
        if key in self._cache:
            return self._cache[key]
        outcome = self._attempt(self._contents(pieces))
        if outcome.kind != BUDGET:
            self._cache[key] = outcome
        return outcome

    def _parallel(self, jobs: list[Callable[[], Outcome]]) -> list[Outcome]:
        if self.settings.jobs <= 1 or len(jobs) <= 1:
            return [job() for job in jobs]
        pool = cf.ThreadPoolExecutor(max_workers=self.settings.jobs)
        futures = [pool.submit(job) for job in jobs]
        try:
            pending = set(futures)
            while pending:  # short waits keep Ctrl-C responsive in the main thread
                _done, pending = cf.wait(pending, timeout=0.2)
            return [f.result() for f in futures]
        except BaseException:
            runner.stop_all()
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        finally:
            pool.shutdown(wait=True)

    # --- verdicts ----------------------------------------------------------------------------
    def _judge(self, piece: Piece, outcome: Outcome) -> PieceResult:
        if outcome.kind == PASS:
            return PieceResult(piece, UNNOTICED)
        if outcome.kind == FAIL:
            return PieceResult(piece, NOTICED, output=_tail(outcome.output))
        if outcome.kind == LOAD:
            return PieceResult(piece, BREAKS, output=_tail(outcome.output))
        if outcome.kind == TIMEOUT:
            return PieceResult(piece, CANT_TELL, reason="a test run timed out", output=_tail(outcome.output))
        return PieceResult(piece, SKIPPED, reason=OVER_LIMIT)

    def run(self) -> Report:
        started = time.monotonic()
        report = Report(self.cmp, self.command)
        results: dict[str, PieceResult] = {}
        checkable = [p for p in self.pieces if p.skip is None]
        for p in self.pieces:
            if p.skip is not None:
                results[p.id] = PieceResult(p, SKIPPED, reason=p.skip)
        if not checkable:
            report.status = "nothing"
            report.results = [results[p.id] for p in self.pieces]
            return report

        runner.reset()
        sset = create_sandboxes(self.root, self.cmp, self.changes, max(1, self.settings.jobs),
                                self.settings.link)
        self._boxes: queue.Queue = queue.Queue()
        for box in sset.boxes:
            self._boxes.put(box)
        try:
            self._stages(report, results, checkable)
        finally:
            runner.stop_all()
            runner.reset()
            if not sset.cleanup():
                report.warnings.append(f"Some temporary files could not be removed ({sset.dir}). "
                                       "A later run of undiff removes them.")
        report.results = [results[p.id] for p in self.pieces if p.id in results]
        report.runs = self.runs
        report.seconds = time.monotonic() - started
        return report

    def _stages(self, report: Report, results: dict[str, PieceResult], checkable: list[Piece]) -> None:
        by_file: dict[str, list[Piece]] = defaultdict(list)
        for p in checkable:
            by_file[p.path].append(p)

        # 1. Baseline
        self.progress(f"Running your tests on the change as it is: {self.command}")
        timeout, self.timeout = self.timeout, self.timeout or BASELINE_LIMIT
        baseline = self._attempt({}, precheck=False, reserved=True)
        self.timeout = timeout
        report.baseline_output = _tail(baseline.output, 60)
        if baseline.kind != PASS:
            report.status = "baseline_failed"
            if baseline.kind == TIMEOUT:
                limit = _duration(self.timeout or BASELINE_LIMIT)
                report.baseline_output = f"The tests did not finish within {limit}.\n" + report.baseline_output
            return
        report.baseline_output = None
        # 2. Estimate and budget
        took = baseline.seconds
        report.baseline_seconds = took
        if self.timeout is None:
            self.timeout = max(60.0, 5 * took)
        multi = sum(1 for ps in by_file.values() if len(ps) > 1) if len(by_file) > 1 else 0
        estimate = 1 + 1 + multi + len(checkable) + len(by_file) + RESERVED
        report.estimate = estimate
        per_job = took * estimate / max(1, self.settings.jobs)
        self.progress(f"Tests pass ({took:.1f} s). {len(checkable)} piece{'s' if len(checkable) != 1 else ''} to check, at most {estimate} "
                      f"test runs (about {_duration(per_job)}).")
        if self.settings.max_runs and estimate > self.settings.max_runs:
            self.progress(f"That is more than the run limit of {self.settings.max_runs}. Pieces not reached "
                          f"will be listed as skipped; use --max-runs {estimate} to check them all.")

        # 3. Undo everything
        self.progress("Undoing every piece at once...")
        everything = self._try_pieces(checkable)
        if everything.kind == PASS:
            for p in checkable:
                results[p.id] = PieceResult(p, UNNOTICED, group=WHOLE_CHANGE)
        elif everything.kind == BUDGET:
            for p in checkable:
                results[p.id] = PieceResult(p, SKIPPED, reason=OVER_LIMIT)
        else:
            # 4. Per file (files with 2+ pieces), together with single-piece files
            groups = [ps for ps in by_file.values() if len(ps) > 1]
            singles = [ps[0] for ps in by_file.values() if len(ps) == 1]
            if groups:
                self.progress(f"Undoing {len(groups)} files one at a time...")
            jobs = [lambda ps=ps: self._try_pieces(ps) for ps in groups]
            jobs += [lambda p=p: self._try_pieces([p]) for p in singles]
            outcomes = self._parallel(jobs)
            remaining: list[Piece] = []
            for ps, outcome in zip(groups, outcomes[:len(groups)]):
                if outcome.kind == PASS:
                    for p in ps:
                        results[p.id] = PieceResult(p, UNNOTICED, group=WHOLE_FILE)
                elif outcome.kind == BUDGET:
                    for p in ps:
                        results[p.id] = PieceResult(p, SKIPPED, reason=OVER_LIMIT)
                else:
                    remaining.extend(ps)
            for p, outcome in zip(singles, outcomes[len(groups):]):
                results[p.id] = self._judge(p, outcome)
            # 5. Per piece, largest first
            remaining.sort(key=lambda p: -sum(max(s.a1 - s.a0, s.b1 - s.b0) for s in p.segments))
            if remaining:
                self.progress(f"Undoing {len(remaining)} pieces one at a time...")
            outcomes = self._parallel([lambda p=p: self._try_pieces([p]) for p in remaining])
            for p, outcome in zip(remaining, outcomes):
                results[p.id] = self._judge(p, outcome)

        # 6. Not loaded check
        self._not_loaded(report, results, by_file)
        # 7. Joint check
        self._joint(report, results)
        # 8. Control run
        self.progress("Running your tests once more on the change as it is...")
        control = self._attempt({}, precheck=False, reserved=True)
        if control.kind != PASS:
            report.reliable = False
            report.warnings.append(
                "Your tests failed on the unchanged code at the end of the run, so they are flaky or depend "
                "on run order or leftover files. The results above can't be trusted.")

    def _not_loaded(self, report: Report, results: dict[str, PieceResult],
                    by_file: dict[str, list[Piece]]) -> None:
        files = [path for path, ps in by_file.items()
                 if self.files[path].after is not None and any(results[p.id].verdict == UNNOTICED for p in ps)]
        if not files:
            return
        self.progress("Checking whether the tests load the files with unnoticed pieces...")
        loaded_files = [path for path in by_file if self.files[path].after is not None]
        unloaded: list[str] = []
        together = self._attempt({path: CANARY for path in files}, precheck=False) if len(files) > 1 else None
        if together is not None and together.kind == PASS:
            unloaded = files
        else:
            outcomes = self._parallel([lambda f=f: self._attempt({f: CANARY}, precheck=False) for f in files])
            unloaded = [f for f, o in zip(files, outcomes) if o.kind == PASS]
        for path in unloaded:
            for p in by_file[path]:
                if results[p.id].verdict == UNNOTICED:
                    results[p.id].verdict = NOT_LOADED
        if unloaded and set(unloaded) == set(loaded_files):
            report.warnings.append(
                "No test loaded any of the changed files. Either no test uses this code yet, or the tests "
                "load your project from somewhere else (for example an installed copy of the package). If you "
                "expected tests to cover it, check how they import the project.")

    def _joint(self, report: Report, results: dict[str, PieceResult]) -> None:
        found = [r for r in results.values() if r.verdict in (UNNOTICED, NOT_LOADED)]
        if not found:
            return
        key = frozenset(r.piece.id for r in found)
        cached = self._cache.get(key)
        if cached is not None and cached.kind == PASS:
            outcome = cached
        else:
            self.progress("Undoing all unnoticed pieces together...")
            outcome = self._attempt(self._contents([r.piece for r in found]), reserved=True)
        if outcome.kind in (FAIL, LOAD):
            for r in found:
                r.together_ok = False
            report.warnings.append(
                f"These {len(found)} pieces can each be undone on its own, but not all at once: at least one "
                "of them is needed. Look at them together.")
        elif outcome.kind == PASS:
            for r in found:
                r.together_ok = True
