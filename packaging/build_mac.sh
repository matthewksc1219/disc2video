#!/bin/bash
# Build Disc2Video.app on a Mac — end users need NO Python.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .build-venv
.build-venv/bin/pip install --upgrade pip pyinstaller pillow rapidocr-onnxruntime
.build-venv/bin/python packaging/make_icons.py
.build-venv/bin/python packaging/fetch_codecs.py
.build-venv/bin/pyinstaller --clean --noconfirm packaging/Disc2Video.spec
# Ad-hoc sign so Gatekeeper allows right-click -> Open on other Macs.
codesign --force --deep --sign - dist/Disc2Video.app || true
ditto -c -k --keepParent dist/Disc2Video.app dist/Disc2Video-mac.zip
echo "Done: dist/Disc2Video.app  and  dist/Disc2Video-mac.zip"
echo "First open on another Mac: right-click the app -> Open (unsigned app)."
