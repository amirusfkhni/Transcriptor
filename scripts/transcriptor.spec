# PyInstaller spec: builds dist/Transcriptor/Transcriptor.exe (a folder, which starts faster
# and triggers fewer antivirus false positives than a single-file build).
#
#   pyinstaller scripts/transcriptor.spec --noconfirm

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas, binaries, hiddenimports = [], [], []
# Packages with native libraries or data files that PyInstaller can't discover by itself.
for pkg in ("faster_whisper", "ctranslate2", "onnxruntime", "tokenizers", "av"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
datas += collect_data_files("certifi")
hiddenimports += collect_submodules("huggingface_hub")

# Things we never use; excluding them keeps the download smaller.
excludes = [
    "tkinter", "matplotlib", "PIL.ImageTk", "pytest", "IPython", "notebook",
    "torch", "torchvision", "torchaudio", "tensorflow", "scipy", "pandas",
    "numba", "llvmlite", "PIL", "sympy", "sklearn",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtCharts", "PySide6.QtDataVisualization",
]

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
