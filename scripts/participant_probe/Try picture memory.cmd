@echo off
setlocal
pushd "%~dp0..\.." || exit /b 1
set "PYTHONPATH=%CD%\src"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHON=.tmp\trial\engine-311\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo This source demo needs a Studio Python 3.11 environment with PsychoPy and PySide6.
    pause
    popd
    exit /b 1
)
"%PYTHON%" -u -m scripts.participant_probe.run dual --fullscreen
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" if not "%RESULT%"=="2" pause
popd
exit /b %RESULT%
