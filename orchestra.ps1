# Orchestra — single-command launcher (Windows)
# Usage: .\orchestra.ps1 [-Setup]
param([switch]$Setup)

$ErrorActionPreference = 'Stop'

$ScriptDir  = $PSScriptRoot
$WebDir     = Join-Path $ScriptDir 'web'
$VenvPython = Join-Path $ScriptDir '.venv\Scripts\python.exe'
$VenvPip    = Join-Path $ScriptDir '.venv\Scripts\pip.exe'

# ── Colours ────────────────────────────────────────────────────────────────────
function ok   { Write-Host "  " -NoNewline; Write-Host "v" -ForegroundColor Green  -NoNewline; Write-Host "  $args" }
function warn { Write-Host "  " -NoNewline; Write-Host "!" -ForegroundColor Yellow -NoNewline; Write-Host "  $args" }
function err  { Write-Host "  " -NoNewline; Write-Host "x" -ForegroundColor Red    -NoNewline; Write-Host "  $args" }
function hdr  { Write-Host "`n$args" -ForegroundColor Blue }

# ── --setup mode ───────────────────────────────────────────────────────────────
if ($Setup) {
    hdr "Orchestra — first-time setup"

    # .env
    $envFile    = Join-Path $ScriptDir '.env'
    $envExample = Join-Path $ScriptDir '.env.example'
    if (-not (Test-Path $envFile)) {
        Copy-Item $envExample $envFile
        warn ".env created from .env.example — add your OPENAI_API_KEY"
    } else {
        ok ".env exists"
    }

    # Python venv
    if (-not (Test-Path $VenvPython)) {
        hdr "Creating Python venv..."
        python -m venv (Join-Path $ScriptDir '.venv')
    } else {
        ok "Python venv exists"
    }

    # Python deps
    hdr "Installing Python dependencies..."
    & $VenvPip install -r (Join-Path $ScriptDir 'requirements.txt')
    ok "Python dependencies installed"

    # Web deps
    hdr "Installing web dependencies..."
    npm install --prefix $WebDir
    ok "Web dependencies installed"

    Write-Host "`nSetup complete." -ForegroundColor Green -NoNewline
    Write-Host " Run " -NoNewline
    Write-Host ".\orchestra.ps1" -ForegroundColor Blue -NoNewline
    Write-Host " to start Orchestra.`n"
    exit 0
}

# ── Pre-flight checks ──────────────────────────────────────────────────────────
$fail = $false

# Load .env if present
$envFile = Join-Path $ScriptDir '.env'
if (Test-Path $envFile) {
    Get-Content $envFile | ForEach-Object {
        if ($_ -match '^\s*([^#][^=]+)=(.*)$') {
            $name  = $Matches[1].Trim()
            $value = $Matches[2].Trim().Trim('"').Trim("'")
            [System.Environment]::SetEnvironmentVariable($name, $value, 'Process')
        }
    }
}

if (-not $env:OPENAI_API_KEY) {
    err "OPENAI_API_KEY is not set."
    err "Add it to $envFile or set it in your environment."
    $fail = $true
}

if (-not (Test-Path $VenvPython)) {
    err "Python venv not found. Run:  .\orchestra.ps1 -Setup"
    $fail = $true
}

if (-not (Test-Path (Join-Path $WebDir 'node_modules'))) {
    err "Web dependencies not installed. Run:  .\orchestra.ps1 -Setup"
    $fail = $true
}

if ($fail) { exit 1 }

# ── Start API server ───────────────────────────────────────────────────────────
$apiPort = if ($env:ORCHESTRA_API_PORT) { $env:ORCHESTRA_API_PORT } else { '7890' }

Push-Location $ScriptDir
$apiProc = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "uvicorn", "api.main:app",
                  "--host", "127.0.0.1",
                  "--port", $apiPort,
                  "--log-level", "warning" `
    -PassThru -NoNewWindow

# Wait for the API to become ready (up to 10 s)
$ready = $false
for ($i = 0; $i -lt 20; $i++) {
    try {
        $null = Invoke-RestMethod "http://localhost:$apiPort/health" -ErrorAction Stop
        $ready = $true
        break
    } catch {
        Start-Sleep -Milliseconds 500
    }
}

if (-not $ready) {
    Write-Host "Warning: API health check timed out — it may still be starting." -ForegroundColor Yellow
}

# ── Launch web dev server (foreground) ─────────────────────────────────────────
try {
    npm run dev --prefix $WebDir
} finally {
    if ($apiProc -and -not $apiProc.HasExited) {
        $apiProc.Kill()
    }
    Pop-Location
}
