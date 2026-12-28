@echo off
rem Put base\bin on PATH so `a2a ...` works in cmd / PowerShell (and Cursor can allowlist Shell(a2a)).
rem Runs a2a.py with the first usable Python (3.9+ with PyYAML): A2A_PYTHON, then python / python3 / py in PATH.
setlocal DisableDelayedExpansion
rem No percent signs in the probe: `call` expands them a second time. `call` is needed when python is a .cmd shim.
set "_probe=import sys; sys.version_info[:2] in [(3, n) for n in range(9)] and sys.exit('Python 3.' + str(sys.version_info[1]) + ' is too old'); sys.version_info[0] == 3 or sys.exit('not Python 3'); import yaml"
set "_py="
if not defined A2A_PYTHON goto path
call :usable "%A2A_PYTHON%"
if defined _py goto run
echo a2a warning: A2A_PYTHON cannot be used, trying PATH: "%A2A_PYTHON%" 1>&2
:path
for %%N in (python python3 py) do for /f "delims=" %%P in ('where %%N 2^>nul') do if not defined _py call :usable "%%P"
if defined _py goto run
echo a2a: needs Python 3.9 or newer with PyYAML; none found. Set A2A_PYTHON to one, or install PyYAML: python -m pip install pyyaml 1>&2
for %%N in (python python3 py) do for /f "delims=" %%P in ('where %%N 2^>nul') do call :why "%%P"
exit /b 2

:run
set "_probe="
"%_py%" "%~dp0a2a.py" %*
exit /b %errorlevel%

:usable
call "%~1" -c "%_probe%" <nul >nul 2>&1 && set "_py=%~1"
exit /b 0

:why
echo   "%~1" 1>&2
call "%~1" -c "%_probe%" <nul 1>&2
exit /b 0
