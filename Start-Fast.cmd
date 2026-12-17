@echo off
setlocal
set "APP=%~dp0out\MSA"
if not exist "%APP%\MSA.exe" goto missing
if not exist "%APP%\engine\MSA.Engine.exe" goto missing
start "" /D "%APP%" "%APP%\MSA.exe"
exit /b %errorlevel%
:missing
echo Build MSA with .\build.ps1 in PowerShell first.
pause
exit /b 1
