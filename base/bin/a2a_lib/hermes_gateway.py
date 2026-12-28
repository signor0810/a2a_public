"""Runs one `hermes` command from a pane of its own (see adapters/hermes.py). Standard library only.

The gateway keeps the environment it was started with, so nothing of a run or of this pane may be in it.
Usage: hermes_gateway.py <request.json>, with argv, home (the data folder) and out (file for the answer)
"""
import json
import os
import subprocess
import sys
from pathlib import Path


def allow_background():
    """Windows: Hermes starts its gateway outside the job object of the calling process, and refuses when that job
    does not allow it. A job of our own that does allow it, inside the pane's, is enough. Returns the problem or None."""
    import ctypes
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", w.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = w.HANDLE, [w.LPVOID, w.LPCWSTR]
    k.SetInformationJobObject.restype = k.AssignProcessToJobObject.restype = w.BOOL
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    k.GetCurrentProcess.restype, k.GetCurrentProcess.argtypes = w.HANDLE, []
    info = Extended()
    info.Basic.LimitFlags = 0x800       # JOB_OBJECT_LIMIT_BREAKAWAY_OK
    job = k.CreateJobObjectW(None, None)
    if (job and k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))     # 9: extended limits
            and k.AssignProcessToJobObject(job, k.GetCurrentProcess())):
        return None     # the handle stays open until this process ends
    return f"job object: {ctypes.WinError(ctypes.get_last_error())}"


def main():
    ask = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("A2A_", "HERDR_", "HERMES_"))}
    env.update({"HERMES_HOME": ask["home"], "HERMES_NONINTERACTIVE": "1"})
    problem = allow_background() if os.name == "nt" else None
    try:
        p = subprocess.run(ask["argv"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                           stdin=subprocess.DEVNULL)
        said = (p.stdout + p.stderr).strip()
    except OSError as e:
        said = str(e)
    said = f"{problem}; {said}" if problem else said
    tmp = Path(ask["out"] + ".tmp")
    tmp.write_text(said or "(no output)", encoding="utf-8")
    os.replace(tmp, ask["out"])


if __name__ == "__main__":
    main()
