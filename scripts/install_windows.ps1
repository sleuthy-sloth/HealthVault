#requires -Version 5.1
<#
.SYNOPSIS
  Installs HealthVault Hub dependencies on the Windows laptop.
.DESCRIPTION
  Creates a Python virtual environment, installs backend requirements, copies .env.example,
  optionally installs Ollama (winget) and pulls the configured models, and prints the run command.
  Runs system-level installs ONLY when you pass -InstallOllama (asks before doing so).
#>
param(
    [switch]$InstallOllama,
    [switch]$SkipModels,
    [switch]$WithFrontend
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "== HealthVault Hub install ==" -ForegroundColor Cyan

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python 3.11+ not found. Install from python.org or: winget install Python.Python.3.11"
}

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example — edit model names/paths before starting."
}

$venv = Join-Path $Root "backend\.venv"
if (-not (Test-Path $venv)) {
    python -m venv $venv
}
$py = Join-Path $venv "Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r (Join-Path $Root "backend\requirements.txt")
& $py -m pip install -r (Join-Path $Root "backend\requirements-ai.txt")

if ($InstallOllama) {
    if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            throw "winget not found. Install Ollama from https://ollama.com/download"
        }
        Write-Host "Installing Ollama via winget..." -ForegroundColor Yellow
        winget install --id Ollama.Ollama -e --accept-source-agreements --accept-package-agreements
    } else {
        Write-Host "Ollama already installed."
    }
}

if (-not $SkipModels) {
    $envMap = @{}
    Get-Content (Join-Path $Root ".env") | ForEach-Object {
        if ($_ -match '^\s*([A-Z0-9_]+)\s*=\s*(.+?)\s*$') { $envMap[$Matches[1]] = $Matches[2] }
    }
    $models = @(
        $envMap['EMBED_MODEL'],
        $envMap['LLM_MODEL'],
        $envMap['VISION_MODEL']
    ) | Where-Object { $_ -and $_.Trim() -ne "" } | Select-Object -Unique
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        foreach ($m in $models) {
            Write-Host "ollama pull $m" -ForegroundColor Yellow
            ollama pull $m
        }
    } else {
        Write-Host "Ollama not on PATH yet. After installing, run: $($models | ForEach-Object { "ollama pull $_" } )" -ForegroundColor Yellow
    }
}

if ($WithFrontend) {
    Push-Location (Join-Path $Root "frontend")
    npm install
    Pop-Location
}

Write-Host ""
Write-Host "Next steps:" -ForegroundColor Green
Write-Host "  1. cd backend"
Write-Host "  2. .\.venv\Scripts\Activate.ps1"
Write-Host "  3. uvicorn app.main:app --host 127.0.0.1 --port 8000"
Write-Host "  4. Frontend: cd frontend; npm ci; npm run build; npx next start -H 127.0.0.1 -p 3000"
Write-Host "     (dev: npm run dev). Next proxies /api/* to the loopback Hub."
Write-Host ""
Write-Host "To reach everything from the Mac/iPhone/iPad over Tailscale:"
Write-Host "  1. Set HEALTHVAULT_TOKEN in .env (required; tailscale serve proxies from loopback)"
Write-Host "  2. tailscale serve --bg --https=443 http://127.0.0.1:3000   (recommended: UI + /api via Next)"
Write-Host "     or: tailscale serve --bg --https=443 http://127.0.0.1:8000   (direct Hub API only)"
Write-Host "  Do NOT bind uvicorn to 0.0.0.0."
