#!/usr/bin/env python3
"""Acceptance check for a reporter run: every finished .html and .pptx under work/out/ must pass.

    python verify_outputs.py <work dir>      exit 0 = ok, 1 = problems (printed)

html: check_html (self-contained; sibling .html links allowed). *.src.html is a source file, not a deliverable.
pptx: python-pptx can open it and it has slides; the OOXML validator of the reporter-pptx skill passes.
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VALIDATE = HERE.parent / "skills" / "reporter-pptx" / "scripts" / "office" / "validate.py"
sys.dont_write_bytecode = True          # verify runs from the role package: leave nothing behind
sys.path.insert(0, str(HERE))
from check_html import check  # noqa: E402


def check_pptx(path):
    try:
        from pptx import Presentation
    except ImportError:
        return ["python-pptx is not installed"]
    try:
        if not len(Presentation(str(path)).slides):
            return ["no slides"]
    except Exception as e:  # any failure to open means the deliverable is broken
        return [f"cannot open: {type(e).__name__}: {e}"]
    p = subprocess.run([sys.executable, "-B", str(VALIDATE), str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return [] if p.returncode == 0 else [f"validate.py: {(p.stdout + p.stderr).strip()[-600:]}"]


def main(argv):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    if len(argv) != 1:
        print(__doc__)
        return 2
    out = Path(argv[0]) / "out"
    pages = [f for f in sorted(out.glob("*.html")) if not f.name.endswith(".src.html")]
    decks = sorted(out.glob("*.pptx"))
    if not pages and not decks:
        print(f"no .html or .pptx deliverable in {out.as_posix()}")
        return 1
    problems = [f"{f.name}: {e}" for f in pages for e in check(f, allow_sibling=True)["errors"]]
    problems += [f"{f.name}: {e}" for f in decks for e in check_pptx(f)]
    for p in problems:
        print(p)
    print(f"{len(pages)} html, {len(decks)} pptx: " + ("ok" if not problems else f"{len(problems)} problem(s)"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
