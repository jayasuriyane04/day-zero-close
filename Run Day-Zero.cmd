@echo off
cd /d "%~dp0"
set "CLOSE_HEADLESS=false"
call make.cmd ui
if errorlevel 1 pause
