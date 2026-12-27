@echo off
setlocal
cd /d "%~dp0"
where node.exe >nul 2>nul || (
  echo Please install Node.js 22 or later from https://nodejs.org/ and open this file again.
  pause
  exit /b 1
)
node.exe deploy.mjs
pause
