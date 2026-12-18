@echo off
rem Build Disc2Video.exe on Windows - end users need NO Python.
cd /d "%~dp0.."
py -3 -m venv .build-venv || python -m venv .build-venv
.build-venv\Scripts\pip install --upgrade pip pyinstaller pillow rapidocr-onnxruntime
.build-venv\Scripts\python packaging\make_icons.py
.build-venv\Scripts\python packaging\fetch_codecs.py
.build-venv\Scripts\pyinstaller --clean --noconfirm packaging\Disc2Video.spec
echo Done: dist\Disc2Video.exe
echo Note: unsigned exe may show SmartScreen - click "More info" then "Run anyway".
