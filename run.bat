@echo off
REM AgentROI launcher for Windows.
REM   run.bat          start the workbench
REM   run.bat cli ...  run the command line only, for example: run.bat cli demo
setlocal enabledelayedexpansion
cd /d "%~dp0"
if exist .env for /f "usebackq eol=# tokens=1,* delims==" %%a in (".env") do if not "%%b"=="" set "%%a=%%b"
if "%BACKEND_PORT%"=="" set BACKEND_PORT=8000
if "%FRONTEND_PORT%"=="" set FRONTEND_PORT=3000
if "%AGENTROI_SMALL_MODEL%"=="" set AGENTROI_SMALL_MODEL=qwen3:4b-instruct
if "%AGENTROI_STRONG_MODEL%"=="" set AGENTROI_STRONG_MODEL=qwen3:8b
if "%OLLAMA_BASE_URL%"=="" set OLLAMA_BASE_URL=http://127.0.0.1:11434
set NEXT_PUBLIC_API_URL=http://127.0.0.1:%BACKEND_PORT%
set NEXT_TELEMETRY_DISABLED=1

if not exist backend\.venv\Scripts\agentroi.exe (
  where py >nul 2>&1 || (echo [X] Python 3.11 or newer is required: https://www.python.org/downloads/ & exit /b 1)
  py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" || (echo [X] Python 3.11 or newer is required. & exit /b 1)
  echo [^>] Installing backend dependencies
  py -3 -m venv backend\.venv || exit /b 1
  backend\.venv\Scripts\python -m pip install --quiet -e backend || exit /b 1
)

curl -fsS -m 3 %OLLAMA_BASE_URL%/api/version >nul 2>&1
if errorlevel 1 (
  where ollama >nul 2>&1 || (echo [X] Ollama is not installed: https://ollama.com/download & exit /b 1)
  echo [^>] Starting Ollama
  start "ollama" /min ollama serve
  timeout /t 6 /nobreak >nul
)
for %%m in (%AGENTROI_SMALL_MODEL% %AGENTROI_STRONG_MODEL%) do (
  curl -fsS %OLLAMA_BASE_URL%/api/tags | findstr /l /c:"%%m" >nul || (
    set /p answer="Model %%m is not installed. Download it now? This can be several GB. [y/N] "
    if /i "!answer!"=="y" ollama pull %%m
  )
)

if /i "%~1"=="cli" (
  for /f "tokens=1,* delims= " %%a in ("%*") do backend\.venv\Scripts\agentroi %%b
  exit /b
)

where npm >nul 2>&1 || (echo [X] Node.js 20 or newer is required: https://nodejs.org & exit /b 1)
for %%p in (%BACKEND_PORT% %FRONTEND_PORT%) do (
  netstat -ano | findstr /r /c:":%%p .*LISTENING" >nul && (echo [X] Port %%p is in use. Set BACKEND_PORT or FRONTEND_PORT and try again. & exit /b 1)
)
if not exist frontend\node_modules (pushd frontend & call npm ci --no-audit --no-fund & popd)
echo [^>] Building the workbench
pushd frontend & call npm run build >nul & popd
if errorlevel 1 (echo [X] The build failed. Run "npm run build" in frontend to see why. & exit /b 1)

start "AgentROI backend" /min backend\.venv\Scripts\agentroi serve --port %BACKEND_PORT%
echo [ok] AgentROI: http://localhost:%FRONTEND_PORT%   Press Ctrl+C to stop, then close the "AgentROI backend" window.
cd frontend
node_modules\.bin\next start -H 127.0.0.1 -p %FRONTEND_PORT%
