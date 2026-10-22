$ErrorActionPreference = "Stop"

$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $PSScriptRoot ".buildvenv\Scripts\python.exe"
$iscc = Join-Path $PSScriptRoot "tools\inno\ISCC.exe"

if (-not (Test-Path $python)) {
    throw "缺少构建环境：$python"
}
if (-not (Test-Path $iscc)) {
    throw "缺少 Inno Setup 编译器：$iscc"
}

Set-Location $root
$env:PYTHONNOUSERSITE = "1"
$build = Join-Path $PSScriptRoot "build"
$dist = Join-Path $PSScriptRoot "dist"
if (Test-Path $build) { Remove-Item -Recurse -Force -LiteralPath $build }
if (Test-Path $dist) { Remove-Item -Recurse -Force -LiteralPath $dist }

& $python -m PyInstaller `
    --noconfirm --clean --onedir --noconsole `
    --name CompanyLookupMVP `
    --distpath $dist --workpath $build --specpath $PSScriptRoot `
    --add-data "$root\app\templates;app\templates" `
    --add-data "$root\app\static;app\static" `
    --add-data "$root\app\data;app\data" `
    --collect-all playwright `
    "$root\run_workbench.py"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& $iscc (Join-Path $PSScriptRoot "CompanyLookupMVP.iss")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Get-Item (Join-Path $root "release\企业客户查询工作台-Setup-0.3.0.exe")
