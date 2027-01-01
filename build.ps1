# Build drpaper.exe (onefile, bundled skills / workflows / configs)
# Usage: run .\build.ps1 from the repo root
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

uv run python -m PyInstaller package.spec --noconfirm
if ($LASTEXITCODE -ne 0) {
    Write-Error "PyInstaller build failed (exit code $LASTEXITCODE)"
    exit $LASTEXITCODE
}

Write-Host ""
Write-Host "Build done: $PSScriptRoot\dist\drpaper.exe" -ForegroundColor Green
