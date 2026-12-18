#!/bin/bash
cd "$(dirname "$0")"
python3 disc_to_video.py || { echo "請先安裝 Python 3.10+ 同 FFmpeg，詳見 README.md"; read -p "按 Enter 關閉"; }
