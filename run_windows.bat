@echo off
cd /d "%~dp0"
py -3 dvd2video.py gui || python dvd2video.py gui || (
  echo.
  echo Failed to start. Please install Python 3 from python.org and tick "Add to PATH".
  pause
)
