# Launches both FastAPI backend (port 8000) and React + Vite frontend (port 5173) in separate windows.
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "Set-Location '$Root\backend'; uvicorn app.main:app --reload --port 8000"
)

Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "`$env:Path = 'C:\Program Files\nodejs;' + `$env:Path; Set-Location '$Root\frontend'; npm run dev"
)

Write-Host "Started Backend (http://127.0.0.1:8000) and Frontend (http://localhost:5173)." -ForegroundColor Green
