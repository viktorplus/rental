@echo off
chcp 65001 >nul <nul
rem Start the stopped server: double-click. Logic is in scripts\start.sh (Git Bash).
set "GITBASH=%ProgramFiles%\Git\bin\bash.exe"
if not exist "%GITBASH%" set "GITBASH=%LOCALAPPDATA%\Programs\Git\bin\bash.exe"
if not exist "%GITBASH%" (
  echo Git Bash not found: install Git for Windows
  pause
  exit /b 1
)
"%GITBASH%" "%~dp0scripts\start.sh"
pause
