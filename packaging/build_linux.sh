#!/bin/bash
# Build the Linux binary — end users need NO Python.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .build-venv
.build-venv/bin/pip install --upgrade pip pyinstaller pillow rapidocr-onnxruntime
.build-venv/bin/python packaging/make_icons.py
.build-venv/bin/python packaging/fetch_codecs.py
.build-venv/bin/pyinstaller --clean --noconfirm packaging/Disc2Video.spec
echo "Done: dist/Disc2Video"
