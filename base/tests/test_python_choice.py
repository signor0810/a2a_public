"""The wrappers pick a usable Python, and an unusable one is told apart from a broken engine."""
import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[1] / "bin"
WIN = os.name == "nt"
WRAPPER = BIN / ("a2a.cmd" if WIN else "a2a")


def fake_python(folder, kind, names=("python3", "python")):
    """A stand-in: `good` runs the real Python and leaves a mark; the others fail as such a Python would."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        f = folder / (name + (".cmd" if WIN else ""))
        msg = {"old": "Python 3.6 is too old", "noyaml": "no PyYAML", "silent": ""}.get(kind)
        if WIN:
            body = "@echo off\r\n" + (f"echo {msg} 1>&2\r\nexit /b 1\r\n" if kind != "good" else
                                      f'set "PICKED={folder.name}"\r\n"{sys.executable}" %*\r\n')
        else:
            body = "#!/bin/sh\n" + (f"echo '{msg}' >&2\nexit 1\n" if kind != "good" else
                                    f'PICKED="{folder.name}" exec "{sys.executable}" "$@"\n')
        f.write_bytes(body.encode("utf-8"))
        f.chmod(0o755)
    return folder / (names[0] + (".cmd" if WIN else ""))


@pytest.fixture
def run(tmp_path):
    """Run the wrapper next to a stand-in a2a.py that prints which Python runs it, its arguments and its input."""
    d = tmp_path / "bin dir"
    d.mkdir()
    shutil.copy2(WRAPPER, d)
    (d / "a2a.py").write_text("import os, sys\nprint(os.environ.get('PICKED'), sys.argv[1:], sys.stdin.read())\nsys.exit(7)\n",
                              encoding="utf-8")
    keep = [str(Path(shutil.which(x)).parent) for x in (("cmd", "where") if WIN else ("bash", "dirname", "tail"))]

    def go(*path, chosen=None):
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("A2A_PYTHON", "PATH")}
        if not WIN:         # the tools the wrapper needs, without the real python3 beside them
            tools = tmp_path / "tools"
            tools.mkdir(exist_ok=True)
            for x in ("bash", "dirname", "tail", "env"):
                if not (tools / x).exists():
                    (tools / x).symlink_to(shutil.which(x))
            keep[:] = [str(tools)]
        env["PATH"] = os.pathsep.join([*map(str, path), *keep])
        if chosen:
            env["A2A_PYTHON"] = str(chosen)
        return subprocess.run([str(d / WRAPPER.name), "two words", "b"], env=env, input="from stdin",
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    return go


OK = "['two words', 'b'] from stdin"


def test_first_python_too_old_is_skipped(run, tmp_path):
    fake_python(tmp_path / "old", "old"), fake_python(tmp_path / "noyaml", "noyaml"), fake_python(tmp_path / "good one", "good")
    p = run(tmp_path / "old", tmp_path / "noyaml", tmp_path / "good one")
    assert (p.stdout.strip(), p.returncode, p.stderr) == (f"good one {OK}", 7, "")


def test_a2a_python_comes_first(run, tmp_path):
    fake_python(tmp_path / "onpath", "good")
    chosen = fake_python(tmp_path / "my choice", "good", names=("special",))
    assert run(tmp_path / "onpath", chosen=chosen).stdout.strip() == f"my choice {OK}"


@pytest.mark.parametrize("kind", ["old", "missing"])
def test_unusable_a2a_python_warns_and_path_is_tried(run, tmp_path, kind):
    fake_python(tmp_path / "onpath", "good")
    chosen = fake_python(tmp_path / "bad", "old") if kind == "old" else tmp_path / "nowhere" / "python"
    p = run(tmp_path / "onpath", chosen=chosen)
    assert p.stdout.strip() == f"onpath {OK}" and "A2A_PYTHON cannot be used" in p.stderr


def test_no_usable_python_says_what_is_missing(run, tmp_path):
    fake_python(tmp_path / "old", "old"), fake_python(tmp_path / "noyaml", "noyaml")
    p = run(tmp_path / "old", tmp_path / "noyaml")
    assert p.returncode == 2 and p.stdout == ""
    for text in ("needs Python 3.9", "too old", "no PyYAML", "A2A_PYTHON"):
        assert text in p.stderr
    p = run()
    assert p.returncode == 2 and "none found" in p.stderr


def test_entry_point_parses_in_old_pythons():
    """a2a.py must reach its own version check: no syntax newer than Python 3.0 (f-strings, walrus, annotations...)."""
    tree = ast.parse((BIN / "a2a.py").read_text(encoding="utf-8"))
    new = (ast.JoinedStr, ast.NamedExpr, ast.AnnAssign, ast.AsyncFunctionDef, ast.Await)
    assert not [n.lineno for n in ast.walk(tree) if isinstance(n, new)]
    first = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom, ast.If))][:2]
    assert first[0].names[0].name == "sys" and isinstance(first[1], ast.If)
