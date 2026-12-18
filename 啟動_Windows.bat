@echo off
chcp 65001 >nul
cd /d %~dp0
where python >nul 2>nul && python disc_to_video.py && exit /b
where py >nul 2>nul && py disc_to_video.py && exit /b
echo 請先安裝 Python 3.10+（https://www.python.org）同 FFmpeg，詳見 README.md
pause
