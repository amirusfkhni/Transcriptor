<#
.SYNOPSIS
  Build Transcriptor for Windows: the app folder, a portable zip and the installer.

.DESCRIPTION
  Run from anywhere inside the repository, in a Python 3.10+ environment:

      powershell -ExecutionPolicy Bypass -File scripts\build.ps1

  Output (in dist\):
      Transcriptor\                          the app itself
      Transcriptor-<version>-portable.zip    unzip and run, keeps everything in its folder
      Transcriptor-<version>-setup.exe       the installer (needs Inno Setup 6)

.PARAMETER SkipTests      Don't run the test suite first.
.PARAMETER SkipInstaller  Don't build the installer.
.PARAMETER SelfTest       Also run a real transcription with the built app (downloads the
                          75 MB "tiny" model, so it needs an internet connection).
#>
param([switch]$SkipTests, [switch]$SkipInstaller, [switch]$SelfTest)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" } }

$version = (Select-String -Path "src\transcriptor\__init__.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Building Transcriptor $version"

Step "Installing build requirements"
python -m pip install --quiet --upgrade pip
& (Join-Path $PSScriptRoot "llama-wheel.ps1")       # llama.cpp built for every AVX2 processor
python -m pip install --quiet -e ".[dev]" -c scripts\build-versions.txt   # known versions, the same every time
Check "pip install"

Step "Building the program for Telegram's TinyASR"
python scripts\build-tiny.py
Check "Building transcriptor-tiny"

if (-not $SkipTests) {
    Step "Running the tests"
    $env:QT_QPA_PLATFORM = "offscreen"
    python -m pytest -q
    Check "Tests"
    Remove-Item Env:QT_QPA_PLATFORM
}

Step "Building the program for the graphics chip"
& (Join-Path $PSScriptRoot "graphics.ps1")

Step "Building the app with PyInstaller"
python -m PyInstaller scripts\transcriptor.spec --noconfirm --clean
Check "PyInstaller"
$exe = Join-Path $root "dist\Transcriptor\Transcriptor.exe"
foreach ($file in "transcriptor-tiny.exe", "licenses\TinyASR-source.zip", "licenses\TinyASR-GPL-3.0.txt") {
    if (-not (Test-Path "dist\Transcriptor\_internal\$file")) { throw "The app was built without $file" }
}

Step "Smoke test: start the app and close it again"
$p = Start-Process $exe -ArgumentList "--smoke-test" -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "Smoke test failed (exit code $($p.ExitCode)). See %APPDATA%\Transcriptor\error.log" }

if ($SelfTest) {
    Step "Does TinyASR inside the app hear what was said?"
    python scripts\build-tiny.py --check dist\Transcriptor\_internal\transcriptor-tiny.exe
    Check "TinyASR"

    Step "Self-test: download the tiny model and transcribe a generated recording"
    $report = Join-Path $root "dist\self-test.txt"
    $p = Start-Process $exe -ArgumentList "--self-test", "--report", "`"$report`"" -Wait -PassThru
    if (Test-Path $report) { Get-Content $report | Write-Host }
    if ($p.ExitCode -ne 0) { throw "Self-test failed (exit code $($p.ExitCode))" }
}

Step "Packing the portable zip"
$zip = Join-Path $root "dist\Transcriptor-$version-portable.zip"
$stage = Join-Path $root "build\portable\Transcriptor"
if (Test-Path (Split-Path $stage)) { Remove-Item (Split-Path $stage) -Recurse -Force }
New-Item -ItemType Directory -Force $stage | Out-Null
Copy-Item "dist\Transcriptor\*" $stage -Recurse
# The marker that makes this copy keep its settings and models in a "data" folder beside it.
Set-Content (Join-Path $stage "portable.txt") "Transcriptor keeps its settings and downloaded models in the 'data' folder next to this file. Delete this file to use the normal per-user folders instead."
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path $stage -DestinationPath $zip -CompressionLevel Optimal
Write-Host "  $zip"

if (-not $SkipInstaller) {
    Step "Building the installer"
    $iscc = Get-Command iscc -ErrorAction SilentlyContinue
    $isccPath = if ($iscc) { $iscc.Source } else { Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe" }
    if (-not (Test-Path $isccPath)) {
        Write-Warning "Inno Setup 6 was not found, so no installer was built. Get it from https://jrsoftware.org/isdl.php"
    } else {
        & $isccPath /Qp "/DAppVersion=$version" "installer\transcriptor.iss"
        Check "Inno Setup"
        Write-Host "  $(Join-Path $root "dist\Transcriptor-$version-setup.exe")"
    }
}

Step "Done"
Get-ChildItem dist -File | Format-Table Name, @{ Name = "Size (MB)"; Expression = { [math]::Round($_.Length / 1MB, 1) } } -AutoSize
