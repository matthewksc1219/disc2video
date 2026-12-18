#!/bin/bash
set -e
python3 -m pip install --upgrade pyinstaller pillow
python3 -m PyInstaller packaging/DiscToVideo.spec --noconfirm
hdiutil create -volname DiscToVideo -srcfolder dist/DiscToVideo.app -ov -format UDZO dist/DiscToVideo.dmg
echo "完成：dist/DiscToVideo.dmg"
