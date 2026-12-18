#!/bin/bash
set -e
cd "$(dirname "$0")/.."
python3 -m pip install --upgrade pyinstaller pillow rapidocr-onnxruntime
python3 packaging/make_icons.py
python3 packaging/fetch_codecs.py
python3 -m PyInstaller packaging/DiscToVideo.spec --noconfirm
codesign --force --deep --sign - dist/DiscToVideo.app || true
hdiutil create -volname DiscToVideo -srcfolder dist/DiscToVideo.app -ov -format UDZO dist/DiscToVideo.dmg
echo "完成：dist/DiscToVideo.dmg（未簽署，首次開啟請右鍵→打開）"
