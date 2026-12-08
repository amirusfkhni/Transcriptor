<#
.SYNOPSIS
  Build and install llama-cpp-python (the on-this-computer assistant) for any modern PC.

.DESCRIPTION
  The ready-made llama.cpp wheels are compiled for the processor of the machine that built them
  and can crash elsewhere with "illegal instruction" (0xc000001d). This builds it once for the
  common AVX2 instruction set (every Intel and AMD processor since about 2013), without OpenMP so
  no extra runtime DLL is needed, and keeps the wheel in wheels\ for next time. Needs Visual Studio
  Build Tools (C++); CI has them.
#>
param([string]$Version = "0.3.38", [string]$Out = "wheels")

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$wheel = Get-ChildItem $Out -Filter "llama_cpp_python-$Version-*.whl" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $wheel) {
    Write-Host "Building llama-cpp-python $Version for AVX2 processors (takes several minutes, once)"
    $env:CMAKE_ARGS = "-DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON " +
                      "-DGGML_AVX512=OFF -DGGML_OPENMP=OFF -DLLAMA_CURL=OFF"
    $env:FORCE_CMAKE = "1"
    python -m pip wheel "llama-cpp-python==$Version" --no-deps --no-binary llama-cpp-python --wheel-dir $Out
    if ($LASTEXITCODE -ne 0) { throw "Building llama-cpp-python failed (exit code $LASTEXITCODE)" }
    $wheel = Get-ChildItem $Out -Filter "llama_cpp_python-$Version-*.whl" | Select-Object -First 1
}
python -m pip install --quiet --force-reinstall --no-deps $wheel.FullName
if ($LASTEXITCODE -ne 0) { throw "Installing $($wheel.Name) failed" }
python -m pip install --quiet "typing-extensions>=4.5" "numpy>=1.20" "diskcache>=5.6.1" "jinja2>=2.11.3"
Write-Host "Installed $($wheel.Name)"
