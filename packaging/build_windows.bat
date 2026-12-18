@echo off
chcp 65001 >nul
rem 喺 Windows 執行：產生 dist\DiscToVideo.exe，再用 Inno Setup 開 installer.iss 做安裝檔
python -m pip install --upgrade pyinstaller pillow
python -m PyInstaller packaging\DiscToVideo.spec --noconfirm
echo 完成：dist\DiscToVideo.exe
pause
