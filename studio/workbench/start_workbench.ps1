param(
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"
$StudioRoot = Split-Path -Parent $PSScriptRoot
$Port = if ($env:JIMENG_WB_PORT) { $env:JIMENG_WB_PORT } else { "8777" }
$env:JIMENG_STUDIO_ROOT = $StudioRoot
$env:JIMENG_WB_PORT = $Port

$WorkbenchUrl = "http://127.0.0.1:$Port"
$HealthUrl = "$WorkbenchUrl/api/health"
$ServerPy = Join-Path $PSScriptRoot "server.py"
$RuntimeDir = Join-Path $StudioRoot "runtime"
$StdoutLog = Join-Path $RuntimeDir "workbench_stdout.log"
$StderrLog = Join-Path $RuntimeDir "workbench.log"

if (-not (Test-Path $RuntimeDir)) {
    New-Item -ItemType Directory -Path $RuntimeDir -Force | Out-Null
}

$IsRunning = $false
try {
    $resp = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 2 -ErrorAction Stop
    if ($resp.ok -eq $true) {
        $IsRunning = $true
    }
} catch {
    $IsRunning = $false
}

if (-not $IsRunning) {
    $PyCmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $PyCmd) { $PyCmd = Get-Command python3 -ErrorAction SilentlyContinue }
    if (-not $PyCmd) {
        Write-Error "Python 3 not found in PATH."
        exit 1
    }
    $PyExe = $PyCmd.Source
    Start-Process -FilePath $PyExe `
        -ArgumentList "`"$ServerPy`"" `
        -WorkingDirectory $PSScriptRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $StdoutLog `
        -RedirectStandardError $StderrLog | Out-Null

    $deadline = (Get-Date).AddSeconds(6)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 250
        try {
            $resp = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 1 -ErrorAction Stop
            if ($resp.ok -eq $true) {
                $IsRunning = $true
                break
            }
        } catch {
            # wait for server boot
        }
    }
}

if (-not $IsRunning) {
    Write-Error "Failed to start Jimeng Studio Workbench on $WorkbenchUrl. Check $StderrLog"
    exit 1
}

Write-Output "Jimeng Studio Workbench is running at $WorkbenchUrl"
if ($OpenBrowser) {
    Start-Process $WorkbenchUrl | Out-Null
}
