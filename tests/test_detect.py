import os

from undiff.detect import detect_test_command, find_python


def touch(root, name, text=""):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_project_venv_is_preferred_by_full_path(tmp_path):
    exe = touch(tmp_path, ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    assert find_python(tmp_path, env={"VIRTUAL_ENV": "/elsewhere"}) == str(exe)


def test_active_virtualenv_then_path(tmp_path):
    venv = tmp_path / "active"
    exe = touch(venv, "Scripts/python.exe" if os.name == "nt" else "bin/python")
    project = tmp_path / "p"
    project.mkdir()
    assert find_python(project, env={"VIRTUAL_ENV": str(venv)}) == str(exe)
    assert find_python(project, env={"PATH": ""}) in ("python", "python3")


def test_pytest_detection(tmp_path):
    touch(tmp_path, "tests/test_x.py")
    command = detect_test_command(tmp_path, env={"PATH": ""})
    assert command.endswith("-m pytest -q -x")


def test_pytest_via_pyproject_and_quoting(tmp_path):
    project = tmp_path / "my project"
    touch(project, "pyproject.toml", "[tool.pytest.ini_options]\n")
    touch(project, ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    command = detect_test_command(project)
    assert command.startswith('"' if os.name == "nt" else "'") and "my project" in command


def test_node_runners(tmp_path):
    touch(tmp_path, "package.json", '{"scripts": {"test": "vitest run"}}')
    assert detect_test_command(tmp_path) == "npm test"
    touch(tmp_path, "pnpm-lock.yaml")
    assert detect_test_command(tmp_path) == "pnpm test"


def test_npm_placeholder_script_is_ignored(tmp_path):
    touch(tmp_path, "package.json",
          '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}')
    assert detect_test_command(tmp_path) is None


def test_cargo_and_go(tmp_path):
    touch(tmp_path / "rs", "Cargo.toml")
    assert detect_test_command(tmp_path / "rs") == "cargo test"
    touch(tmp_path / "go", "go.mod")
    assert detect_test_command(tmp_path / "go") == "go test ./..."


def test_nothing_found(tmp_path):
    assert detect_test_command(tmp_path) is None
