@echo off
setlocal
where py >nul 2>&1
if not errorlevel 1 (
    rem Use a supported 64-bit runtime, preferring the documented Python 3.12.
    rem py -3 can select Python 3.15, which the locked Qt wheels do not support.
    for %%V in (3.12 3.14 3.13 3.11 3.10) do (
        py -%%V -c "import sys; sys.exit(sys.maxsize <= 2**32)" >nul 2>&1
        if not errorlevel 1 (
            py -%%V "%~dp0scripts\bootstrap.py" %*
            goto :finished
        )
    )
)
python "%~dp0scripts\bootstrap.py" %*
:finished
set "TASK_START_EXIT=%errorlevel%"
rem The batch test evaluates errors itself and must not wait for a key.
rem The second name is set by a batch test started before the update from 0.47.0.
if not "%TASK_START_EXIT%"=="0" if not "%SDS_NO_PAUSE%"=="1" if not "%SDS_TESTLAUF_OHNE_PAUSE%"=="1" pause
exit /b %TASK_START_EXIT%
