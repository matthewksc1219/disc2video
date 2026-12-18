# PyInstaller spec — builds a no-Python-needed App on each OS.
# IMPORTANT: PyInstaller cannot cross-compile. Build the macOS .app on a Mac,
# the Windows .exe on Windows, the Linux binary on Linux (or use the
# included GitHub Actions workflow, which does all three on real runners).
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).parent
icon = {
    "darwin": str(ROOT / "packaging" / "icon.icns"),
    "win32": str(ROOT / "packaging" / "icon.ico"),
}.get(sys.platform, str(ROOT / "packaging" / "icon.png"))

# Bundled subtitle OCR (RapidOCR + ONNX Runtime + Chinese/English models):
# users install no Tesseract, on any platform.
_ocr_datas, _ocr_binaries, _ocr_hidden = [], [], []
for _pkg in ("rapidocr_onnxruntime", "onnxruntime"):
    try:
        _d, _b, _h = collect_all(_pkg)
        _ocr_datas += _d; _ocr_binaries += _b; _ocr_hidden += _h
    except Exception as exc:
        print(f"WARNING: {_pkg} not collected ({exc}); OCR would be missing")

a = Analysis(
    [str(ROOT / "dvd2video.py")],
    pathex=[str(ROOT)],
    binaries=_ocr_binaries,
    # Codecs bundled INSIDE the app (packaging/fetch_codecs.py downloads the
    # official portable builds first) — users install nothing at all.
    datas=([(str(ROOT / "packaging" / "bundled-tools"), "tools")]
           if (ROOT / "packaging" / "bundled-tools").exists() else []) + _ocr_datas,
    hiddenimports=_ocr_hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=["pandas", "matplotlib", "scipy"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Disc2Video",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,               # UPX can trigger antivirus false positives
    console=False,           # GUI app; CLI still works when run from terminal
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,        # native arch of the build machine
    codesign_identity=None,  # ad-hoc signing handled by build script on macOS
    entitlements_file=None,
    icon=icon,
)

if sys.platform == "darwin":
    app = BUNDLE(
        exe,
        name="Disc2Video.app",
        icon=icon,
        bundle_identifier="hk.disc2video.app",
        info_plist={
            "CFBundleName": "碟影轉檔 Disc2Video",
            "CFBundleDisplayName": "碟影轉檔 Disc2Video",
            "CFBundleShortVersionString": "1.2.0",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
        },
    )
