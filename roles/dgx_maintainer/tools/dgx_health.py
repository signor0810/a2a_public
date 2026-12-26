#!/usr/bin/env python3
"""Read-only health check of a local model host (over ssh) and of the desktop, as JSON.

    python dgx_health.py --host <ssh alias> [--ssh <ssh program>] [--checks a,b] [--desktop-repo DIR] [--out file]
    python dgx_health.py --sample <file.json> [--out file]      offline: show a saved sample, marked as such
    python dgx_health.py --list                                 the fixed commands

Only the commands written below can run: there is no option to pass one. One ssh connection for all
checks, no retry. Exit 0 = collected, 1 = host unreachable, 2 = refused (unknown check, bad host).
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REMOTE = {   # name: command run on the model host. Every one only reads.
    "os": "cat /etc/os-release",
    "vendor_release": "cat /etc/dgx-release",
    "kernel": "uname -srm",
    "uptime": "uptime",
    "gpu_driver": "nvidia-smi --query-gpu=name,driver_version,memory.used,memory.total,temperature.gpu --format=csv,noheader",
    "disk": "df -h /",
    "memory": "free -h",
    "agent_app_version": "bash -lc 'hermes --version'",
    "docker_version": "docker --version",
    "containers": "docker ps --format '{{.Names}} {{.Image}} {{.Status}}'",
    "model_api": "curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/health",
}
LOCAL = {    # name: argv run on the desktop; {repo} is --desktop-repo
    "desktop_app_version": ["git", "-C", "{repo}", "describe", "--tags"],
    "desktop_node": ["node", "--version"],
}
HOST_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._@-]*")     # no leading "-": it would be an ssh option
MARK = "@@a2a-check"
SERIAL = re.compile(r"(?im)^(\s*\w*(?:SERIAL|UUID)\w*\s*[=:]).*$")   # hardware identifiers stay on the host
SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]


def remote_script(names):
    """One shell script: marker line, the command, then its exit code."""
    return "".join(f"echo '{MARK} {n}'; {REMOTE[n]} 2>&1; echo \"{MARK}-rc $?\"\n" for n in names)


def parse(output, names):
    found, name, lines = {}, None, []
    for line in output.splitlines():
        if line.startswith(MARK + "-rc ") or (MARK + "-rc ") in line:
            head, rc = line.split(MARK + "-rc ", 1)
            if head:
                lines.append(head)          # output without a final newline
            if name:
                found[name] = {"cmd": REMOTE[name], "rc": int(rc), "ok": int(rc) == 0, "output": SERIAL.sub(r"\1<redacted>", "\n".join(lines).strip())}
            name, lines = None, []
        elif line.startswith(MARK + " "):
            name, lines = line[len(MARK) + 1:].strip(), []
        else:
            lines.append(line)
    for n in names:
        found.setdefault(n, {"cmd": REMOTE[n], "rc": None, "ok": False, "output": "(no output: connection cut off)"})
    return found


def run_remote(ssh, host, names, timeout):
    # LF bytes on purpose: text mode would send CRLF from Windows and break the remote shell
    p = subprocess.run([ssh, *SSH_OPTS, host, "bash -s"], input=remote_script(names).encode("utf-8"),
                       capture_output=True, timeout=timeout)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def collect(host, ssh, names, desktop_repo, timeout=90, runner=run_remote):
    out = {"collected_at": datetime.now().astimezone().isoformat(timespec="seconds"), "source": "live",
           "reachable": True, "checks": {}}
    remote = [n for n in names if n in REMOTE]
    if remote:
        try:
            rc, stdout, stderr = runner(ssh, host, remote, timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            rc, stdout, stderr = 255, "", f"{type(e).__name__}: {e}"
        if rc == 255 or MARK not in stdout:          # ssh's own failure: report it, do not retry
            out["reachable"] = False
            out["error"] = (stderr.strip() or f"ssh exit {rc}")[-400:].replace(host, "<host>")
        else:
            out["checks"] = parse(stdout, remote)
    for n in [n for n in names if n in LOCAL]:
        argv = [a.replace("{repo}", desktop_repo or "") for a in LOCAL[n]]
        shown = " ".join(LOCAL[n]).replace("{repo}", "<desktop_repo>")
        if "{repo}" in LOCAL[n] and not desktop_repo:
            out["checks"][n] = {"cmd": shown, "rc": None, "ok": False, "output": "(--desktop-repo not set)"}
            continue
        try:
            p = subprocess.run([shutil.which(argv[0]) or argv[0], *argv[1:]], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=30)
            out["checks"][n] = {"cmd": shown, "rc": p.returncode, "ok": p.returncode == 0,
                                "output": (p.stdout or p.stderr).strip()[-400:]}
        except (OSError, subprocess.TimeoutExpired) as e:
            out["checks"][n] = {"cmd": shown, "rc": None, "ok": False, "output": type(e).__name__}
    return out


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 allow_abbrev=False)
    ap.add_argument("--host")
    ap.add_argument("--ssh", default="ssh")
    ap.add_argument("--checks", help="comma separated names (default: all)")
    ap.add_argument("--desktop-repo")
    ap.add_argument("--sample")
    ap.add_argument("--out")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    known = [*REMOTE, *LOCAL]
    if a.list:
        print(json.dumps({"remote": REMOTE, "desktop": LOCAL}, indent=2))
        return 0
    names = [x.strip() for x in a.checks.split(",") if x.strip()] if a.checks else known
    unknown = [n for n in names if n not in known]
    if unknown:
        print(f"refused: not in the fixed list: {', '.join(unknown)}", file=sys.stderr)
        return 2
    if a.sample:
        data = json.loads(Path(a.sample).read_text(encoding="utf-8"))
        data["source"] = "offline sample (not from the host)"
    else:
        if not a.host or not HOST_RE.fullmatch(a.host):
            print("refused: --host must be a plain ssh alias or user@name", file=sys.stderr)
            return 2
        data = collect(a.host, a.ssh, names, a.desktop_repo)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if data.get("reachable", True) else 1


if __name__ == "__main__":
    sys.exit(main())
