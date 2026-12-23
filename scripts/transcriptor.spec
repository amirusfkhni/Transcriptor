# PyInstaller spec: builds dist/Transcriptor/Transcriptor.exe (a folder, which starts faster
# and triggers fewer antivirus false positives than a single-file build).
#
#   pyinstaller scripts/transcriptor.spec --noconfirm
#
# scripts/build.ps1 runs this, tests the result and wraps it in an installer and a zip.

import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "src/transcriptor/__init__.py").read_text()).group(1)

datas, binaries, hiddenimports = [], [], []
# Packages with native libraries or data files that PyInstaller can't discover by itself.
for pkg in ("faster_whisper", "ctranslate2", "onnxruntime", "tokenizers", "av", "sherpa_onnx", "llama_cpp", "soundcard"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
datas += collect_data_files("certifi")
datas += [(str(ROOT / "src" / "transcriptor" / "locales"), "transcriptor/locales")]   # interface translations
hiddenimports += collect_submodules("huggingface_hub")   # imported lazily by faster_whisper
hiddenimports += collect_submodules("keyring.backends")  # found by entry point, invisible to PyInstaller
hiddenimports += ["win32ctypes.core", "anthropic"]

# Things we never use; excluding them keeps the download smaller.
excludes = [
    "tkinter", "matplotlib", "PIL", "pytest", "IPython", "notebook", "setuptools", "pip",
    "torch", "torchvision", "torchaudio", "tensorflow", "scipy", "pandas",
    "numba", "llvmlite", "sympy", "sklearn", "hf_xet",            # models are fetched by core.download_model
    "onnxruntime.quantization", "onnxruntime.transformers", "onnxruntime.tools",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtPdf", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtSql", "PySide6.QtTest",
]
hiddenimports = [h for h in hiddenimports if not any(h == e or h.startswith(e + ".") for e in excludes)]

version_info = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)
    nums = tuple(int(x) for x in (re.findall(r"\d+", VERSION) + ["0"] * 4)[:4])
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "amirusfkhni"),
                StringStruct("FileDescription", "Transcriptor - offline speech-to-text"),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", "Transcriptor"),
                StringStruct("LegalCopyright", "MIT License"),
                StringStruct("OriginalFilename", "Transcriptor.exe"),
                StringStruct("ProductName", "Transcriptor"),
                StringStruct("ProductVersion", VERSION),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
        ],
    )

a = Analysis(
    [str(ROOT / "scripts" / "launch.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Transcriptor",
    console=False,                       # no black console window
    icon=str(ROOT / "assets" / "icon.ico"),
    version=version_info,
    upx=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Transcriptor",
)
