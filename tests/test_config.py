import pytest

from undiff.config import ConfigError, load


def test_defaults(tmp_path):
    s = load(tmp_path, {})
    assert (s.test, s.jobs, s.max_runs, s.timeout, s.strict) == (None, 1, 100, None, False)


def test_undiff_toml_beats_pyproject_and_flags_beat_both(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[tool.undiff]\ntest = "from-pyproject"\njobs = 3\n')
    assert load(tmp_path, {}).test == "from-pyproject"
    (tmp_path / ".undiff.toml").write_text('test = "from-file"\njobs = 2\nexclude = ["a/**"]\n')
    s = load(tmp_path, {})
    assert (s.test, s.jobs, s.exclude) == ("from-file", 2, ["a/**"])
    s = load(tmp_path, {"test": "from-flag", "exclude": ["b/**"]})
    assert s.test == "from-flag"
    assert s.exclude == ["a/**", "b/**"]


def test_timeout_values(tmp_path):
    (tmp_path / ".undiff.toml").write_text('timeout = "auto"\n')
    assert load(tmp_path, {}).timeout is None
    (tmp_path / ".undiff.toml").write_text("timeout = 30\n")
    assert load(tmp_path, {}).timeout == 30


@pytest.mark.parametrize("text, message", [
    ('tset = "x"\n', "Unknown setting 'tset'"),
    ('jobs = "two"\n', "'jobs'"),
    ("jobs = 0\n", "'jobs'"),
    ('timeout = "soon"\n', "'timeout'"),
    ("exclude = 3\n", "'exclude'"),
    ("test = [\n", "could not be read"),
])
def test_bad_settings_name_the_problem(tmp_path, text, message):
    (tmp_path / ".undiff.toml").write_text(text)
    with pytest.raises(ConfigError, match=message):
        load(tmp_path, {})
