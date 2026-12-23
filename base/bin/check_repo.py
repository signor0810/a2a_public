#!/usr/bin/env python3
"""Pre-commit checks for this repo: layout, links and commands in live docs, data that must not be public.

    python base/bin/check_repo.py [--root DIR]      exit 0 = clean, 1 = problems
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

LAYERS = (".", "base", "roles")
ROLE_TOP = {"CHANGELOG.md", "DEV.md", "DEV_PENDING.md", "LESSONS.md", "ROLE.md", "role.yaml", "mcp.json",
            "evals", "memory", "skills", "tools", ".gitignore", ".gitattributes",
            "_improve", "assets", ".claude", ".agents"}          # the last four are never committed
HISTORY = ("CHANGELOG.md",)          # records of the past: old links and removed commands are fine there
ARCHIVE = "role_draft/"              # historical drafts, not maintained
LOCAL_CONFIG = ("a2a.config.local.yaml", "registry.local.yaml")   # private to this machine
SECRETS = {
    "email": r"[A-Za-z0-9._%+-]+@(?!example\.)[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.(?!md\b)[A-Za-z]{2,}",          # "x@v2.md" is a file name
    "private IP": r"\b(10\.\d{1,3}|192\.168|172\.(1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "home path": r"(?<![A-Za-z0-9_.-])/home/[A-Za-z0-9_][A-Za-z0-9_.-]*",
}


def repo_files(root):
    """Tracked files plus new ones that `git add` would take."""
    p = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "-co", "--exclude-standard"],
                       capture_output=True, check=True)
    names = p.stdout.decode("utf-8").split("\0")
    return [n for n in dict.fromkeys(names) if n and (root / n).is_file()]


def check_layout(root, files):
    out = []
    roles = root / "roles"
    pkgs = [d for d in sorted(roles.iterdir()) if d.is_dir() and not d.name.startswith(("_", "."))] if roles.is_dir() else []
    for d in [root / x for x in LAYERS] + pkgs:
        for n in ("DEV.md", "DEV_PENDING.md"):
            if not (d / n).is_file():
                out.append(f"missing {(d / n).relative_to(root).as_posix()}")
    for pkg in pkgs:
        private = (pkg / ".git").exists()     # a role kept in its own repo must be invisible to this one
        if private and subprocess.run(["git", "-C", str(root), "check-ignore", "-q", f"roles/{pkg.name}/"]).returncode:
            out.append(f"private role (own .git) is not ignored by this repo: roles/{pkg.name}")
        for c in sorted(pkg.iterdir()):
            if c.name not in ROLE_TOP and not (private and c.name == ".git"):
                out.append(f"unexpected entry in role package: roles/{pkg.name}/{c.name}")
    for f in files:
        if Path(f).name.lower().startswith("readme") and f != "README.md" and not f.startswith(ARCHIVE):
            out.append(f"README not allowed: {f}")
        if Path(f).name in LOCAL_CONFIG:          # tracked, or missing from .gitignore
            out.append(f"local config must stay out of git: {f}")
    return out


def check_docs(root, files):
    """Relative links resolve, and every `a2a <command>` in code exists."""
    cli = root / "base" / "bin" / "a2a.py"
    commands = set(re.findall(r'add_parser\("([a-z-]+)"', cli.read_text(encoding="utf-8"))) if cli.is_file() else set()
    out = []
    for f in files:
        if not f.endswith(".md") or f.startswith(ARCHIVE) or Path(f).name in HISTORY:
            continue
        text = (root / f).read_text(encoding="utf-8", errors="replace")
        fenced = False
        for n, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("```"):
                fenced = not fenced
                continue
            code = [line] if fenced else re.findall(r"`([^`]+)`", line)
            if not fenced:
                for link in re.findall(r"\]\(([^)\s]+)\)", re.sub(r"`[^`]*`", "", line)):
                    target = link.split("#")[0]
                    if target and not re.match(r"[a-z]+:", target) and not (root / f).parent.joinpath(target).exists():
                        out.append(f"{f}:{n}: broken link {link}")
            if commands and "移除" not in line:        # a line that says a command was removed may name it
                for chunk in code:
                    for cmd in re.findall(r"(?:^|[\s(!])(?:a2a|\S*a2a\.py)[ \t]+([a-z][a-z-]*)", chunk):
                        if cmd not in commands:
                            out.append(f"{f}:{n}: unknown command `a2a {cmd}`")
    return out


def check_secrets(root, files):
    deny_file = root / "_improve" / "denylist.txt"
    deny = []
    if deny_file.is_file():
        lines = deny_file.read_text(encoding="utf-8-sig").splitlines()
        deny = [x.strip().lower() for x in lines if x.strip() and not x.startswith("#")]
    else:
        print("note: no _improve/denylist.txt, extra forbidden strings not checked")
    out = []
    for f in files:
        data = (root / f).read_bytes()
        if b"\0" in data:
            continue
        for n, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
            for kind, pattern in SECRETS.items():
                if re.search(pattern, line.replace("git@", "git ")):
                    out.append(f"{f}:{n}: {kind}")
            low = line.lower()
            if any(d in low for d in deny):          # do not echo the forbidden string itself
                out.append(f"{f}:{n}: string from denylist")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    root = Path(ap.parse_args(argv).root).resolve()
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    files = repo_files(root)
    problems = check_layout(root, files) + check_docs(root, files) + check_secrets(root, files)
    for p in problems:
        print(p)
    print(f"{len(files)} files, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
