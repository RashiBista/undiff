"""Turn changed regions into pieces, classify them, and undo any set of them."""
from __future__ import annotations

import ast
import fnmatch
import posixpath
import re
from typing import Iterable

from .model import FileChange, Piece, Segment

LINE_RE = re.compile(rb"[^\n]*\n|[^\n]+\Z")
MERGE_GAP = 2         # unchanged lines allowed between regions that still form one piece
SPLIT_OVER = 12       # added blocks longer than this are split into functions or members
CLOSER_RE = re.compile(r"^([)\]}]|end\b)")
# Blocks whose members are split apart: classes, structs, objects and similar containers.
CONTAINER_RE = re.compile(
    r"^\s*(export\s+(default\s+)?)?((abstract|public|private|internal|sealed|final|pub|data|static)\s+)*"
    r"(class|struct|impl|interface|trait|enum|object|module|namespace|extension|protocol|record)\b"
    r"|=\s*\{\s*$|^\s*(describe|context)\s*\("
)

TEST_NAMES = ["test_*.py", "*_test.py", "*_test.go", "*.test.*", "*.spec.*", "conftest.py", "*_spec.rb"]
TEST_DIRS = {"tests", "test", "__tests__", "spec"}
DOC_EXTS = {".md", ".markdown", ".rst", ".adoc", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico"}
DOC_STEMS = {"readme", "license", "licence", "changelog", "changes", "contributing", "authors", "notice", "copying"}
LOCK_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "cargo.lock", "poetry.lock", "uv.lock",
              "go.sum", "pipfile.lock", "composer.lock", "gemfile.lock"}
REPORT_NAMES = ["undiff-report*"]

C_STYLE = ("//", "/*", "*/", "* ")
COMMENT_PREFIXES = {
    **{ext: C_STYLE for ext in (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".c", ".h", ".cpp",
                                ".hpp", ".cc", ".cs", ".go", ".rs", ".swift", ".kt", ".kts", ".scala",
                                ".php", ".dart", ".css", ".scss", ".less", ".groovy")},
    **{ext: ("#",) for ext in (".rb", ".sh", ".bash", ".zsh", ".yaml", ".yml", ".toml", ".pl", ".r",
                               ".ex", ".exs", ".ps1", ".cfg", ".conf", ".mk", ".cmake")},
    **{ext: ("--",) for ext in (".sql", ".lua", ".hs", ".elm")},
}
CODE_DIRECTIVES = ("//go:", "#!", "#include", "#define", "#if", "#ifdef", "#ifndef", "#endif",
                   "#else", "#elif", "#pragma", "#undef", "#[", "#![")


def split_lines(data: bytes) -> list[bytes]:
    """Split on \\n only, keeping line endings, exactly as git counts lines."""
    return LINE_RE.findall(data)


def merge_hunks(hunks: Iterable[Segment], gap: int = MERGE_GAP) -> list[Segment]:
    merged: list[Segment] = []
    for h in sorted(hunks, key=lambda s: (s.a0, s.b0)):
        if merged and h.a0 - merged[-1].a1 <= gap and h.b0 - merged[-1].b1 == h.a0 - merged[-1].a1:
            last = merged[-1]
            merged[-1] = Segment(last.b0, h.b1, last.a0, h.a1)
        else:
            merged.append(h)
    return merged


def _indent(line: str) -> int:
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip())


def _blank(line: str) -> bool:
    return not line.strip()


def _split_members(lines: list[str], c0: int, c1: int, outer: int) -> list[list[tuple[int, int]]]:
    """Split a long block such as a class into its members, keeping the header and closing lines together."""
    deeper = [i for i in range(c0 + 1, c1) if not _blank(lines[i]) and _indent(lines[i]) > outer]
    if not deeper:
        return [[(c0, c1)]]
    inner = min(_indent(lines[i]) for i in deeper)
    first = next(i for i in deeper if _indent(lines[i]) == inner)
    end = c1
    while end > first and (_blank(lines[end - 1]) or _indent(lines[end - 1]) < inner):
        end -= 1
    if all(_blank(lines[i]) for i in range(end, c1)):
        end = c1
    cuts = [i for i in range(first + 1, end)
            if _blank(lines[i - 1]) and not _blank(lines[i]) and _indent(lines[i]) == inner]
    if not cuts:
        return [[(c0, c1)]]
    bounds = [first] + cuts + [end]
    header = [(c0, first)] + ([(end, c1)] if end < c1 else [])
    return [header] + [[(bounds[k], bounds[k + 1])] for k in range(len(bounds) - 1)]


def split_block(lines: list[str]) -> list[list[tuple[int, int]]]:
    """Split an added block into pieces at function-like boundaries. Returns relative ranges per piece."""
    n = len(lines)
    nonblank = [i for i in range(n) if not _blank(lines[i])]
    if n <= SPLIT_OVER or not nonblank:
        return [[(0, n)]]
    outer = min(_indent(lines[i]) for i in nonblank)
    cuts = [i for i in range(1, n)
            if _blank(lines[i - 1]) and not _blank(lines[i]) and _indent(lines[i]) == outer
            and not CLOSER_RE.match(lines[i].strip())]
    bounds = [0] + cuts + [n]
    result = []
    for k in range(len(bounds) - 1):
        c0, c1 = bounds[k], bounds[k + 1]
        header = next((lines[i] for i in range(c0, c1) if not _blank(lines[i])), "")
        if c1 - c0 > SPLIT_OVER and CONTAINER_RE.search(header):
            result.extend(_split_members(lines, c0, c1, outer))
        else:
            result.append([(c0, c1)])
    return result


