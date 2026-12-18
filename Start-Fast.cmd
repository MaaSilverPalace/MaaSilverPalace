@echo off
setlocal
set "APP=%~dp0out\MaaSilverPalace"
if not exist "%APP%\MaaSilverPalace.exe" goto missing
if not exist "%APP%\engine\MaaSilverPalace.Engine.exe" goto missing
start "" /D "%APP%" "%APP%\MaaSilverPalace.exe"
exit /b %errorlevel%
:missing
echo Build MaaSilverPalace with .\build.ps1 in PowerShell first.
pause
exit /b 1
