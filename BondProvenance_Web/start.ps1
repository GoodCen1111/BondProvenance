param(
    [int]$Port = 8000,
    [string]$BindHost = "127.0.0.1",
    [string]$Device = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$python = $env:BP_PYTHON
if (-not $python) {
    $candidate = Join-Path (Split-Path -Parent $root) ".venv313\Scripts\python.exe"
    if (Test-Path $candidate) { $python = $candidate } else { $python = "python" }
}

$env:BP_HOST = $BindHost
$env:BP_PORT = "$Port"
if ($Device) { $env:BP_DEVICE = $Device }

Write-Host ""
Write-Host "BondProvenance Web" -ForegroundColor Cyan
Write-Host "  Python : $python"
Write-Host "  Listen : http://${BindHost}:${Port}"
Write-Host "  Device : $(if ($Device) { $Device } elseif ($env:BP_DEVICE) { $env:BP_DEVICE } else { 'auto' })"
Write-Host "  Stop   : Ctrl + C"
Write-Host ""

& $python -m uvicorn app:app --host $BindHost --port $Port --workers 1
