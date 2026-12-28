"""Runs one `hermes` command from a pane of its own (see adapters/hermes.py). Standard library only.

The gateway keeps the environment it was started with, so nothing of a run or of this pane may be in it.
Usage: hermes_gateway.py <request.json>, with argv, home (the data folder) and out (file for the answer)
"""
import json
import os
import subprocess
import sys
from pathlib import Path


def main():
    ask = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("A2A_", "HERDR_", "HERMES_"))}
    env.update({"HERMES_HOME": ask["home"], "HERMES_NONINTERACTIVE": "1"})
    try:
        p = subprocess.run(ask["argv"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                           stdin=subprocess.DEVNULL)
        said = (p.stdout + p.stderr).strip()
    except OSError as e:
        said = str(e)
    tmp = Path(ask["out"] + ".tmp")
    tmp.write_text(said or "(no output)", encoding="utf-8")
    os.replace(tmp, ask["out"])


if __name__ == "__main__":
    main()
