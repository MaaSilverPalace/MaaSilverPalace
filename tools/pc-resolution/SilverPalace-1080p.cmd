@echo off
setlocal
set "PYTHON_EXE=%~dp0..\..\.venv\Scripts\python.exe"
if exist "%PYTHON_EXE%" goto run
rem A linked worktree can share the primary checkout's virtual environment.
for /f "delims=" %%G in ('git -C "%~dp0..\.." rev-parse --path-format^=absolute --git-common-dir 2^>nul') do set "PYTHON_EXE=%%~dpG.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"
:run
set "MODE="
if /i "%~1"=="--watch" set "MODE=--watch"
"%PYTHON_EXE%" -X utf8 "%~dp0window_mode.py" %MODE%
set "RESULT=%errorlevel%"
if not defined MODE (pause) else if not "%RESULT%"=="0" pause
exit /b %RESULT%
