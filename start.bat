@echo off
echo ========================================
echo  WarmRelay - Starting Local Server
echo ========================================
echo.

cd /d "%~dp0\backend"

echo Freeing port 5000 (stopping any previous WarmRelay server)...
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }"

echo Setting environment variables...
set PYTHONPATH=.
set USE_LOCAL_STORAGE=true
set USE_COGNITO=false
set USE_S3=false
set USE_SNS=false
set FLASK_DEBUG=1

echo.
echo Starting WarmRelay server at http://localhost:5000
echo.
echo IMPORTANT: Open this in your browser:
echo   http://localhost:5000
echo.
echo (Do NOT open frontend/index.html directly - use the localhost URL)
echo.
echo Press Ctrl+C to stop the server.
echo ========================================
echo.

python run.py