import itertools

from undiff.model import FileChange, Segment
from undiff.pieces import build_pieces, merge_hunks, split_lines, undo


def change(path, before, after, hunks, status="M"):
    return FileChange(path=path, old_path=None, status=status, before=before, after=after,
                      hunks=hunks, skip=None)


def pieces_for(fc, **kw):
    return build_pieces([fc], exclude=kw.get("exclude", []), test_globs=kw.get("tests", []))


def test_split_lines_only_on_newline():
    assert split_lines(b"a\rb\nc\r\nd") == [b"a\rb\n", b"c\r\n", b"d"]
    assert split_lines(b"") == []


def test_hunks_close_together_merge():
    hunks = [Segment(0, 1, 0, 1), Segment(3, 4, 3, 4), Segment(10, 11, 10, 11)]
    assert merge_hunks(hunks) == [Segment(0, 4, 0, 4), Segment(10, 11, 10, 11)]


def numbered(n, prefix="l"):
    return "".join(f"{prefix}{i}\n" for i in range(n))


def test_large_addition_splits_at_top_level_blocks():
    funcs = "".join(f"def f{i}():\n    a = {i}\n    b = {i}\n    return a + b\n\n" for i in range(4))
    after = ("x = 1\n" + funcs).encode()
    fc = change("m.py", b"x = 1\n", after, [Segment(1, 1, 1, 21)])
    ps = pieces_for(fc)
    assert [p.excerpt for p in ps] == ["def f0():", "def f1():", "def f2():", "def f3():"]
    assert ps[0].lines == [(2, 6)]


def test_class_members_split_with_header_and_closing_together():
    body = "class Box {\n" + "".join(
        f"  m{i}() {{\n    const a = {i};\n    return a;\n  }}\n\n" for i in range(3)) + "}\n"
    fc = change("box.js", b"", body.encode(), [Segment(0, 0, 0, body.count("\n"))], status="A")
    fc.before = None
    ps = pieces_for(fc)
    header = ps[0]
    assert header.excerpt == "class Box {"
    assert len(header.segments) == 2  # opening line + closing brace
    assert [p.excerpt for p in ps[1:]] == ["m0() {", "m1() {", "m2() {"]


def test_long_function_stays_one_piece():
    body = ("    def clear_cells() -> None:\n        nonlocal generation\n        running = False\n\n"
            "        cells.clear()\n        walls.clear()\n\n        generation = 0\n        draw()\n\n"
            "        log('cleared')\n        save()\n        notify()\n        return None\n")
    n = body.count("\n")
    fc = change("s.py", b"", body.encode(), [Segment(0, 0, 0, n)])
    [p] = pieces_for(fc)
    assert p.lines == [(1, n)]


def test_object_literal_members_split():
    body = "const api = {\n" + "".join(
        f"  get{i}() {{\n    return fetch('/{i}');\n  }},\n\n" for i in range(3)) + "};\n"
    fc = change("api.js", b"", body.encode(), [Segment(0, 0, 0, body.count("\n"))])
    ps = pieces_for(fc)
    assert [p.excerpt for p in ps] == ["const api = {", "get0() {", "get1() {", "get2() {"]


def test_undo_any_subset_reconstructs_exactly():
    before = numbered(40).encode()
    after_lines = numbered(40).splitlines(keepends=True)
    after_lines[2] = "changed2\n"
    after_lines[20:22] = ["new\n"]
    del after_lines[34]  # original line 35; the list is one shorter after the edit above
    after = "".join(after_lines).encode()
    hunks = [Segment(2, 3, 2, 3), Segment(20, 22, 20, 21), Segment(35, 36, 34, 34)]
    fc = change("t.txt", before, after, hunks)
    ps = pieces_for(fc)
    assert len(ps) == 3
    assert undo(fc, ps) == before
    for chosen in itertools.combinations(ps, 1):
        result = undo(fc, list(chosen))
        assert result != after and result != before


def test_crlf_file_keeps_crlf_when_undone():
    before = b"a\nb\nc\n"          # as stored in git
    after = b"a\r\nB\r\nc\r\n"      # as checked out on Windows
    fc = change("w.py", before, after, [Segment(1, 2, 1, 2)])
    [p] = pieces_for(fc)
    assert undo(fc, [p]) == b"a\r\nb\r\nc\r\n"


def test_added_file_fully_undone_disappears_and_deleted_file_comes_back():
    added = change("n.py", None, b"x = 1\n", [Segment(0, 0, 0, 1)], status="A")
    assert undo(added, pieces_for(added)) is None
    deleted = change("d.py", b"x = 1\ny = 2\n", None, [Segment(0, 2, 0, 0)], status="D")
    [p] = pieces_for(deleted)
    assert undo(deleted, [p]) == b"x = 1\ny = 2\n"


def test_classification_reasons():
    def reason(path, **kw):
        fc = change(path, b"x = 1\n", b"x = 2\n", [Segment(0, 1, 0, 1)])
        return pieces_for(fc, **kw)[0].skip

    assert reason("tests/test_a.py") == "test file"
    assert reason("src/a_test.go") == "test file"
    assert reason("web/a.spec.ts") == "test file"
    assert reason("conftest.py") == "test file"
    assert reason("README.md") == "documentation"
    assert reason("LICENSE") == "documentation"
    assert reason("requirements.txt") is None
    assert reason("package-lock.json") == "lock file"
    assert reason("undiff-report.html") == "Undiff report"
    assert reason("migrations/0001.py", exclude=["migrations/**"]) == "excluded by settings"
    assert reason("checks/a.py", tests=["checks/**"]) == "test file"
    assert reason("src/a.py") is None


def test_comment_only_pieces_are_skipped():
    py = change("a.py", b"x = 1\n", b"# note\nx = 1\n", [Segment(0, 0, 0, 1)])
    assert pieces_for(py)[0].skip == "comments or blank lines only"
    doc_before = b'def f():\n    return 1\n'
    doc_after = b'def f():\n    """Explain."""\n    return 1\n'
    doc = change("d.py", doc_before, doc_after, [Segment(1, 1, 1, 2)])
    assert pieces_for(doc)[0].skip == "comments or blank lines only"
    js = change("a.js", b"x()\n", b"// why\nx()\n", [Segment(0, 0, 0, 1)])
    assert pieces_for(js)[0].skip == "comments or blank lines only"
    go = change("a.go", b"package a\n", b"//go:build linux\npackage a\n", [Segment(0, 0, 0, 1)])
    assert pieces_for(go)[0].skip is None
    code = change("b.py", b"x = 1\n", b"x = 1  # tweak\ny = 2\n", [Segment(0, 1, 0, 2)])
    assert pieces_for(code)[0].skip is None


def test_non_utf8_is_skipped():
    fc = change("l1.txt", b"caf\xe9\n", b"caf\xe8\n", [Segment(0, 1, 0, 1)])
    assert pieces_for(fc)[0].skip == "not UTF-8 text"


def test_piece_ids_and_pure_deletion_lines():
    fc = change("a.py", b"a\nb\nc\n", b"a\nc\n", [Segment(1, 2, 1, 1)])
    [p] = pieces_for(fc)
    assert p.id == "p1"
    assert p.lines == [(1, 1)]
    assert p.excerpt == "(removed) b"
