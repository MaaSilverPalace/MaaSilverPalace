@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0out\MaaSilverPalace\MaaSilverPalace.exe" if exist "%~dp0out\MaaSilverPalace\engine\MaaSilverPalace.Engine.exe" (
    call "%~dp0Start-Fast.cmd"
    exit /b
)
if exist "%~dp0.local\dotnet\dotnet.exe" set "DOTNET_ROOT=%~dp0.local\dotnet"
set "APP=%~dp0desktop\bin\Release\net10.0-windows"
if not exist "%~dp0.venv\Scripts\python.exe" goto missing
if not exist "%APP%\MaaSilverPalace.exe" goto missing
start "" /D "%~dp0" "%APP%\MaaSilverPalace.exe"
exit /b %errorlevel%
:missing
echo Build MaaSilverPalace with .\build.ps1 in PowerShell first.
pause
exit /b 1
