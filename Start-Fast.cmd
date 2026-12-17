@echo off
setlocal
set "APP=%~dp0out\MSA-Fast"
if not exist "%APP%\MSA.exe" goto missing
if not exist "%APP%\engine\MSA.Engine.exe" goto missing
if not defined MSA_DATA if exist "%~dp0out\MSA\user\" set "MSA_DATA=%~dp0out\MSA\user"
start "" /D "%APP%" "%APP%\MSA.exe"
exit /b %errorlevel%
:missing
echo Build the fast edition with .\build.ps1 -Fast in PowerShell first.
pause
exit /b 1
