param([switch]$BackendOnly)

$ErrorActionPreference = 'Stop'
$backend = Join-Path $PSScriptRoot 'backend'
$frontend = Join-Path $PSScriptRoot 'frontend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
$health = 'http://127.0.0.1:8000/api/health'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Create the backend virtual environment and install requirements first. See README.md.'
}

function Test-DocwiseApi {
    try {
        $result = Invoke-RestMethod -Uri $health -TimeoutSec 2
        return ($result.status -eq 'ok' -and $result.service -eq 'document-intelligence-api')
    } catch {
        return $false
    }
}

if ($BackendOnly) {
    if (Test-DocwiseApi) {
        Write-Host 'Docwise API is already running at http://127.0.0.1:8000.'
        return
    }
    Push-Location $backend
    try {
        & $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
        if ($LASTEXITCODE -ne 0) { throw "FastAPI exited with code $LASTEXITCODE." }
    } finally {
        Pop-Location
    }
    return
}

if (-not (Test-Path -LiteralPath (Join-Path $frontend 'node_modules\.bin\vite.cmd'))) {
    throw 'Run npm install inside frontend first. See README.md.'
}
$npm = (Get-Command npm.cmd -ErrorAction Stop).Source
$apiProcess = $null

try {
    if (-not (Test-DocwiseApi)) {
        $logs = Join-Path $backend 'data'
        New-Item -ItemType Directory -Path $logs -Force | Out-Null
        $errorLog = Join-Path $logs 'dev-backend.error.log'
        $startOptions = @{
            FilePath = $python
            ArgumentList = @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000','--no-access-log')
            WorkingDirectory = $backend
            WindowStyle = 'Hidden'
            PassThru = $true
            RedirectStandardOutput = Join-Path $logs 'dev-backend.log'
            RedirectStandardError = $errorLog
        }
        $apiProcess = Start-Process @startOptions

        $deadline = (Get-Date).AddSeconds(20)
        while (-not (Test-DocwiseApi)) {
            if ($apiProcess.HasExited -or (Get-Date) -ge $deadline) {
                throw "FastAPI did not become ready on port 8000. Check $errorLog."
            }
            Start-Sleep -Milliseconds 300
        }
    }

    Write-Host 'Docwise API is ready. Starting Vite at http://localhost:5173.'
    Push-Location $frontend
    try {
        & $npm run dev -- --strictPort
        if ($LASTEXITCODE -ne 0) { throw "Vite exited with code $LASTEXITCODE." }
    } finally {
        Pop-Location
    }
} finally {
    if ($apiProcess -and -not $apiProcess.HasExited) {
        Stop-Process -InputObject $apiProcess -ErrorAction SilentlyContinue
    }
}
