@echo off
chcp 65001 >nul
rem Windows 打包：內置 FFmpeg 引擎 + 字幕 OCR，用戶零安裝
python -m pip install --upgrade pyinstaller pillow rapidocr-onnxruntime
python packaging\make_icons.py
python packaging\fetch_codecs.py
python -m PyInstaller packaging\DiscToVideo.spec --noconfirm
echo 完成：dist\DiscToVideo.exe（再用 Inno Setup 開 packaging\installer.iss 做安裝檔）
pause
