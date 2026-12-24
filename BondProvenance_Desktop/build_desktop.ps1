# Build the standalone Windows desktop package (BondProvenance.exe + _internal).
#
# Prerequisites:
#   1. A build virtual environment at <repo>\.venv-desktop-build containing:
#        - Python 3.13
#        - CPU PyTorch 2.8.0
#        - BondProvenance_Web\requirements.txt
#        - pyinstaller (and pyinstaller-hooks-contrib)
#   2. Extract the inference bundle to <repo>\BondProvenance_Web_Bundle_20261222
#      (download from GitHub Releases).
#
# Usage:
#   cd BondProvenance_Desktop
#   .\build_desktop.ps1

param(
    [string]$BuildEnv = (Join-Path (Split-Path -Parent $PSScriptRoot) ".venv-desktop-build"),
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Desktop = (Resolve-Path $PSScriptRoot).Path
$Web = Join-Path $Root "BondProvenance_Web"
$Bundle = Join-Path $Root "BondProvenance_Web_Bundle_20261222"
if (-not $Python) { $Python = Join-Path $BuildEnv "Scripts\python.exe" }
$PyInstaller = Join-Path $BuildEnv "Scripts\pyinstaller.exe"
$KernelData = Join-Path $BuildEnv "Lib\site-packages\kernels\_internals\python_depends.json"

foreach ($p in @($Python, $PyInstaller, $Web, $Bundle, $KernelData)) {
    if (-not (Test-Path $p)) {
        throw "Required path not found: $p"
    }
}

$args = @(
    "--noconfirm", "--clean", "--windowed", "--noupx",
    "--name", "BondProvenance",
    "--icon", (Join-Path $Desktop "assets\bondprovenance.ico"),
    "--paths", $Web,
    "--add-data", "$Web\static;app\static",
    "--add-data", "$Web\data;app\data",
    "--add-data", "$Bundle;BondProvenance_Web_Bundle_20261222",
    "--add-data", "$KernelData;kernels\_internals",
    "--hidden-import", "app",
    "--hidden-import", "reaction_kb",
    "--exclude-module", "tkinter",
    "--collect-all", "torch",
    "--collect-all", "transformers",
    "--collect-all", "tokenizers",
    "--collect-all", "safetensors",
    "--collect-all", "rdkit",
    "--collect-all", "numpy",
    "--collect-all", "uvicorn",
    "--collect-all", "fastapi",
    "--collect-all", "starlette",
    "--collect-all", "pydantic",
    "--collect-all", "huggingface_hub",
    "--collect-all", "kernels",
    "--distpath", (Join-Path $Desktop "dist"),
    "--workpath", (Join-Path $Desktop "build"),
    "--specpath", (Join-Path $Desktop "build"),
    (Join-Path $Desktop "src\desktop_main.py")
)

& $PyInstaller @args
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

# Trim unused static libraries, headers and tests from the collected torch package.
$internal = Join-Path $Desktop "dist\BondProvenance\_internal"
Get-ChildItem $internal -Recurse -File -Filter *.lib -ErrorAction SilentlyContinue | Remove-Item -Force
foreach ($sub in @("torch\include", "torch\share", "torch\testing", "torch\bin")) {
    $p = Join-Path $internal $sub
    if (Test-Path $p) { Remove-Item $p -Recurse -Force }
}
Get-ChildItem $internal -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

$out = Join-Path $Desktop "dist\BondProvenance\BondProvenance.exe"
if (-not (Test-Path $out)) { throw "Build finished but exe was not found: $out" }
Write-Host "Built: $out"
