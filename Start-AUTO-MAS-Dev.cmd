@echo off
setlocal
set "BACKEND=%LOCALAPPDATA%\AUTO-MAS-Dev\repo\scripts\launch-developer-backend.ps1"
set "HOST=%ProgramFiles%\AUTO-MAS\AUTO-MAS.exe"
if not exist "%BACKEND%" goto missing
if not exist "%HOST%" goto missing
powershell -NoProfile -ExecutionPolicy Bypass -File "%BACKEND%" -Executable "%HOST%"
exit /b %errorlevel%
:missing
echo AUTO-MAS and its developer backend are required. To start MSA, use Start-Fast.cmd.
pause
exit /b 1
