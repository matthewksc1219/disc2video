#!/bin/bash
cd "$(dirname "$0")"
python3 dvd2video.py gui || { echo; echo "開啟失敗：請確認已安裝 Python 3。"; read -p "按 Enter 關閉…"; }
