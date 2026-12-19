@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  where uv >nul 2>nul
  if errorlevel 1 (
    python -m venv .venv
    .venv\Scripts\python.exe -m pip install uv
    .venv\Scripts\uv.exe sync
  ) else (
    uv sync
  )
)
set "PACK=data\lenskart"
if /i "%~2"=="DATA" set "PACK=%~3"
if /i "%~1"=="test" "%PY%" -m pytest -q
if /i "%~1"=="close" "%PY%" -m close0 "%PACK%"
if /i "%~1"=="eval" "%PY%" -m close0.evals "%PACK%"
if /i "%~1"=="ui" "%PY%" -m close0.launch
