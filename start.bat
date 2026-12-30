@echo off
title DeliverIQ - AI Delivery Intelligence Platform
cd /d "%~dp0"

echo ========================================================
echo   DeliverIQ - AI Food Delivery Intelligence Platform
echo ========================================================

set PY=python3.11
where python3.11 >nul 2>&1
if errorlevel 1 (
    if exist ".venv\Scripts\python.exe" (
        set PY=.venv\Scripts\python.exe
    ) else (
        set PY=python
    )
)

echo Using Python: %PY%

if not exist "models\model_metadata.json" (
    echo [1/2] Training ML models on Zomato Dataset.csv...
    %PY% ml\train.py
    if errorlevel 1 (
        echo Model training failed. Please check dependencies.
        pause
        exit /b 1
    )
) else (
    echo [1/2] Trained ML models found in models\. Skipping training.
)

echo [2/2] Starting DeliverIQ API and Dashboard...
echo       Dashboard : http://localhost:8000
echo       Swagger   : http://localhost:8000/docs
echo.
start "" http://localhost:8000
%PY% -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
