import pytest

from helpers import commit, git, make_repo, write
from undiff import gitio
from undiff.gitio import EMPTY_TREE, GitError


def test_uncommitted_changes_are_chosen_first(tmp_path):
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    write(repo, {"a.py": "x = 2\n"})
    cmp = gitio.resolve(repo)
    assert cmp.kind == "uncommitted"
    assert cmp.head is None
    assert cmp.base == git(repo, "rev-parse", "HEAD").strip()
    assert "uncommitted" in cmp.label


def test_untracked_file_counts_as_uncommitted(tmp_path):
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    write(repo, {"new.py": "y = 1\n"})
    assert gitio.resolve(repo).kind == "uncommitted"


def test_branch_is_compared_with_where_it_split_from_main(tmp_path):
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    split = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "checkout", "-q", "-b", "feature")
    write(repo, {"a.py": "x = 2\n"})
    head = commit(repo)
    git(repo, "checkout", "-q", "main")
    write(repo, {"b.py": "z = 1\n"})
    commit(repo)
    git(repo, "checkout", "-q", "feature")
    cmp = gitio.resolve(repo)
    assert (cmp.kind, cmp.base, cmp.head) == ("branch", split, head)
    assert "feature" in cmp.label


def test_clean_main_compares_last_commit_with_parent(tmp_path):
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    parent = git(repo, "rev-parse", "HEAD").strip()
    write(repo, {"a.py": "x = 2\n"})
    head = commit(repo)
    cmp = gitio.resolve(repo)
    assert (cmp.kind, cmp.base, cmp.head) == ("commit", parent, head)


def test_root_commit_compares_with_empty_tree(tmp_path):
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    cmp = gitio.resolve(repo, commit="HEAD")
    assert cmp.base == EMPTY_TREE


def test_range_and_since(tmp_path):
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    first = git(repo, "rev-parse", "HEAD").strip()
    write(repo, {"a.py": "x = 2\n"})
    second = commit(repo)
    cmp = gitio.resolve(repo, spec=f"{first}..{second}")
    assert (cmp.kind, cmp.base, cmp.head) == ("range", first, second)
    cmp = gitio.resolve(repo, spec=first)
    assert (cmp.kind, cmp.base, cmp.head) == ("since", first, None)


def test_unknown_ref_gives_clear_error(tmp_path):
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    with pytest.raises(GitError, match="can't find 'nope'"):
        gitio.resolve(repo, spec="nope")


def test_not_a_repository(tmp_path):
    with pytest.raises(GitError, match="not inside a git repository"):
        gitio.repo_root(tmp_path)


def test_no_commits_yet(tmp_path):
    (tmp_path / "r").mkdir()
    git(tmp_path / "r", "init", "-q")
    with pytest.raises(GitError, match="no commits yet"):
        gitio.resolve(tmp_path / "r")


def test_dubious_ownership_message_explains_fix():
    msg = gitio.explain_git_error(
        "fatal: detected dubious ownership in repository at 'D:/x'\n"
        "To add an exception for this directory, call:\n\n"
        "\tgit config --global --add safe.directory D:/x\n",
        ("status",),
    )
    assert "git config --global --add safe.directory D:/x" in msg
    assert "does not change git settings" in msg


def test_changed_files_reports_each_kind(tmp_path):
    body = "".join(f"line {i}\n" for i in range(30))
    repo = make_repo(tmp_path / "r", {
        "mod.py": "a = 1\nb = 2\n", "gone.py": "old\n", "old name.py": body,
    })
    write(repo, {
        "mod.py": "a = 1\nb = 3\n", "gone.py": None, "old name.py": None,
        "new name é.py": body.replace("line 5", "line five"), "fresh.py": "f = 1\n",
    })
    git(repo, "add", "-A")
    write(repo, {"untracked.py": "u = 1\n"})
    cmp = gitio.resolve(repo)
    files = {f.path: f for f in gitio.changed_files(repo, cmp)}
    assert files["mod.py"].status == "M"
    assert files["mod.py"].before == b"a = 1\nb = 2\n"
    assert files["mod.py"].after == b"a = 1\nb = 3\n"
    assert [(h.b0, h.b1, h.a0, h.a1) for h in files["mod.py"].hunks] == [(1, 2, 1, 2)]
    assert files["gone.py"].status == "D" and files["gone.py"].after is None
    assert files["new name é.py"].status == "R"
    assert files["new name é.py"].old_path == "old name.py"
    assert files["fresh.py"].status == "A" and files["fresh.py"].before is None
    assert files["untracked.py"].status == "A"
    assert [(h.b0, h.b1, h.a0, h.a1) for h in files["untracked.py"].hunks] == [(0, 0, 0, 1)]


def test_changed_files_between_commits(tmp_path):
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    write(repo, {"a.py": "x = 2\n"})
    commit(repo)
    write(repo, {"a.py": "x = 3\n"})  # uncommitted, must be ignored for --commit
    cmp = gitio.resolve(repo, commit="HEAD")
    [f] = gitio.changed_files(repo, cmp)
    assert (f.before, f.after) == (b"x = 1\n", b"x = 2\n")


def test_binary_file_is_skipped(tmp_path):
    repo = make_repo(tmp_path / "r", {"img.bin": b"\x00\x01\x02"})
    write(repo, {"img.bin": b"\x00\x01\x03"})
    [f] = gitio.changed_files(repo, gitio.resolve(repo))
    assert f.skip == "binary file"


def test_reading_changes_never_rewrites_the_index(tmp_path):
    """Review finding 2: git diff must not refresh .git/index."""
    import os, time
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n", "b.py": "y = 1\n"})
    write(repo, {"a.py": "x = 2\n"})
    future = time.time() + 100
    os.utime(repo / "b.py", (future, future))  # stat-dirty but same content
    index = (repo / ".git" / "index").read_bytes()
    gitio.changed_files(repo, gitio.resolve(repo))
    assert (repo / ".git" / "index").read_bytes() == index


def test_submodule_pointer_change_is_skipped_not_fatal(tmp_path):
    """Review finding 3."""
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},sub")
    git(repo, "commit", "-q", "-m", "add sub")
    git(repo, "update-index", "--cacheinfo", f"160000,{'2' * 40},sub")
    git(repo, "commit", "-q", "-m", "bump sub")
    [f] = gitio.changed_files(repo, gitio.resolve(repo, commit="HEAD"))
    assert f.skip == "submodule"


def test_untracked_nested_repo_and_symlink_are_ignored(tmp_path):
    """Review findings 5 and 12."""
    import os
    repo = make_repo(tmp_path / "r", {"a.py": "x = 1\n"})
    inner = repo / "inner"
    inner.mkdir()
    git(inner, "init", "-q")
    write(repo, {"inner/f.py": "z = 1\n", "new.py": "n = 1\n"})
    try:
        os.symlink(repo / "a.py", repo / "link.py")
    except OSError:
        pass  # no symlink rights on this Windows account; the nested repo still counts
    paths = {f.path for f in gitio.changed_files(repo, gitio.resolve(repo))}
    assert paths == {"new.py"}
