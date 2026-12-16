"""Find the project's Python and the command that runs its tests."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Mapping

NPM_PLACEHOLDER = "no test specified"


def _venv_python(venv: Path) -> Path | None:
    for candidate in (venv / "Scripts" / "python.exe", venv / "bin" / "python"):
        if candidate.is_file():
            return candidate
    return None


def find_python(root: Path, env: Mapping[str, str] | None = None) -> str:
    """The project's own interpreter, never the one running Undiff (a pipx install is isolated)."""
    env = os.environ if env is None else env
    for name in (".venv", "venv"):
        exe = _venv_python(root / name)
        if exe:
            return str(exe)
    if env.get("VIRTUAL_ENV"):
        exe = _venv_python(Path(env["VIRTUAL_ENV"]))
        if exe:
            return str(exe)
    path = env.get("PATH", "")
    for name in ("python", "python3"):
        if shutil.which(name, path=path):
            return name
    return "python"


def quote(arg: str) -> str:
    if os.name != "nt":
        import shlex
        return shlex.quote(arg)
    return f'"{arg}"' if any(c in arg for c in ' &()^%!') else arg


def _uses_pytest(root: Path) -> bool:
    if (root / "pytest.ini").is_file() or (root / "conftest.py").is_file():
        return True
    for name, marker in (("pyproject.toml", "[tool.pytest"), ("setup.cfg", "[tool:pytest]"),
                         ("tox.ini", "[pytest]")):
        path = root / name
        if path.is_file() and marker in path.read_text(encoding="utf-8", errors="replace"):
            return True
    for folder in ("tests", "test"):
        d = root / folder
        if d.is_dir() and (any(d.rglob("test_*.py")) or any(d.rglob("*_test.py"))):
            return True
    return False


def _node_command(root: Path) -> str | None:
    pkg = root / "package.json"
    if not pkg.is_file():
        return None
    try:
        script = (json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {}).get("test")
    except (ValueError, AttributeError):
        return None
    if not script or NPM_PLACEHOLDER in script:
        return None
    if (root / "pnpm-lock.yaml").is_file():
        return "pnpm test"
    if (root / "yarn.lock").is_file():
        return "yarn test"
    return "npm test"


def detect_test_command(root: Path, env: Mapping[str, str] | None = None) -> str | None:
    if _uses_pytest(root):
        return f"{quote(find_python(root, env))} -m pytest -q -x"
    node = _node_command(root)
    if node:
        return node
    if (root / "Cargo.toml").is_file():
        return "cargo test"
    if (root / "go.mod").is_file():
        return "go test ./..."
    return None
