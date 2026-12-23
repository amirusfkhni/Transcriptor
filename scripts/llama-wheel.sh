#!/usr/bin/env bash
# Build and install llama-cpp-python (the on-this-computer assistant) on a Mac.
#
# PyPI has no ready-made Mac wheel, so it is built from source once and kept in wheels/ for next
# time. On Apple Silicon it uses Metal (the GPU); on an Intel Mac it is built for AVX2 processors
# (every Intel Mac since 2013), not just the one building it, so it can't crash on another Mac.
# Needs the Xcode command line tools (xcode-select --install) and CMake (pip installs it).
#
#   scripts/llama-wheel.sh [version] [folder]
set -euo pipefail

VERSION="${1:-0.3.38}"
OUT="${2:-wheels}"
cd "$(dirname "$0")/.."

wheel=$(ls "$OUT"/llama_cpp_python-"$VERSION"-*macosx*.whl 2>/dev/null | head -n 1 || true)
if [[ -z "$wheel" ]]; then
    echo "Building llama-cpp-python $VERSION for $(uname -m) Macs (takes several minutes, once)"
    common="-DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF"
    if [[ "$(uname -m)" == "arm64" ]]; then
        export CMAKE_ARGS="$common -DGGML_METAL=ON -DGGML_METAL_EMBED_LIBRARY=ON"
    else
        export CMAKE_ARGS="$common -DGGML_METAL=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON -DGGML_AVX512=OFF"
    fi
    export FORCE_CMAKE=1
    export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-14.0}"
    python -m pip wheel "llama-cpp-python==$VERSION" --no-deps --no-binary llama-cpp-python --wheel-dir "$OUT"
    wheel=$(ls "$OUT"/llama_cpp_python-"$VERSION"-*macosx*.whl | head -n 1)
fi
python -m pip install --quiet --force-reinstall --no-deps "$wheel"
python -m pip install --quiet "typing-extensions>=4.5" "numpy>=1.20" "diskcache>=5.6.1" "jinja2>=2.11.3"
echo "Installed $(basename "$wheel")"