def _matches(path: str, patterns: Iterable[str]) -> bool:
    name = posixpath.basename(path)
    for pattern in patterns:
        if fnmatch.fnmatchcase(path, pattern) or ("/" not in pattern and fnmatch.fnmatchcase(name, pattern)):
            return True
    return False


def path_skip_reason(path: str, exclude: list[str], test_globs: list[str]) -> str | None:
    name = posixpath.basename(path)
    lower = name.lower()
    stem, ext = posixpath.splitext(lower)
    if _matches(path, REPORT_NAMES):
        return "Undiff report"
    if _matches(path, exclude):
        return "excluded by settings"
    if _matches(path, TEST_NAMES) or _matches(path, test_globs) or set(path.split("/")[:-1]) & TEST_DIRS:
        return "test file"
    if ext in DOC_EXTS or stem in DOC_STEMS:
        return "documentation"
    if lower in LOCK_FILES:
        return "lock file"
    return None


def _crlf(lines: list[bytes]) -> bool:
    return bool(lines) and sum(l.endswith(b"\r\n") for l in lines) * 2 > len(lines)


def _adapt(lines: list[bytes], to_crlf: bool) -> list[bytes]:
    out = []
    for line in lines:
        if to_crlf and line.endswith(b"\n") and not line.endswith(b"\r\n"):
            line = line[:-1] + b"\r\n"
        elif not to_crlf and line.endswith(b"\r\n"):
            line = line[:-2] + b"\n"
        out.append(line)
    return out


def undo(fc: FileChange, chosen: Iterable[Piece]) -> bytes | None:
    """The file's content with the chosen pieces undone. None means the file should not exist."""
    chosen = list(chosen)
    if fc.after is None:
        return fc.before if chosen else None
    after = split_lines(fc.after)
    before = split_lines(fc.before or b"")
    convert = _crlf(after) != _crlf(before)
    segments = sorted((s for p in chosen for s in p.segments), key=lambda s: (s.a0, s.a1), reverse=True)
    for s in segments:
        restored = before[s.b0:s.b1]
        after[s.a0:s.a1] = _adapt(restored, _crlf(after)) if convert else restored
    result = b"".join(after)
    if fc.before is None and not result.strip():
        return None
    return result


def _strip_docstrings(tree: ast.AST) -> str:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                node.body = body[1:]
    return ast.dump(tree)


def _comment_only(fc: FileChange, piece: Piece, before_lines: list[str], after_lines: list[str]) -> bool:
    ext = posixpath.splitext(fc.path)[1].lower()
    if ext in (".py", ".pyi"):
        undone = undo(fc, [piece])
        if fc.after is None or undone is None:
            return False
        try:
            return _strip_docstrings(ast.parse(undone)) == _strip_docstrings(ast.parse(fc.after))
        except (SyntaxError, ValueError):
            return False
    changed = []
    for s in piece.segments:
        changed += after_lines[s.a0:s.a1] + before_lines[s.b0:s.b1]
    prefixes = COMMENT_PREFIXES.get(ext, ())
    for line in changed:
        text = line.strip()
        if not text:
            continue
        if text.startswith(CODE_DIRECTIVES) or not prefixes:
            return False
        if not (text.startswith(prefixes) or text == "*"):
            return False
    return True


def _excerpt(segments: list[Segment], before_lines: list[str], after_lines: list[str]) -> str:
    for s in segments:
        for line in after_lines[s.a0:s.a1]:
            if line.strip():
                return line.strip()[:80]
    for s in segments:
        for line in before_lines[s.b0:s.b1]:
            if line.strip():
                return "(removed) " + line.strip()[:70]
    return "(blank lines)"


def _decode(data: bytes | None) -> list[str] | None:
    if data is None:
        return []
    try:
        return [l.decode("utf-8") for l in split_lines(data)]
    except UnicodeDecodeError:
        return None


def build_pieces(changes: list[FileChange], exclude: list[str], test_globs: list[str]) -> list[Piece]:
    pieces: list[Piece] = []
    for fc in changes:
        reason = fc.skip or path_skip_reason(fc.path, exclude, test_globs)
        before_lines, after_lines = _decode(fc.before), _decode(fc.after)
        if reason is None and (before_lines is None or after_lines is None):
            reason = "not UTF-8 text"
        before_lines, after_lines = before_lines or [], after_lines or []

        groups: list[list[Segment]] = []
        for h in merge_hunks(fc.hunks):
            if h.b0 == h.b1 and h.a1 - h.a0 > SPLIT_OVER and reason is None:
                for ranges in split_block(after_lines[h.a0:h.a1]):
                    groups.append([Segment(h.b0, h.b0, h.a0 + r0, h.a0 + r1) for r0, r1 in ranges if r1 > r0])
            else:
                groups.append([h])
        if not groups and fc.skip:
            groups.append([])

        for segments in groups:
            piece = Piece(f"p{len(pieces) + 1}", fc.path, segments, reason,
                          _excerpt(segments, before_lines, after_lines))
            if piece.skip is None and _comment_only(fc, piece, before_lines, after_lines):
                piece.skip = "comments or blank lines only"
            pieces.append(piece)
    return pieces
