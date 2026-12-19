"""The `undiff` command."""
from __future__ import annotations

import argparse
import os
import signal
import sys
import tempfile
from pathlib import Path

from . import __version__, detect, gitio, runner
from .config import ConfigError, load
from .engine import Engine
from .gitio import GitError
from .html import to_html
from .pieces import build_pieces
from .report import EXPLAIN, to_json, to_markdown, to_terminal

EXIT_OK, EXIT_FINDINGS, EXIT_CANT_JUDGE, EXIT_UNRELIABLE, EXIT_INTERRUPTED = 0, 1, 2, 3, 130


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="undiff",
        description="See which parts of a code change your tests would not miss. Undiff undoes each piece "
                    "of the change in a throwaway copy and re-runs your tests. Your files are never changed.",
        epilog="Examples:  undiff   |   undiff main..feature   |   undiff --commit HEAD --test \"pytest -q\"")
    p.add_argument("compare", nargs="?", help="what to compare: a commit to compare from (includes uncommitted "
                   "work), or a range A..B. Default: uncommitted changes, else this branch, else the last commit.")
    p.add_argument("--commit", help="check one commit against its parent")
    p.add_argument("--test", help="command that runs your tests (default: detected)")
    p.add_argument("--build", help="command that builds the project, run before each test run")
    p.add_argument("--jobs", type=int, help="test runs at once (default 1)")
    p.add_argument("--max-runs", type=int, dest="max_runs", help="most test runs to spend (default 100, 0 = no limit)")
    p.add_argument("--timeout", type=float, help="seconds per test run (default: 5x the first run, at least 60)")
    p.add_argument("--strict", action="store_true", default=None, help="exit 1 if any piece is unnoticed")
    p.add_argument("--exclude", action="append", help="file pattern not to check (repeatable)")
    p.add_argument("--tests", action="append", help="extra file pattern treated as test files (repeatable)")
    p.add_argument("--link", action="append", help="ignored folder to share into the copies (repeatable)")
    p.add_argument("--html", metavar="PATH", help="where to write the HTML report (default: temp folder)")
    p.add_argument("--no-html", action="store_true", help="don't write the HTML report")
    p.add_argument("--json", metavar="PATH", help="write JSON results to PATH, or - for standard output")
    p.add_argument("--markdown", metavar="PATH", help="write a Markdown summary to PATH")
    p.add_argument("--verbose", action="store_true", help="also list skipped pieces")
    p.add_argument("--explain", choices=sorted(EXPLAIN), help="explain a result and exit")
    p.add_argument("--version", action="version", version=f"undiff {__version__}")
    return p


def _color_ok(stream) -> bool:
    if os.environ.get("NO_COLOR") or not hasattr(stream, "isatty") or not stream.isatty():
        return False
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)
            mode = ctypes.c_ulong()
            if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                return False
            return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
        except (AttributeError, OSError):
            return False
    return True


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


def _write(path: str, text: str) -> None:
    Path(path).write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.explain:
        print(EXPLAIN[args.explain])
        return EXIT_OK
    for name in ("SIGBREAK", "SIGTERM"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _raise_interrupt)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            # Pipes and files get UTF-8 so JSON and reports survive any code page; consoles keep theirs.
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")

    human = sys.stderr if args.json == "-" else sys.stdout

    def progress(message: str) -> None:
        print(message, file=sys.stderr, flush=True)

    try:
        root = gitio.repo_root(Path.cwd())
        flags = {k: getattr(args, k) for k in ("test", "build", "jobs", "max_runs", "timeout", "strict",
                                                "exclude", "tests", "link")}
        settings = load(root, flags)
        cmp = gitio.resolve(root, args.compare, args.commit)
        command = settings.test or detect.detect_test_command(root)
        if not command:
            print("undiff: couldn't tell how to run your tests. Pass the command, for example:\n"
                  '  undiff --test "pytest -q"\n'
                  'or put  test = "pytest -q"  in a .undiff.toml file at the top of the project.',
                  file=sys.stderr)
            return EXIT_CANT_JUDGE
        progress(f"Checking {cmp.label}, using: {command}")
        changes = gitio.changed_files(root, cmp)
        pieces = build_pieces(changes, settings.exclude, settings.tests)
        report = Engine(root, cmp, changes, pieces, settings, command, progress).run()
    except (GitError, ConfigError) as exc:
        print(f"undiff: {exc}", file=sys.stderr)
        return EXIT_CANT_JUDGE
    except KeyboardInterrupt:
        runner.stop_all()
        print("\nInterrupted. Your project was not changed, and the temporary copies were removed.",
              file=sys.stderr)
        return EXIT_INTERRUPTED
    except Exception as exc:  # never let a crash look like exit 1 ("unnoticed pieces found")
        print(f"undiff: something went wrong and the check could not finish: {type(exc).__name__}: {exc}\n"
              "Your project was not changed. Please report this, with the message above, as an issue.",
              file=sys.stderr)
        return EXIT_CANT_JUDGE

    print(to_terminal(report, _color_ok(human), args.verbose), file=human)
    if report.status == "ok" and not args.no_html:
        path = args.html or str(Path(tempfile.gettempdir()) / f"undiff-report-{root.name}.html")
        _write(path, to_html(report, changes))
        print(f"Report: {path}", file=human)
    if args.json == "-":
        print(to_json(report))
    elif args.json:
        _write(args.json, to_json(report))
    if args.markdown:
        _write(args.markdown, to_markdown(report))

    if report.status == "baseline_failed":
        return EXIT_CANT_JUDGE
    if report.status == "nothing":
        return EXIT_OK
    if not report.reliable:
        return EXIT_UNRELIABLE
    if settings.strict and report.unnoticed:
        return EXIT_FINDINGS
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
