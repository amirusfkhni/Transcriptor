<#
.SYNOPSIS
  Build build\transcriptor-graphics.exe: it lets an Intel or AMD graphics chip do the listening half of Whisper.

.DESCRIPTION
  Built from installer\graphics and a pinned version of ggml, the library inside whisper.cpp, with
  Vulkan. Kept for next time: delete build\transcriptor-graphics.exe to build it again. Needs git,
  Visual Studio Build Tools (C++ and CMake) and the Vulkan SDK (https://vulkan.lunarg.com). CI has them.

.PARAMETER Work  A folder with a SHORT path: the build makes very long file names, which Windows limits.
#>
param([string]$Work = (Join-Path $env:SystemDrive "\tg"))

$ErrorActionPreference = "Stop"
$commit = "96ec4d9823e9d0211944172da35f9f29134af990"       # whisper.cpp 1.9.6; also in graphics.sh
$root = Split-Path -Parent $PSScriptRoot
$program = Join-Path $root "build\transcriptor-graphics.exe"
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" } }

if (Test-Path $program) { Write-Host "Already built: $program"; return }
if (-not $env:VULKAN_SDK) { throw "The Vulkan SDK is missing: install it from https://vulkan.lunarg.com and open a new window" }

Write-Host "Building the graphics program (takes several minutes, once)"
$source = Join-Path $Work "src"
New-Item -ItemType Directory -Force $source, (Join-Path $root "build") | Out-Null
git -C $source init --quiet
Check "git init"
git -C $source fetch --quiet --depth 1 https://github.com/ggml-org/whisper.cpp $commit
Check "Fetching whisper.cpp"
git -C $source checkout --quiet --force $commit
Check "git checkout"
cmake -S (Join-Path $root "installer\graphics") -B (Join-Path $Work "b") -A x64 "-DGGML_DIR=$source\ggml"
Check "CMake"
cmake --build (Join-Path $Work "b") --config Release --target transcriptor-graphics --parallel 4
Check "Building transcriptor-graphics"
Copy-Item (Join-Path $Work "b\Release\transcriptor-graphics.exe") $program
& $program --list
Check "Starting transcriptor-graphics"
Write-Host ("Built {0} ({1:N0} MB)" -f $program, ((Get-Item $program).Length / 1MB))
