$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = "C:\Users\wh109\.conda\envs\paper2trans\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    throw "Python environment not found: $python"
}

Start-Process `
    -FilePath $python `
    -ArgumentList @(
        "-m", "uvicorn", "app.main:app",
        "--app-dir", (Join-Path $root "backend"),
        "--host", "127.0.0.1",
        "--port", "8000",
        "--reload"
    ) `
    -WorkingDirectory $root `
    -WindowStyle Hidden

Start-Process `
    -FilePath "npm.cmd" `
    -ArgumentList @("run", "dev") `
    -WorkingDirectory (Join-Path $root "frontend") `
    -WindowStyle Hidden

Write-Host "PaperTrans is starting."
Write-Host "Frontend: http://127.0.0.1:5173"
Write-Host "API:      http://127.0.0.1:8000"
