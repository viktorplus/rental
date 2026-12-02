@echo off
chcp 65001 >nul <nul
rem Stop the server (EC2 hours stop, disk stays): double-click. Logic is in scripts\stop.sh (Git Bash).
set "GITBASH=%ProgramFiles%\Git\bin\bash.exe"
if not exist "%GITBASH%" set "GITBASH=%LOCALAPPDATA%\Programs\Git\bin\bash.exe"
if not exist "%GITBASH%" (
  echo Git Bash not found: install Git for Windows
  pause
  exit /b 1
)
"%GITBASH%" "%~dp0scripts\stop.sh"
pause
