@echo off
setlocal
REM Personal Media Manager - Launcher Windows sicuro (127.0.0.1, frontend dist)

set "PROJECT_DIR=%~dp0"
if not defined PMM_HOST set "PMM_HOST=127.0.0.1"
if not defined PMM_PORT set "PMM_PORT=8000"

if not exist "%PROJECT_DIR%backend\venv\Scripts\python.exe" (
    echo Creazione ambiente virtuale Python...
    python -m venv "%PROJECT_DIR%backend\venv"
    "%PROJECT_DIR%backend\venv\Scripts\pip.exe" install -q -r "%PROJECT_DIR%backend\requirements.txt"
)

if not exist "%PROJECT_DIR%frontend\dist\index.html" (
    echo Compilazione frontend in corso...
    npm --prefix "%PROJECT_DIR%frontend" run build
)

echo Avvio Personal Media Manager su http://%PMM_HOST%:%PMM_PORT% ...
start "" "http://127.0.0.1:%PMM_PORT%"
cd /d "%PROJECT_DIR%backend"
"%PROJECT_DIR%backend\venv\Scripts\python.exe" -m uvicorn app.main:app --host %PMM_HOST% --port %PMM_PORT%
endlocal
