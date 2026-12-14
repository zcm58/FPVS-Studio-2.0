@echo off
setlocal
pushd "%~dp0..\.." || exit /b 1
set "PYTHONPATH=%CD%\src"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHON=.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=.tmp\trial\engine-311\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo This source demo needs a Studio Python 3.11 environment with PySide6.
    pause
    popd
    exit /b 1
)
"%PYTHON%" -B -m scripts.participant_probe.designer %*
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
popd
exit /b %RESULT%
