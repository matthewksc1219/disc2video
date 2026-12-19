#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DiscToVideo — 影片光碟一鍵轉影片檔
====================================
設計原則：使用者只揀「放邊度」同撳「一鍵轉換」，
編碼、音軌、字幕、去交錯、畫面比例全部由程式自動決定。

支援來源（只處理使用者有權轉換、未加密嘅光碟／檔案）：
  DVD      : 光碟機 / VIDEO_TS 資料夾 / VOB / DVD ISO（未加密）
  VCD/SVCD : MPEGAV 資料夾 / .DAT / .MPG
  Blu-ray  : BDMV 資料夾 / .M2TS（未加密）
  一般影片 : MP4 / MKV / MOV / AVI / TS / WMV / FLV / WebM 等

輸出預設（唔使識編碼，揀用途就得）：
  universal  一鍵通用 MP4   H.264 + AAC，手機/電腦/電視都播到（推薦）
  archive    收藏原汁原味   MKV 直接複製所有影音字幕軌，零畫質損失、最快
  hevc       高畫質細檔案   H.265/HEVC + AAC，檔案細約一半
  av1        最新細檔案     AV1 + Opus (MKV)，檔案最細、轉得較慢
  compatible 舊裝置相容     720p H.264 + AAC 立體聲
  iphone/android/tv/whatsapp/youtube  裝置預設（自動解像度/碼率）
  audio      只抽聲音       MP3

v2.0：三語介面（繁/簡/英）、批量佇列連續跑、章節清單連縮圖、
DVD 圖像字幕 OCR 轉文字（可選 RapidOCR，缺失時誠實降級）、
打包版內置 FFmpeg 引擎，用戶零安裝。
v2.6：字幕翻譯引導（自帶 AI Key，可選）、光碟收藏目錄、章節選單匯出。

引擎：FFmpeg / FFprobe（自動喺 tools/、程式旁邊、PATH 入面搵）。
本程式不包含、亦不會繞過 CSS / AACS 等光碟加密保護。
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "碟轉影 DiscToVideo 影片光碟轉檔"
VERSION = "2.9.0"

# ---- 溫和新版本提示（update_check.py；失敗靜默、唔阻啟動/主要功能）----
try:
    import update_check as _uc
except Exception:  # 單檔運行搵唔到模組時靜默停用提示
    _uc = None
def _update_state_path():
    return Path.home() / ".disc2video" / "update_check.json"
def _check_update_cli(lang="zh-Hant"):
    if _uc is None:
        print("暫時未能檢查新版本，唔影響使用。"); return 0
    return _uc.cli_check(VERSION, lang, _update_state_path())
def _schedule_update_gui(root, lang_getter):
    if _uc is not None:
        try: _uc.schedule_gui_check(root, VERSION, lang_getter, _update_state_path())
        except Exception: pass
def _cli_update_notice_start():
    try: return _uc.start_cli_notice(VERSION, _update_state_path()) if _uc else None
    except Exception: return None
def _cli_update_notice_finish(q, lang="zh-Hant"):
    if q is not None and _uc is not None:
        try: _uc.print_cli_notice_if_ready(q, lang)
        except Exception: pass

VIDEO_EXTS = {".vob", ".mpg", ".mpeg", ".dat", ".m2ts", ".mts", ".ts",
              ".mp4", ".mkv", ".mov", ".avi", ".wmv", ".flv", ".webm",
              ".m4v", ".3gp", ".rmvb", ".divx"}
TEXT_SUB_CODECS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt",
                   "text", "microdvd", "mpl2", "pjs", "vplayer"}
BITMAP_SUB_CODECS = {"dvd_subtitle", "dvb_subtitle", "hdmv_pgs_subtitle",
                     "xsub", "pgssub"}

PRESETS = {
    "universal":  ("一鍵通用 MP4（推薦）", ".mp4",
                   "手機、電腦、電視、WhatsApp 都播到；畫質接近原碟"),
    "archive":    ("收藏原汁原味 MKV", ".mkv",
                   "唔重新編碼，保留全部音軌字幕，零損失、最快、檔案最大"),
    "hevc":       ("高畫質細檔案 MP4", ".mp4",
                   "H.265 編碼，畫質相若但檔案細約一半；較新裝置先播到"),
    "av1":        ("最新細檔案 MKV", ".mkv",
                   "AV1 編碼檔案最細，適合長期收藏；轉換時間較長"),
    "compatible": ("舊裝置相容 MP4", ".mp4",
                   "720p 立體聲，舊電視、舊平板、車機都播到"),
    "iphone":     ("iPhone / iPad MP4", ".mp4",
                   "1080p H.264 + AAC，AirDrop 入 iPhone/iPad 即播"),
    "android":    ("Android 手機 MP4", ".mp4",
                   "1080p H.264 + AAC，Android 手機平板即播"),
    "tv":         ("電視大畫面 MP4", ".mp4",
                   "保留原解像度同多聲道，智能電視/USB 即播"),
    "whatsapp":   ("WhatsApp 分享 MP4", ".mp4",
                   "720p 細檔案，傳畀朋友唔使等"),
    "youtube":    ("YouTube 上載 MP4", ".mp4",
                   "高碼率 H.264，上載 YouTube 畫質最好"),
    "audio":      ("只抽聲音 MP3", ".mp3",
                   "演唱會碟、講座碟只保留聲音"),
}
# 裝置預設參數：max_width / 預設 CRF / 音訊碼率 / 立體聲
DEVICE_PRESETS = {
    "iphone":   {"max_width": 1920, "crf": 20, "audio_kbps": 192, "stereo": False},
    "android":  {"max_width": 1920, "crf": 20, "audio_kbps": 192, "stereo": False},
    "tv":       {"max_width": None, "crf": 18, "audio_kbps": 256, "stereo": False},
    "whatsapp": {"max_width": 1280, "crf": 26, "audio_kbps": 96,  "stereo": True},
    "youtube":  {"max_width": 3840, "crf": 16, "audio_kbps": 256, "stereo": False},
}
MP4_PRESETS = {"universal", "hevc", "compatible"} | set(DEVICE_PRESETS)

# ---------------------------------------------------------------- 三語介面
LANGS = {"zh-Hant": "繁體中文", "zh-Hans": "简体中文", "en": "English"}
STRINGS = {
 "title": {"zh-Hant": "影片光碟 → 影片檔", "zh-Hans": "影片光盘 → 影片文件", "en": "Disc → Video File"},
 "subtitle": {"zh-Hant": "唔使識編碼：揀來源、揀用途、撳一鍵轉換，其餘交畀程式。",
              "zh-Hans": "不用懂编码：选来源、选用途、按一键转换，其余交给程式。",
              "en": "No codec knowledge needed: pick a source, pick a use, press Convert."},
 "source": {"zh-Hant": "光碟／檔案：", "zh-Hans": "光盘／文件：", "en": "Disc / file:"},
 "pick_folder": {"zh-Hant": "揀資料夾／光碟機", "zh-Hans": "选文件夹／光驱", "en": "Choose folder / drive"},
 "pick_file": {"zh-Hant": "揀檔案", "zh-Hans": "选文件", "en": "Choose file"},
 "save_to": {"zh-Hant": "儲存去：", "zh-Hans": "保存到：", "en": "Save to:"},
 "pick_place": {"zh-Hant": "揀位置", "zh-Hans": "选位置", "en": "Choose"},
 "detected": {"zh-Hant": "偵測到嘅影片（撳住 Ctrl 可揀多個；唔揀就全部轉）：",
              "zh-Hans": "侦测到的影片（按住 Ctrl 可多选；不选就全部转）：",
              "en": "Detected titles (Ctrl-click for multiple; none selected = all):"},
 "tracks": {"zh-Hant": "音軌同字幕（預設全部保留，可逐條取消）",
            "zh-Hans": "音轨和字幕（默认全部保留，可逐条取消）",
            "en": "Audio & subtitles (all kept by default; untick to drop)"},
 "audio": {"zh-Hant": "音軌：", "zh-Hans": "音轨：", "en": "Audio:"},
 "subs": {"zh-Hant": "字幕：", "zh-Hans": "字幕：", "en": "Subtitles:"},
 "sub_mode": {"zh-Hant": "字幕方式：", "zh-Hans": "字幕方式：", "en": "Subtitle mode:"},
 "use": {"zh-Hant": "你想點用？", "zh-Hans": "你想怎么用？", "en": "What will you use it for?"},
 "accel": {"zh-Hant": "加速：", "zh-Hans": "加速：", "en": "Acceleration:"},
 "accel_hint": {"zh-Hant": "（auto 失敗會自動改 CPU，唔使理）",
                "zh-Hans": "（auto 失败会自动改 CPU，不用管）",
                "en": "(auto falls back to CPU automatically)"},
 "smooth": {"zh-Hant": "流暢優先（推薦）：交錯畫面還原成雙倍幀率，動作唔窒唔掉幀",
            "zh-Hans": "流畅优先（推荐）：交错画面还原成双倍帧率，动作不卡不掉帧",
            "en": "Smooth first (recommended): deinterlace to double frame rate"},
 "start": {"zh-Hant": "▶ 一鍵轉換", "zh-Hans": "▶ 一键转换", "en": "▶ Convert"},
 "cancel": {"zh-Hant": "取消", "zh-Hans": "取消", "en": "Cancel"},
 "open_out": {"zh-Hant": "打開輸出資料夾", "zh-Hans": "打开输出文件夹", "en": "Open output folder"},
 "pro": {"zh-Hant": "⚙ 專業設定…", "zh-Hans": "⚙ 专业设定…", "en": "⚙ Professional…"},
 "about": {"zh-Hant": "ℹ 關於／支援", "zh-Hans": "ℹ 关于／支援", "en": "ℹ About / Support"},
 "add_queue": {"zh-Hant": "＋ 加入佇列", "zh-Hans": "＋ 加入队列", "en": "+ Add to queue"},
 "queue": {"zh-Hant": "批量佇列", "zh-Hans": "批量队列", "en": "Batch queue"},
 "step1": {"zh-Hant": "第 1 步：放入光碟，揀光碟機或者 VIDEO_TS 資料夾。",
           "zh-Hans": "第 1 步：放入光盘，选光驱或 VIDEO_TS 文件夹。",
           "en": "Step 1: insert a disc, choose the drive or VIDEO_TS folder."},
 "language": {"zh-Hant": "語言：", "zh-Hans": "语言：", "en": "Language:"},
 "main_feature": {"zh-Hant": "主片", "zh-Hans": "正片", "en": "Main feature"},

 "mode_normal": {"zh-Hant": "普通模式", "zh-Hans": "普通模式", "en": "Simple mode"},
 "mode_advanced": {"zh-Hant": "進階模式", "zh-Hans": "进阶模式", "en": "Advanced mode"},
 "mode_hint": {"zh-Hant": "普通模式三步搞掂；進階模式有齊專業功能，隨時切換唔會唔見設定。",
               "zh-Hans": "普通模式三步搞定；进阶模式有齐专业功能，随时切换不会丢设定。",
               "en": "Simple mode: three steps. Advanced: all pro features. Switch anytime, nothing is lost."},
 "simple_step1": {"zh-Hant": "第 1 步：揀你嘅光碟或者影片", "zh-Hans": "第 1 步：选你的光盘或影片", "en": "Step 1: choose your disc or video"},
 "simple_step2": {"zh-Hant": "第 2 步：你想喺邊度睇？", "zh-Hans": "第 2 步：你想在哪里看？", "en": "Step 2: where will you watch it?"},
 "simple_step3": {"zh-Hant": "第 3 步：撳開始，等完成就得", "zh-Hans": "第 3 步：按开始，等完成就行", "en": "Step 3: press Start and wait"},
 "simple_disc": {"zh-Hant": "💿 揀光碟／資料夾", "zh-Hans": "💿 选光盘／文件夹", "en": "💿 Choose disc / folder"},
 "simple_file": {"zh-Hant": "🎬 揀影片檔", "zh-Hans": "🎬 选影片文件", "en": "🎬 Choose video file"},
 "simple_drop": {"zh-Hant": "（亦可以將檔案拖入視窗，或者貼上路徑）",
                 "zh-Hans": "（也可以把文件拖入窗口，或贴上路径）",
                 "en": "(or drag a file into the window, or paste a path)"},
 "simple_save": {"zh-Hant": "完成後會儲存去：", "zh-Hans": "完成后会保存到：", "en": "Saved to:"},
 "simple_auto": {"zh-Hant": "聲音同字幕會自動揀最好，唔使你煩。",
                 "zh-Hans": "声音和字幕会自动选最好，不用你烦。",
                 "en": "Audio and subtitles are chosen automatically."},
 "simple_done": {"zh-Hant": "完成喇！檔案已經儲存好。", "zh-Hans": "完成了！文件已经保存好。", "en": "Done! Your file is saved."},
 "simple_fail": {"zh-Hant": "今次轉唔到。請檢查光碟有冇花、係咪未加密，再試一次；或者切換進階模式睇詳細原因。",
                 "zh-Hans": "这次转不了。请检查光盘有没有划伤、是否未加密，再试一次；或切换进阶模式看详细原因。",
                 "en": "It did not convert this time. Check the disc for scratches and that it is unencrypted, then try again; or switch to Advanced mode for details."},
 "card_phone": {"zh-Hant": "📱 手機／電腦睇", "zh-Hans": "📱 手机／电脑看", "en": "📱 Phone / computer"},
 "card_tv": {"zh-Hant": "📺 電視大畫面", "zh-Hans": "📺 电视大画面", "en": "📺 TV big screen"},
 "card_whatsapp": {"zh-Hant": "💬 WhatsApp 傳畀朋友", "zh-Hans": "💬 WhatsApp 传给朋友", "en": "💬 WhatsApp to friends"},
 "card_archive": {"zh-Hant": "💾 收藏原版（最大檔案）", "zh-Hans": "💾 收藏原版（最大文件）", "en": "💾 Archive original (largest)"},
 "card_audio": {"zh-Hant": "🎵 只抽聲音", "zh-Hans": "🎵 只抽声音", "en": "🎵 Audio only"},
 "chapters": {"zh-Hant": "章節", "zh-Hans": "章节", "en": "chapters"},
 "preflight_title": {"zh-Hant": "轉換前睇一睇", "zh-Hans": "转换前看一看", "en": "Before you convert"},
 "preflight_simple": {"zh-Hant": "預計約 {size}，約 {minutes} 分鐘完成。聲音同字幕會自動揀好。",
                      "zh-Hans": "预计约 {size}，约 {minutes} 分钟完成。声音和字幕会自动选好。",
                      "en": "About {size}, roughly {minutes} min. Audio and subtitles are automatic."},
 "preflight_space_warn": {"zh-Hant": "⚠️ 儲存空間可能唔夠，請先清理或者揀另一個位置。",
                          "zh-Hans": "⚠️ 存储空间可能不够，请先清理或选另一个位置。",
                          "en": "⚠️ Storage may be too low. Free up space or choose another location."},
 "preflight_full": {"zh-Hant": "完整預檢報告", "zh-Hans": "完整预检报告", "en": "Full preflight report"},
 "history": {"zh-Hant": "最近轉換", "zh-Hans": "最近转换", "en": "Recent conversions"},
 "history_empty": {"zh-Hant": "未有轉換紀錄。", "zh-Hans": "还没有转换记录。", "en": "No conversions yet."},
 "rerun": {"zh-Hant": "重新轉換", "zh-Hans": "重新转换", "en": "Convert again"},
 "export_subs": {"zh-Hant": "字幕另存 SRT/VTT", "zh-Hans": "字幕另存 SRT/VTT", "en": "Save subtitles as SRT/VTT"},
 "auto_cover": {"zh-Hant": "自動封面圖", "zh-Hans": "自动封面图", "en": "Automatic cover art"},
 "done_open_folder": {"zh-Hant": "完成後自動開資料夾", "zh-Hans": "完成后自动开文件夹", "en": "Open folder when done"},
 "done_notify": {"zh-Hant": "完成通知", "zh-Hans": "完成通知", "en": "Completion notification"},
 "done_sound": {"zh-Hant": "完成音效", "zh-Hans": "完成音效", "en": "Completion sound"},
 "export_settings": {"zh-Hant": "匯出設定", "zh-Hans": "导出设定", "en": "Export settings"},
 "import_settings": {"zh-Hant": "匯入設定", "zh-Hans": "导入设定", "en": "Import settings"},
 "smart_name": {"zh-Hant": "智能檔名（光碟名＋日期＋用途）", "zh-Hans": "智能文件名（光盘名＋日期＋用途）", "en": "Smart filename (disc + date + use)"},
 "clip": {"zh-Hant": "只轉片段（可留空=全片）", "zh-Hans": "只转片段（可留空=全片）", "en": "Clip only (blank = whole video)"},
 "clip_start": {"zh-Hant": "開始時間（分:秒）", "zh-Hans": "开始时间（分:秒）", "en": "Start (min:sec)"},
 "clip_end": {"zh-Hant": "結束時間（分:秒）", "zh-Hans": "结束时间（分:秒）", "en": "End (min:sec)"},
 "merge": {"zh-Hant": "合併成一條影片", "zh-Hans": "合并成一条影片", "en": "Merge into one video"},
 "silence": {"zh-Hant": "靜音偵測", "zh-Hans": "静音侦测", "en": "Silence detection"},
 "remove_silence": {"zh-Hant": "自動剪走長靜音段", "zh-Hans": "自动剪走长静音段", "en": "Remove long silences"},
 "sub_style": {"zh-Hant": "燒入字幕樣式", "zh-Hans": "烧入字幕样式", "en": "Burned subtitle style"},
 "sub_offset": {"zh-Hant": "字幕時間偏移（秒）", "zh-Hans": "字幕时间偏移（秒）", "en": "Subtitle offset (seconds)"},
 "export_gif": {"zh-Hant": "匯出 GIF 動圖", "zh-Hans": "导出 GIF 动图", "en": "Export GIF"},
 "export_webp": {"zh-Hant": "匯出 WebP 動圖", "zh-Hans": "导出 WebP 动图", "en": "Export WebP"},
 "audio_tracks": {"zh-Hant": "音軌分軌匯出", "zh-Hans": "音轨分轨导出", "en": "Export each audio track"},
 "waveform": {"zh-Hant": "音訊波形圖", "zh-Hans": "音频波形图", "en": "Audio waveform image"},
 "disc_detected": {"zh-Hant": "偵測到光碟，撳開始？", "zh-Hans": "侦测到光盘，按开始？", "en": "Disc detected. Start converting?"},
 "disc_watch": {"zh-Hant": "自動偵測插入嘅光碟", "zh-Hans": "自动侦测插入的光盘", "en": "Auto-detect inserted discs"},
 "anim_estimate": {"zh-Hant": "預計動圖大小約 {size}", "zh-Hans": "预计动图大小约 {size}", "en": "Estimated animation size about {size}"},
 "merge_done": {"zh-Hant": "合併完成", "zh-Hans": "合并完成", "en": "Merge complete"},
 "silence_none": {"zh-Hant": "冇偵測到長靜音段。", "zh-Hans": "没有侦测到长静音段。", "en": "No long silences found."},
 "silence_found": {"zh-Hant": "偵測到 {count} 段靜音", "zh-Hans": "侦测到 {count} 段静音", "en": "{count} silence(s) found"},
 "a11y": {"zh-Hant": "無障礙", "zh-Hans": "无障碍", "en": "Accessibility"},
 "font_size": {"zh-Hant": "字體大小", "zh-Hans": "字体大小", "en": "Font size"},
 "font_standard": {"zh-Hant": "標準", "zh-Hans": "标准", "en": "Standard"},
 "font_large": {"zh-Hant": "大字", "zh-Hans": "大字", "en": "Large"},
 "font_extra": {"zh-Hant": "特大字", "zh-Hans": "特大字", "en": "Extra large"},
 "high_contrast": {"zh-Hant": "高對比", "zh-Hans": "高对比", "en": "High contrast"},
 "reduce_motion": {"zh-Hant": "減少動畫", "zh-Hans": "减少动画", "en": "Reduce motion"},
 "ad_demo": {"zh-Hant": "廣告示範位（未接真廣告）", "zh-Hans": "广告示范位（未接真广告）", "en": "Ad demo slot (no real ads)"},
 "ad_close": {"zh-Hant": "關閉廣告位", "zh-Hans": "关闭广告位", "en": "Hide ad slot"},
 "church_mode": {"zh-Hant": "教會模式（永不賣廣告）", "zh-Hans": "教会模式（永不卖广告）", "en": "Church mode (never ads)"},
 "paid_no_ads": {"zh-Hant": "付費版去廣告（示範開關）", "zh-Hans": "付费版去广告（示范开关）", "en": "Paid no-ads (demo toggle)"},
 "shortcuts": {"zh-Hant": "快捷鍵：Ctrl+Enter 開始、Esc 取消、Ctrl+M 切換模式、Ctrl+O 揀來源",
               "zh-Hans": "快捷键：Ctrl+Enter 开始、Esc 取消、Ctrl+M 切换模式、Ctrl+O 选来源",
               "en": "Shortcuts: Ctrl+Enter start, Esc cancel, Ctrl+M switch mode, Ctrl+O choose source"},
 "custom_preset": {"zh-Hant": "自訂預設", "zh-Hans": "自定义预设", "en": "Custom preset"},
 "save_preset": {"zh-Hant": "儲存目前設定做預設", "zh-Hans": "保存当前设定为预设", "en": "Save current as preset"},
 "share_preset": {"zh-Hant": "匯出預設分享檔", "zh-Hans": "导出预设分享文件", "en": "Export presets to share"},
 "verify_output": {"zh-Hant": "完成後自動驗證輸出（推薦）", "zh-Hans": "完成后自动验证输出（推荐）", "en": "Verify output when done (recommended)"},
 "diag_space": {"zh-Hant": "儲存空間唔夠：清理空間或者揀另一個輸出位置再試。",
                "zh-Hans": "存储空间不够：清理空间或选另一个输出位置再试。",
                "en": "Not enough storage: free up space or choose another output location."},
 "diag_permission": {"zh-Hant": "冇權限寫入：揀一個你有權限嘅資料夾（例如「影片」資料夾）。",
                     "zh-Hans": "没有写入权限：选一个你有权限的文件夹（例如“影片”文件夹）。",
                     "en": "No write permission: choose a folder you can write to (e.g. Videos)."},
 "diag_encrypted": {"zh-Hant": "讀唔到內容：可能係加密商業光碟。本程式只處理未加密、你有權轉換嘅光碟。",
                    "zh-Hans": "读不到内容：可能是加密商业光盘。本程式只处理未加密、你有权转换的光盘。",
                    "en": "Cannot read the disc: it may be an encrypted commercial disc. This app only handles unencrypted discs you have the right to convert."},
 "diag_scratched": {"zh-Hant": "碟面可能花咗：用軟布由中心向外抹乾淨再試，或者開花碟容錯。",
                    "zh-Hans": "盘面可能划伤：用软布由中心向外擦干净再试，或开划伤容错。",
                    "en": "The disc may be scratched: wipe from centre outward with a soft cloth and retry, or enable tolerant read."},
 "diag_codec": {"zh-Hant": "編碼器唔可用：已自動改用 CPU；如果仍然失敗，揀「一鍵通用 MP4」再試。",
                "zh-Hans": "编码器不可用：已自动改用 CPU；如果仍然失败，选“一键通用 MP4”再试。",
                "en": "Encoder unavailable: CPU fallback is automatic; if it still fails, try Universal MP4."},
 "diag_unknown": {"zh-Hant": "轉換失敗：匯出診斷報告（唔含影片內容）方便跟進。",
                  "zh-Hans": "转换失败：导出诊断报告（不含影片内容）方便跟进。",
                  "en": "Conversion failed: export a diagnostic report (no video content) for follow-up."},
 "eta_text": {"zh-Hant": "已完成 {pct}%，預計仲要約 {eta}", "zh-Hans": "已完成 {pct}%，预计还要约 {eta}", "en": "{pct}% done, about {eta} left"},
 "announce_ready": {"zh-Hant": "準備好：揀光碟，然後撳一鍵轉換。", "zh-Hans": "准备好：选光盘，然后按一键转换。", "en": "Ready: choose a disc, then press Convert."},
 "announce_running": {"zh-Hant": "轉換緊，請等候。可以撳 Esc 取消。", "zh-Hans": "转换中，请等候。可以按 Esc 取消。", "en": "Converting, please wait. Press Esc to cancel."},
 "announce_done": {"zh-Hant": "轉換完成，檔案已經儲存好。", "zh-Hans": "转换完成，文件已经保存好。", "en": "Conversion complete. Your file is saved."},
 "announce_failed": {"zh-Hant": "轉換未成功，畫面有簡單建議跟住做。", "zh-Hans": "转换未成功，画面有简单建议照着做。", "en": "Conversion did not succeed. Simple suggestions are shown on screen."},
 "preview": {"zh-Hant": "👀 預覽呢條片", "zh-Hans": "👀 预览这条片", "en": "👀 Preview this video"},
 "preview_hint": {"zh-Hant": "抽取約 15 秒片段用系統播放器播放，唔會轉成條片。",
                  "zh-Hans": "抽取约 15 秒片段用系统播放器播放，不会转整条片。",
                  "en": "Extracts a ~15s clip and plays it in your system player; nothing is converted yet."},
 "preview_frames": {"zh-Hant": "預覽畫面（幀序列）", "zh-Hans": "预览画面（帧序列）", "en": "Preview frames"},
 "preview_none": {"zh-Hant": "請先揀光碟或者影片，先至預覽到。",
                  "zh-Hans": "请先选光盘或影片，才可预览。",
                  "en": "Choose a disc or video first, then preview."},
 "preview_making": {"zh-Hant": "準備預覽片段中…", "zh-Hans": "准备预览片段中…", "en": "Preparing preview clip…"},
 "preview_ready": {"zh-Hant": "預覽片段已用系統播放器開啟：{path}",
                   "zh-Hans": "预览片段已用系统播放器打开：{path}",
                   "en": "Preview clip opened in your system player: {path}"},
 "preview_failed": {"zh-Hant": "預覽片段抽唔到，唔影響正式轉換，請直接撳一鍵轉換試下。",
                    "zh-Hans": "预览片段抽不到，不影响正式转换，请直接按一键转换试试。",
                    "en": "Could not extract a preview clip. Converting is unaffected; just press Convert."},
 "more_options": {"zh-Hant": "更多選擇（片段剪輯等）", "zh-Hans": "更多选择（片段剪辑等）", "en": "More options (clip trimming etc.)"},
 "tools_group": {"zh-Hant": "工具（合併／靜音／動圖／音軌）", "zh-Hans": "工具（合并／静音／动图／音轨）", "en": "Tools (merge / silence / animation / audio)"},
 "queue_pause": {"zh-Hant": "暫停佇列", "zh-Hans": "暂停队列", "en": "Pause queue"},
 "queue_resume": {"zh-Hant": "繼續佇列", "zh-Hans": "继续队列", "en": "Resume queue"},
 "queue_paused": {"zh-Hant": "佇列已暫停，撳「繼續佇列」先會再轉。",
                  "zh-Hans": "队列已暂停，按“继续队列”才会再转。",
                  "en": "Queue paused. Press Resume queue to continue."},
 "filename_preview": {"zh-Hant": "完成後檔名約係：{name}", "zh-Hans": "完成后文件名约是：{name}", "en": "Output filename will be about: {name}"},
 "filename_conflict": {"zh-Hant": "（已有同名檔案，會自動加序號，唔會覆寫）",
                       "zh-Hans": "（已有同名文件，会自动加序号，不会覆盖）",
                       "en": " (a file with this name exists; a number will be added, nothing overwritten)"},
 "drop_many": {"zh-Hant": "已加入 {count} 個來源去佇列。", "zh-Hans": "已加入 {count} 个来源到队列。", "en": "{count} source(s) added to the queue."},
 "upload_guide": {"zh-Hant": "📤 上載平台引導", "zh-Hans": "📤 上传平台引导", "en": "📤 Upload guide"},
 "share_family": {"zh-Hant": "💌 分享畀家人", "zh-Hans": "💌 分享给家人", "en": "💌 Share with family"},
 "upload_hint": {"zh-Hant": "程式唔會收集你嘅帳號密碼，亦唔會自動上載；撳掣會開瀏覽器去平台上載頁，由你本人登入同確認。",
                 "zh-Hans": "程式不会收集你的账号密码，也不会自动上传；按按钮会开浏览器去平台上传页，由你本人登录和确认。",
                 "en": "This app never collects your password and never uploads for you. The button opens the platform upload page in your browser; you sign in and confirm yourself."},
 "upload_copy": {"zh-Hant": "複製標題／說明／標籤", "zh-Hans": "复制标题／说明／标签", "en": "Copy title / description / tags"},
 "upload_open": {"zh-Hant": "開平台上載頁（瀏覽器）", "zh-Hans": "开平台上传页（浏览器）", "en": "Open upload page (browser)"},
 "upload_copied": {"zh-Hant": "已複製，貼去平台就得。", "zh-Hans": "已复制，贴到平台就行。", "en": "Copied. Paste it on the platform."},
 "upload_privacy": {"zh-Hant": "私隱建議：家庭影片預設不公開／私人；有小朋友出鏡要揀兒童內容標示；只上載自己有權分享嘅內容。",
                    "zh-Hans": "隐私建议：家庭影片默认不公开／私人；有小朋友出镜要选儿童内容标示；只上传自己有权分享的内容。",
                    "en": "Privacy: family videos default to unlisted/private; mark content made for kids when children appear; only upload content you have the right to share."},
 "ai_translate": {"zh-Hant": "🌐 字幕翻譯引導（進階）", "zh-Hans": "🌐 字幕翻译引导（进阶）", "en": "🌐 Subtitle translation guide (advanced)"},
 "ai_hint": {"zh-Hant": "可選功能，免費優先：先用本地 AI（Ollama／LM Studio 等，完全喺你部電腦運行、唔上傳、唔使 Key），其次免費額度雲端，付費只係可選並會明示收費。Key 只存呢部電腦；額度用完或連線失敗會自動保留原文字幕，唔會彈付費升級。冇 AI 都可以照常轉檔同匯出原文字幕。",
             "zh-Hans": "可选功能，免费优先：先用本地 AI（Ollama／LM Studio 等，完全在你电脑运行、不上传、不用 Key），其次免费额度云端，付费只是可选并会明示收费。Key 只存这部电脑；额度用完或连接失败会自动保留原文字幕，不会弹付费升级。没有 AI 也可照常转档和导出原文字幕。",
             "en": "Optional, free first: local AI first (Ollama / LM Studio etc., runs entirely on your computer, nothing uploaded, no key), then free-tier cloud; paid options are optional and clearly marked. Keys stay on this computer. If quota runs out or a connection fails, original subtitles are kept automatically - no paid-upgrade prompts. Converting and exporting original subtitles work without any AI."},
 "ai_slot": {"zh-Hant": "Key 槽位", "zh-Hans": "Key 槽位", "en": "Key slot"},
 "ai_provider": {"zh-Hant": "供應商", "zh-Hans": "供应商", "en": "Provider"},
 "ai_key": {"zh-Hant": "API Key（只存本機）", "zh-Hans": "API Key（只存本机）", "en": "API key (stored locally only)"},
 "ai_save_key": {"zh-Hant": "儲存 Key", "zh-Hans": "保存 Key", "en": "Save key"},
 "ai_delete_key": {"zh-Hant": "刪除 Key", "zh-Hans": "删除 Key", "en": "Delete key"},
 "ai_test": {"zh-Hant": "測試連線", "zh-Hans": "测试连接", "en": "Test connection"},
 "ai_signup": {"zh-Hant": "申請步驟", "zh-Hans": "申请步骤", "en": "Sign-up steps"},
 "ai_no_key": {"zh-Hant": "未有可用 Key：已匯出原文字幕，冇做翻譯。想翻譯請先喺進階模式申請同輸入自己嘅 Key。",
               "zh-Hans": "没有可用 Key：已导出原文字幕，没有翻译。想翻译请先在进阶模式申请和输入自己的 Key。",
               "en": "No usable key: exported the original subtitles without translation. Add your own key in Advanced mode to translate."},
 "ai_pick_srt": {"zh-Hant": "揀 SRT 字幕檔翻譯", "zh-Hans": "选 SRT 字幕文件翻译", "en": "Choose an SRT file to translate"},
 "ai_target": {"zh-Hant": "譯做", "zh-Hans": "译为", "en": "Translate to"},
 "ai_free_first": {"zh-Hant": "★ 免費優先次序：本地 AI（唔上傳）→ 免費額度雲端 → 付費可選", "zh-Hans": "★ 免费优先次序：本地 AI（不上传）→ 免费额度云端 → 付费可选", "en": "★ Free first: local AI (nothing uploaded) → free-tier cloud → paid optional"},
 "ai_tier_local": {"zh-Hant": "本地免費・唔上傳", "zh-Hans": "本地免费・不上传", "en": "Local free, nothing uploaded"},
 "ai_tier_free": {"zh-Hant": "雲端免費額度", "zh-Hans": "云端免费额度", "en": "Cloud free tier"},
 "ai_tier_paid": {"zh-Hant": "付費可選（明示收費）", "zh-Hans": "付费可选（明示收费）", "en": "Paid optional (charges shown)"},
 "ai_tier_custom": {"zh-Hant": "自訂伺服器", "zh-Hans": "自订服务器", "en": "Custom server"},
 "ai_local_no_key": {"zh-Hant": "本地 AI 唔使 Key：安裝好、開咗本機伺服器就撳「測試連線」。", "zh-Hans": "本地 AI 不用 Key：安装好、开了本机服务器就按「测试连接」。", "en": "Local AI needs no key: install it, start its local server, then press Test connection."},
 "ai_degraded_original": {"zh-Hant": "已自動保留原文字幕，唔會彈付費升級；可以改用本地免費 AI 再試。", "zh-Hans": "已自动保留原文字幕，不会弹付费升级；可以改用本地免费 AI 再试。", "en": "Original subtitles kept automatically, with no paid-upgrade prompt. You can retry with free local AI."},
 "collection": {"zh-Hant": "📚 我的收藏", "zh-Hans": "📚 我的收藏", "en": "📚 My collection"},
 "collection_empty": {"zh-Hant": "收藏目錄仲係空嘅：轉換完成後會自動加入。", "zh-Hans": "收藏目录还是空的：转换完成后会自动加入。", "en": "Your collection is empty. Finished conversions are added automatically."},
 "collection_search": {"zh-Hant": "搜尋標題／標籤", "zh-Hans": "搜索标题／标签", "en": "Search title / tags"},
 "collection_export": {"zh-Hant": "匯出收藏清單", "zh-Hans": "导出收藏清单", "en": "Export collection list"},
 "collection_tags": {"zh-Hant": "標籤（逗號分隔）", "zh-Hans": "标签（逗号分隔）", "en": "Tags (comma separated)"},
 "chapter_menu": {"zh-Hant": "📑 章節選單匯出", "zh-Hans": "📑 章节选单导出", "en": "📑 Export chapter menu"},
 "chapter_menu_hint": {"zh-Hant": "匯出章節清單連縮圖做一頁，方便家人揀段睇（可列印）。", "zh-Hans": "导出章节清单连缩略图做一页，方便家人选段看（可打印）。", "en": "Export chapters with thumbnails as one page so family can pick a part (print-friendly)."},
 "wizard": {"zh-Hant": "🧭 首次使用引導", "zh-Hans": "🧭 首次使用引导", "en": "🧭 First-time setup guide"},
 "wizard_welcome": {"zh-Hant": "歡迎使用 DiscToVideo！我會一次問一條問題，幫你設定好。隨時可以跳過。", "zh-Hans": "欢迎使用 DiscToVideo！我会一次问一条问题，帮你设置好。随时可以跳过。", "en": "Welcome to DiscToVideo! I will ask one question at a time to set things up. You can skip anytime."},
 "wizard_q_mode": {"zh-Hant": "你想用邊種模式？", "zh-Hans": "你想用哪种模式？", "en": "Which mode would you like?"},
 "wizard_mode_normal": {"zh-Hant": "😊 普通模式（推薦）：大字大掣，三步搞掂", "zh-Hans": "😊 普通模式（推荐）：大字大按钮，三步搞定", "en": "😊 Simple mode (recommended): big text, three steps"},
 "wizard_mode_advanced": {"zh-Hant": "🔧 進階模式：全部專業功能", "zh-Hans": "🔧 进阶模式：全部专业功能", "en": "🔧 Advanced mode: all professional features"},
 "wizard_q_lang": {"zh-Hant": "你想用邊種語言？", "zh-Hans": "你想用哪种语言？", "en": "Which language would you like?"},
 "wizard_q_font": {"zh-Hant": "字體要幾大？", "zh-Hans": "字体要多大？", "en": "How large should the text be?"},
 "wizard_font_standard": {"zh-Hant": "標準字體", "zh-Hans": "标准字体", "en": "Standard text"},
 "wizard_font_large": {"zh-Hant": "大字（推薦）", "zh-Hans": "大字（推荐）", "en": "Large text (recommended)"},
 "wizard_font_extra": {"zh-Hant": "特大字", "zh-Hans": "特大字", "en": "Extra-large text"},
 "wizard_q_output": {"zh-Hant": "轉好嘅影片儲存去邊度？", "zh-Hans": "转好的影片保存到哪里？", "en": "Where should finished videos be saved?"},
 "wizard_output_default": {"zh-Hant": "📁 用預設位置（影片資料夾）", "zh-Hans": "📁 用预设位置（影片文件夹）", "en": "📁 Use the default place (Videos folder)"},
 "wizard_output_pick": {"zh-Hant": "🗂 我自己揀位置", "zh-Hans": "🗂 我自己选位置", "en": "🗂 Let me choose a place"},
 "wizard_q_ai": {"zh-Hant": "要唔要字幕翻譯 AI？（可選，之後先設定都得）", "zh-Hans": "要不要字幕翻译 AI？（可选，之后再设置也可以）", "en": "Would you like subtitle-translation AI? (optional, can set up later)"},
 "wizard_ai_yes": {"zh-Hant": "好，之後引導我申請（自帶 Key，只存本機）", "zh-Hans": "好，之后引导我申请（自带 Key，只存本机）", "en": "Yes, guide me later (own key, stored locally only)"},
 "wizard_ai_no": {"zh-Hant": "唔使住，跳過", "zh-Hans": "不用了，跳过", "en": "Not now, skip"},
 "wizard_skip": {"zh-Hant": "跳過全部，用預設", "zh-Hans": "跳过全部，用预设", "en": "Skip all, use defaults"},
 "wizard_next": {"zh-Hant": "下一步 ▶", "zh-Hans": "下一步 ▶", "en": "Next ▶"},
 "wizard_back": {"zh-Hant": "◀ 上一步", "zh-Hans": "◀ 上一步", "en": "◀ Back"},
 "wizard_done": {"zh-Hant": "🎉 設定完成！放入光碟，撳開始就得。", "zh-Hans": "🎉 设置完成！放入光盘，按开始就可以。", "en": "🎉 All set! Insert a disc and press Start."},
 "wizard_progress": {"zh-Hant": "第 {n} 步，共 {total} 步", "zh-Hans": "第 {n} 步，共 {total} 步", "en": "Step {n} of {total}"},
 "collection_wall": {"zh-Hant": "🖼 封面牆", "zh-Hans": "🖼 封面墙", "en": "🖼 Cover wall"},
 "collection_list": {"zh-Hant": "📋 清單", "zh-Hans": "📋 清单", "en": "📋 List"},
 "collection_year": {"zh-Hant": "年份", "zh-Hans": "年份", "en": "Year"},
 "collection_tag_filter": {"zh-Hant": "標籤篩選", "zh-Hans": "标签筛选", "en": "Tag filter"},
 "collection_all": {"zh-Hant": "全部", "zh-Hans": "全部", "en": "All"},
 "collection_duplicates": {"zh-Hant": "⚠ 可能重複收藏 {count} 組", "zh-Hans": "⚠ 可能重复收藏 {count} 组", "en": "⚠ {count} possible duplicate group(s)"},
 "collection_no_duplicates": {"zh-Hant": "✓ 冇重複收藏", "zh-Hans": "✓ 没有重复收藏", "en": "✓ No duplicate entries"},
 "collection_backup": {"zh-Hant": "💾 備份目錄", "zh-Hans": "💾 备份目录", "en": "💾 Back up catalogue"},
 "collection_restore": {"zh-Hant": "♻ 還原目錄", "zh-Hans": "♻ 还原目录", "en": "♻ Restore catalogue"},
 "collection_count": {"zh-Hant": "共 {count} 項收藏", "zh-Hans": "共 {count} 项收藏", "en": "{count} item(s) in collection"},
 "quality_report": {"zh-Hant": "✅ 品質報告", "zh-Hans": "✅ 质量报告", "en": "✅ Quality report"},
 "quality_simple_ok": {"zh-Hant": "✓ 影片流暢（{fps} 格/秒）、聲音畫面同步、檔案 {size}，驗證通過。", "zh-Hans": "✓ 影片流畅（{fps} 帧/秒）、声音画面同步、文件 {size}，验证通过。", "en": "✓ Smooth video ({fps} fps), audio and picture in sync, file {size}, verification passed."},
 "quality_simple_warn": {"zh-Hant": "⚠ 品質報告有事項要留意，請睇詳細報告。", "zh-Hans": "⚠ 质量报告有事项要注意，请看详细报告。", "en": "⚠ The quality report has items to check. Please see the detailed report."},
 "quality_export": {"zh-Hant": "匯出報告", "zh-Hans": "导出报告", "en": "Export report"},
 "quality_none": {"zh-Hant": "未有完成嘅影片可以檢查。先轉換一隻碟，或者喺進階模式揀檔案。", "zh-Hans": "还没有完成的影片可以检查。先转换一张碟，或者在进阶模式选文件。", "en": "No finished video to check yet. Convert a disc first, or pick a file in Advanced mode."},

}
PRESET_NAMES = {
 "universal": {"zh-Hant": "一鍵通用 MP4（推薦）", "zh-Hans": "一键通用 MP4（推荐）", "en": "Universal MP4 (recommended)"},
 "archive": {"zh-Hant": "收藏原汁原味 MKV", "zh-Hans": "收藏原汁原味 MKV", "en": "Archive MKV (lossless copy)"},
 "hevc": {"zh-Hant": "高畫質細檔案 MP4", "zh-Hans": "高画质小文件 MP4", "en": "HEVC MP4 (smaller file)"},
 "av1": {"zh-Hant": "最新細檔案 MKV", "zh-Hans": "最新小文件 MKV", "en": "AV1 MKV (smallest)"},
 "compatible": {"zh-Hant": "舊裝置相容 MP4", "zh-Hans": "旧设备兼容 MP4", "en": "Compatible MP4 (old devices)"},
 "iphone": {"zh-Hant": "iPhone / iPad MP4", "zh-Hans": "iPhone / iPad MP4", "en": "iPhone / iPad MP4"},
 "android": {"zh-Hant": "Android 手機 MP4", "zh-Hans": "Android 手机 MP4", "en": "Android MP4"},
 "tv": {"zh-Hant": "電視大畫面 MP4", "zh-Hans": "电视大画面 MP4", "en": "TV MP4"},
 "whatsapp": {"zh-Hant": "WhatsApp 分享 MP4", "zh-Hans": "WhatsApp 分享 MP4", "en": "WhatsApp MP4"},
 "youtube": {"zh-Hant": "YouTube 上載 MP4", "zh-Hans": "YouTube 上传 MP4", "en": "YouTube upload MP4"},
 "audio": {"zh-Hant": "只抽聲音 MP3", "zh-Hans": "只抽声音 MP3", "en": "Audio only MP3"},
}
def tr(key: str, lang: str = "zh-Hant") -> str:
    entry = STRINGS.get(key, {})
    return entry.get(lang) or entry.get("zh-Hant") or key


# ---------------------------------------------------------------- 雙模式
MODES = ("normal", "advanced")
# 普通模式用途卡：唔顯示編碼術語，一撳揀用途
SIMPLE_CARDS = [("universal", "card_phone"), ("tv", "card_tv"),
                ("whatsapp", "card_whatsapp"), ("archive", "card_archive"),
                ("audio", "card_audio")]

def normalize_mode(value) -> str:
    """任何輸入都歸一成 normal/advanced；唔識嘅一律普通模式（最易用）。"""
    return value if value in MODES else "normal"

def apply_simple_defaults(jobs) -> None:
    """普通模式：音軌字幕全部保留、字幕自動、唔使用戶煩。"""
    for job in jobs:
        job.selected_audio = {t["index"] for t in job.audio_tracks()}
        job.selected_subs = {t["index"] for t in job.subtitle_tracks()}
        job.subtitle_mode = "auto"

def mode_snapshot(mode, source, preset, output, queue_len) -> dict:
    """切換模式前後狀態快照，證明來源/預設/佇列唔會唔見。"""
    return {"mode": normalize_mode(mode), "source": source,
            "preset": preset, "output": output, "queue_len": queue_len}

def parse_dropped_paths(data: str) -> list[str]:
    """解析拖放路徑（支援 {含空格路徑} 格式），回傳路徑清單。"""
    paths, i, data = [], 0, (data or "").strip()
    while i < len(data):
        if data[i] == "{":
            j = data.find("}", i)
            if j < 0:
                break
            paths.append(data[i + 1:j]); i = j + 1
        elif data[i].isspace():
            i += 1
        else:
            j = i
            while j < len(data) and not data[j].isspace():
                j += 1
            paths.append(data[i:j]); i = j
    return [p for p in paths if p]


# ---------------------------------------------------------------- 工具尋找
def _candidate_dirs() -> list[Path]:
    dirs = []
    if getattr(sys, "frozen", False):            # PyInstaller 打包後
        dirs.append(Path(sys.executable).resolve().parent)
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            dirs.append(Path(meipass))
    here = Path(__file__).resolve().parent
    dirs += [here, here / "tools", here / "bundled-tools",
             here / "packaging" / "bundled-tools",
             Path.cwd(), Path.cwd() / "tools"]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        dirs += [exe_dir / "tools", exe_dir / "bundled-tools"]
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            dirs += [Path(meipass) / "tools", Path(meipass) / "bundled-tools"]
    if platform.system() == "Darwin":
        dirs += [Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    if platform.system() == "Windows":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("LOCALAPPDATA", "")):
            if base:
                dirs += [Path(base) / "ffmpeg" / "bin", Path(base) / "FFmpeg" / "bin"]
    return dirs

def find_tool(name: str) -> str | None:
    env = os.environ.get(f"DISC2VIDEO_{name.upper()}")
    if env and Path(env).exists():
        return env
    exe = name + (".exe" if platform.system() == "Windows" else "")
    for d in _candidate_dirs():
        p = d / exe
        if p.exists():
            return str(p)
    return shutil.which(name)

CONFIG_DIR = Path.home() / ".disc2video"
CONFIG_FILE = CONFIG_DIR / "config.json"

def load_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}

def save_config(data: dict) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                               encoding="utf-8")
    except Exception:
        pass

def ad_slot_visible(cfg: dict | None = None) -> bool:
    """免費版廣告示範位可見性。教會模式永不賣廣告；付費去廣告、
    用戶關閉、長者特大字/高對比/減少動畫（專注/SEN 友善）自動隱藏。
    只係示範位架構：唔載入任何廣告、唔填發布商編號、唔追蹤。"""
    cfg = cfg or {}
    if cfg.get("church_mode") or cfg.get("paid_no_ads") or cfg.get("ad_closed"):
        return False
    if cfg.get("high_contrast") or cfg.get("reduce_motion"):
        return False
    if normalize_font_scale(cfg.get("font_scale"), cfg.get("mode")) == "extra":
        return False
    return True

FFMPEG = find_tool("ffmpeg") or (
    str(CONFIG_DIR / "tools" / ("ffmpeg.exe" if platform.system() == "Windows" else "ffmpeg"))
    if (CONFIG_DIR / "tools" / ("ffmpeg.exe" if platform.system() == "Windows" else "ffmpeg")).exists() else None)
FFPROBE = find_tool("ffprobe") or (
    str(CONFIG_DIR / "tools" / ("ffprobe.exe" if platform.system() == "Windows" else "ffprobe"))
    if (CONFIG_DIR / "tools" / ("ffprobe.exe" if platform.system() == "Windows" else "ffprobe")).exists() else None)

FFMPEG_DOWNLOADS = {
    # (系統, 架構) -> [(網址, 壓縮格式)]；來源為 ffmpeg.org 連結嘅社群建置
    ("Windows", "AMD64"): [("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip", "zip")],
    ("Windows", "x86_64"): [("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip", "zip")],
    # evermeet.cx 已回 HTTP 410 Gone，改用 Martin Riedl 靜態建置（同打包腳本一致）
    ("Darwin", "arm64"): [("https://ffmpeg.martin-riedl.de/download/macos/arm64/1789931890_9.0.2/ffmpeg.zip", "zip"),
                          ("https://ffmpeg.martin-riedl.de/download/macos/arm64/1789931890_9.0.2/ffprobe.zip", "zip")],
    ("Darwin", "x86_64"): [("https://ffmpeg.martin-riedl.de/download/macos/amd64/1789931006_9.0.2/ffmpeg.zip", "zip"),
                           ("https://ffmpeg.martin-riedl.de/download/macos/amd64/1789931006_9.0.2/ffprobe.zip", "zip")],
    ("Linux", "x86_64"): [("https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz", "tar.xz")],
    ("Linux", "aarch64"): [("https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-arm64-static.tar.xz", "tar.xz")],
}

def setup_ffmpeg(progress=None) -> tuple[str, str]:
    """首次使用自動下載 FFmpeg 引擎到使用者資料夾，唔使使用者自己搵。
    只經 HTTPS 下載，只抽出 ffmpeg/ffprobe 兩個檔，防路徑穿越。"""
    import io, tarfile, urllib.request, zipfile
    key = (platform.system(), platform.machine())
    downloads = FFMPEG_DOWNLOADS.get(key)
    if not downloads:
        raise RuntimeError(f"呢個平台（{key[0]} {key[1]}）未支援自動安裝，"
                           "請跟 README 手動安裝 FFmpeg。")
    dest = CONFIG_DIR / "tools"
    dest.mkdir(parents=True, exist_ok=True)
    wanted = {"ffmpeg", "ffprobe", "ffmpeg.exe", "ffprobe.exe"}
    for url, kind in downloads:
        if progress:
            progress(f"下載緊轉換引擎…（{url.split('/')[2]}）")
        req = urllib.request.Request(url, headers={"User-Agent": "DiscToVideo"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = resp.read()
        if kind == "zip":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for info in z.infolist():
                    name = Path(info.filename).name
                    if name in wanted and not info.is_dir():
                        (dest / name).write_bytes(z.read(info))
        else:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as t:
                for member in t.getmembers():
                    name = Path(member.name).name
                    if name in wanted and member.isfile():
                        f = t.extractfile(member)
                        if f:
                            (dest / name).write_bytes(f.read())
    exe = ".exe" if platform.system() == "Windows" else ""
    ffmpeg, ffprobe = dest / f"ffmpeg{exe}", dest / f"ffprobe{exe}"
    if not ffmpeg.exists() or not ffprobe.exists():
        raise RuntimeError("引擎下載完成但搵唔到 ffmpeg/ffprobe，請手動安裝。")
    for f in (ffmpeg, ffprobe):
        f.chmod(0o755)
    r = subprocess.run([str(ffmpeg), "-version"], capture_output=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError("引擎安裝後無法執行，請手動安裝 FFmpeg。")
    global FFMPEG, FFPROBE, _encoder_cache
    FFMPEG, FFPROBE, _encoder_cache = str(ffmpeg), str(ffprobe), None
    return str(ffmpeg), str(ffprobe)

_encoder_cache: set[str] | None = None
def available_encoders() -> set[str]:
    global _encoder_cache
    if _encoder_cache is None:
        _encoder_cache = set()
        if FFMPEG:
            try:
                out = subprocess.run([FFMPEG, "-hide_banner", "-encoders"],
                                     capture_output=True, text=True, timeout=30).stdout
                for line in out.splitlines():
                    parts = line.split()
                    if len(parts) >= 2 and len(parts[0]) == 6:
                        _encoder_cache.add(parts[1])
            except Exception:
                pass
    return _encoder_cache

def pick_encoder(*names: str) -> str | None:
    enc = available_encoders()
    for n in names:
        if n in enc:
            return n
    return None

def require_ffmpeg() -> None:
    if not FFMPEG or not FFPROBE:
        raise RuntimeError(
            "搵唔到 FFmpeg 引擎。請將 ffmpeg 同 ffprobe 放喺程式旁邊嘅 tools 資料夾，"
            "或者跟 README 安裝一次，之後就唔使再理。")

# ---------------------------------------------------------------- 資料結構
@dataclass
class Job:
    label: str                       # 顯示名 / 輸出檔名主體
    inputs: list[Path]               # 一個標題可由多個 VOB 組成
    source_type: str = "檔案"        # DVD / VCD / Blu-ray / 檔案
    duration: float = 0.0            # 秒
    streams: list[dict] = field(default_factory=list)
    size: int = 0                    # 來源總 bytes
    selected_audio: set[int] | None = None   # stream index；None=全部（預設）
    selected_subs: set[int] | None = None    # stream index；None=全部（預設）
    subtitle_mode: str = "auto"  # auto=MP4燒入圖像字幕/MKV保留可選；keep/burn/none
    chapters: list[dict] = field(default_factory=list)
    start: float = 0.0           # 片段起點（秒），0=由頭
    end: float = 0.0             # 片段終點（秒），0=到尾
    is_main: bool = False        # 主片自動識別（最長標題）
    ocr_srt: Path | None = None  # OCR 產生嘅文字字幕檔（內部用）
    source_label: str = ""       # 光碟標籤/資料夾名（智能檔名用）
    burn_srt: Path | None = None  # 燒入用文字字幕檔（內部用）
    extra_subs: list = field(default_factory=list)  # 偏移後字幕檔（內部用）

    @property
    def effective_duration(self) -> float:
        if self.end > self.start:
            return self.end - self.start
        return max(self.duration - self.start, 0.0)

    def audio_tracks(self) -> list[dict]:
        return [x for x in self.streams if x.get("codec_type") == "audio"]

    def subtitle_tracks(self) -> list[dict]:
        return [x for x in self.streams if x.get("codec_type") == "subtitle"]

    def chosen_audio(self) -> list[dict]:
        t = self.audio_tracks()
        return t if self.selected_audio is None else [x for x in t if x["index"] in self.selected_audio]

    def chosen_subs(self) -> list[dict]:
        if self.subtitle_mode == "none":
            return []
        t = self.subtitle_tracks()
        return t if self.selected_subs is None else [x for x in t if x["index"] in self.selected_subs]

    @property
    def summary(self) -> str:
        v = [s for s in self.streams if s.get("codec_type") == "video"]
        a = [s for s in self.streams if s.get("codec_type") == "audio"]
        s_ = [s for s in self.streams if s.get("codec_type") == "subtitle"]
        bits = [self.source_type] + (["★主片"] if self.is_main else [])
        if self.duration:
            bits.append(fmt_duration(self.duration))
        if v:
            bits.append(f"{v[0].get('width','?')}×{v[0].get('height','?')} {v[0].get('codec_name','')}")
        if a:
            langs = ",".join(sorted({(x.get('tags') or {}).get('language', '?') for x in a}))
            bits.append(f"{len(a)} 條音軌({langs})")
        if s_:
            bits.append(f"{len(s_)} 條字幕")
        if self.chapters:
            bits.append(f"{len(self.chapters)} 章節")
        return " · ".join(bits)

LANG_NAMES = {"yue": "廣東話", "chi": "中文", "zho": "中文", "eng": "英文",
              "jpn": "日文", "kor": "韓文", "cmn": "普通話", "und": "未標示"}

def track_label(stream: dict, pos: int) -> str:
    tags = stream.get("tags") or {}
    lang = LANG_NAMES.get(tags.get("language", ""), tags.get("language") or "未標示")
    title = tags.get("title") or ""
    extra = ""
    if stream.get("codec_type") == "audio":
        ch = stream.get("channels")
        extra = f"，{ch} 聲道" if ch else ""
        if stream.get("disposition", {}).get("default"):
            extra += "，預設"
    kind = "音軌" if stream.get("codec_type") == "audio" else "字幕"
    return f"{kind} {pos}：{lang}{('「'+title+'」') if title else ''}（{stream.get('codec_name','?')}{extra}）"

def fmt_duration(sec: float) -> str:
    sec = int(round(sec))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

def fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n:.1f} GB"

def sanitize(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    return name[:80] or "影片"

# ---------------------------------------------------------------- 探測
def probe_file(path: Path) -> dict:
    require_ffmpeg()
    cmd = [FFPROBE, "-v", "quiet", "-print_format", "json",
           "-show_format", "-show_streams", "-show_chapters", str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or not r.stdout.strip():
        return {}
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return {}

def enrich(job: Job) -> Job:
    """補上時長、串流、大小。VOB 群組逐個計時長再相加。"""
    job.size = sum(p.stat().st_size for p in job.inputs if p.exists())
    total = 0.0
    for i, p in enumerate(job.inputs):
        info = probe_file(p)
        dur = float((info.get("format") or {}).get("duration") or 0)
        total += dur
        if i == 0:
            job.streams = info.get("streams") or []
            job.chapters = info.get("chapters") or []
    job.duration = total
    return job

# ---------------------------------------------------------------- 來源偵測
def _find_child_dir(root: Path, name: str) -> Path | None:
    if root.name.upper() == name:
        return root
    for p in root.iterdir() if root.is_dir() else []:
        if p.is_dir() and p.name.upper() == name:
            return p
    return None

def discover(source: Path) -> list[Job]:
    """自動判斷光碟類型，回傳要轉換嘅標題清單。"""
    source = source.expanduser()
    if not source.exists():
        raise FileNotFoundError(f"搵唔到來源：{source}")
    disc_label = sanitize(source.name or source.anchor.strip("\\/") or "光碟")

    if source.is_file():
        if source.suffix.lower() == ".iso":
            return [enrich(Job(disc_label, [source], "光碟映像 ISO"))]
        if source.suffix.lower() in VIDEO_EXTS:
            return [enrich(Job(sanitize(source.stem), [source], "檔案"))]
        raise ValueError(f"唔支援嘅檔案類型：{source.suffix}")

    jobs: list[Job] = []

    # DVD: VIDEO_TS / VTS_xx_y.VOB（_0 係選單，跳過；同一 xx 串連成一條片）
    video_ts = _find_child_dir(source, "VIDEO_TS")
    if video_ts:
        groups: dict[str, list[Path]] = {}
        for p in sorted(video_ts.iterdir()):
            m = re.match(r"VTS_(\d{2})_([1-9])\.VOB$", p.name, re.I)
            if m:
                groups.setdefault(m.group(1), []).append(p)
        # 主片通常最長；短嘅花絮都保留，唔會擅自掉棄
        for idx, (vts, files) in enumerate(sorted(groups.items()), 1):
            files.sort(key=lambda p: p.name.upper())
            jobs.append(enrich(Job(f"{disc_label}_標題{idx:02d}", files, "DVD")))
        if jobs:
            return _mark_main(jobs)

    # VCD / SVCD: MPEGAV / AVSEQxx.DAT
    mpegav = _find_child_dir(source, "MPEGAV") or _find_child_dir(source, "MPEG2")
    if mpegav:
        for p in sorted(mpegav.iterdir()):
            if p.suffix.lower() in {".dat", ".mpg", ".mpeg"}:
                jobs.append(enrich(Job(f"{disc_label}_{sanitize(p.stem)}", [p], "VCD")))
        if jobs:
            return _mark_main(jobs)

    # Blu-ray: BDMV/STREAM/*.m2ts（未加密；主片通常係最大嗰個）
    bdmv = _find_child_dir(source, "BDMV")
    if bdmv:
        stream = _find_child_dir(bdmv, "STREAM")
        if stream:
            clips = [p for p in sorted(stream.iterdir())
                     if p.suffix.lower() == ".m2ts" and p.stat().st_size > 10 * 1024 * 1024]
            clips.sort(key=lambda p: p.stat().st_size, reverse=True)
            for idx, p in enumerate(clips, 1):
                label = f"{disc_label}_主影片" if idx == 1 else f"{disc_label}_片段{idx:02d}"
                jobs.append(enrich(Job(label, [p], "Blu-ray")))
            if jobs:
                return _mark_main(jobs)

    # 一般資料夾：入面所有影片檔
    for p in sorted(source.rglob("*")):
        if p.is_file() and p.suffix.lower() in VIDEO_EXTS:
            jobs.append(enrich(Job(sanitize(p.stem), [p], "檔案")))
    if not jobs:
        raise ValueError("呢個位置搵唔到影片。請確認光碟已放入並讀取到，"
                         "或者揀 VIDEO_TS / MPEGAV / BDMV 資料夾。")
    return _mark_main(jobs)

def _mark_main(jobs: list[Job]) -> list[Job]:
    """主片自動識別：最長標題標記為主片。"""
    if jobs:
        max(jobs, key=lambda j: j.duration).is_main = True
        for j in jobs:
            if not j.source_label:
                j.source_label = re.sub(r"_(標題|片段)\d+$|_主影片$", "", j.label)
    return jobs

def chapter_lines(job: Job) -> list[str]:
    out = []
    for i, ch in enumerate(job.chapters, 1):
        title = (ch.get("tags") or {}).get("title") or f"第{i:02d}章"
        out.append(f"章節 {i:02d} {fmt_duration(float(ch.get('start_time') or 0))} {title}")
    return out

def extract_thumbnail(job: Job, out_path: Path, at: float | None = None) -> Path | None:
    """抽一幀做標題縮圖預覽；失敗回傳 None（唔假裝成功）。"""
    if not FFMPEG or not job.inputs:
        return None
    seek = at if at is not None else max(job.duration * 0.1, 0)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([FFMPEG, "-hide_banner", "-y", "-ss", str(seek),
                        "-i", str(job.inputs[0]), "-frames:v", "1",
                        "-vf", "scale=320:-2", str(out_path)],
                       capture_output=True, timeout=120)
    return out_path if r.returncode == 0 and out_path.exists() and out_path.stat().st_size else None

# ---------------------------------------------------------------- v2.5 版面/預覽/缺口功能
LAYOUT = {
    "window": "880x920", "minsize": (700, 600),
    "outer_padding": 28,          # 視窗邊距：呼吸空間
    "section_gap": 20,            # 分區之間留白
    "row_gap": 8,
    "card_padding": 14,           # 用途大卡內距
    "card_gap": 6,
    "button_padding": 18,
    "step_font": 17,
    "wrap": 760,
}

def layout_metrics(mode: str = "normal") -> dict:
    """版面間距（可測）：普通模式更寬鬆，進階模式較密但仍有留白。"""
    m = dict(LAYOUT)
    if normalize_mode(mode) == "advanced":
        m.update({"outer_padding": 22, "section_gap": 14, "row_gap": 6,
                  "card_padding": 10, "button_padding": 14})
    return m

def preview_start(job: Job, seconds: float = 15.0) -> float:
    """預覽起點：由 10% 處開始，避開片頭黑畫面/選單，唔過尾。"""
    dur = job.effective_duration or job.duration or 0.0
    if dur <= seconds:
        return float(job.start or 0.0)
    return float(job.start or 0.0) + min(max(dur * 0.1, 0.0), dur - seconds)

def make_preview_clip(job: Job, out_path: Path, seconds: float = 15.0) -> Path | None:
    """抽取短預覽片段（低解像快速編碼，含第一條音軌）。
    誠實標示：呢個係預覽片段，唔係正式轉換輸出。失敗回傳 None。"""
    if not FFMPEG or not job.inputs:
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    start = preview_start(job, seconds)
    cmd = [FFMPEG, "-hide_banner", "-y", "-ss", f"{start:.3f}"]
    for inp in job.inputs:
        cmd += ["-i", str(inp)]
    cmd += ["-t", f"{seconds:.3f}", "-map", "0:v:0"]
    if job.audio_tracks():
        cmd += ["-map", "0:a:0"]
    cmd += ["-vf", "scale='min(640,iw)':-2", "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p"]
    if job.audio_tracks():
        cmd += ["-c:a", "aac", "-ac", "2"]
    cmd += ["-movflags", "+faststart", str(out_path)]
    r = subprocess.run(cmd, capture_output=True, timeout=300)
    return out_path if r.returncode == 0 and out_path.exists() and out_path.stat().st_size else None

def preview_frames(job: Job, out_dir: Path, count: int = 6) -> list[Path]:
    """幀序列預覽：均勻抽 count 幀 jpg（無播放器時嘅後備預覽）。"""
    frames = []
    dur = job.effective_duration or job.duration or 0.0
    for i in range(max(count, 1)):
        at = (job.start or 0.0) + (dur * (i + 0.5) / max(count, 1) if dur else 0)
        f = extract_thumbnail(job, out_dir / f"preview_{i+1:02d}.jpg", at=at)
        if f:
            frames.append(f)
    return frames

def open_with_system_player(path: Path) -> bool:
    """用系統預設播放器開啟檔案；成功啟動回傳 True，唔保證播放器支援。"""
    try:
        if platform.system() == "Darwin":
            subprocess.Popen(["open", str(path)])
        elif platform.system() == "Windows":
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except Exception:
        return False

def queue_pause_state(items, paused: bool) -> dict:
    """佇列暫停/繼續狀態摘要（可測）；暫停唔會改任何項目狀態。"""
    return {"paused": bool(paused), "total": len(items),
            "pending": sum(1 for i in items if i.status != "done"),
            "done": sum(1 for i in items if i.status == "done")}

def filename_preview(job: Job, preset: str, out_dir: Path,
                     template: str = "{title}_{date}_{preset}") -> tuple[str, bool]:
    """輸出檔名即時預覽：回傳 (檔名, 是否已有同名檔案)。"""
    ext = PRESETS.get(preset, ("", ".mp4", ""))[1]
    name = render_filename(template, job, preset) + ext
    return name, (out_dir / name).exists()

def add_sources_to_queue(queue: list, sources: list[str], preset: str,
                         output: str, subtitle_mode: str = "auto",
                         smooth: bool = True, hw: str = "auto") -> int:
    """多檔拖放/多選一次過加入佇列，回傳加入數量。"""
    added = 0
    for src in sources:
        if src and str(src).strip():
            queue.append(QueueItem(source=str(src).strip(), preset=preset,
                                   output=output, subtitle_mode=subtitle_mode,
                                   smooth=smooth, hw=hw))
            added += 1
    return added

def check_i18n() -> dict:
    """三語完整性檢查：回傳缺漏清單（空=齊全）。"""
    missing = []
    for group_name, group in (("STRINGS", STRINGS), ("PRESET_NAMES", PRESET_NAMES)):
        for key, entry in group.items():
            for lang in LANGS:
                if not entry.get(lang):
                    missing.append(f"{group_name}.{key}.{lang}")
    return {"strings": len(STRINGS), "presets": len(PRESET_NAMES),
            "langs": list(LANGS), "missing": missing, "ok": not missing}

# ---------------------------------------------------------------- 上載平台引導
# 原則：只引導、唔收集帳號密碼、唔自動上載；用戶本人登入同確認先上載。
UPLOAD_PLATFORMS = {
    "youtube_unlisted": {"name": "YouTube（不公開連結）", "privacy": "unlisted",
        "url": "https://studio.youtube.com/", "max_gb": 256,
        "formats": {".mp4", ".mov", ".mkv", ".webm"},
        "best_for": "家人朋友用連結睇，唔公開搜尋到"},
    "youtube_public": {"name": "YouTube（公開）", "privacy": "public",
        "url": "https://studio.youtube.com/", "max_gb": 256,
        "formats": {".mp4", ".mov", ".mkv", ".webm"},
        "best_for": "公開分享/頻道經營"},
    "google_drive": {"name": "Google Drive（私人收藏）", "privacy": "private",
        "url": "https://drive.google.com/drive/my-drive", "max_gb": 750,
        "formats": {".mp4", ".mov", ".mkv", ".webm", ".mp3"},
        "best_for": "私人收藏、指定家人先睇到"},
    "icloud": {"name": "iCloud Drive（私人收藏）", "privacy": "private",
        "url": "https://www.icloud.com/iclouddrive", "max_gb": 50,
        "formats": {".mp4", ".mov", ".mkv", ".mp3"},
        "best_for": "Apple 裝置私人收藏"},
    "whatsapp": {"name": "WhatsApp 分享", "privacy": "private",
        "url": "https://web.whatsapp.com/", "max_gb": 0.002,
        "formats": {".mp4", ".mov"},
        "best_for": "短片段即時傳畀家人（檔案要細）"},
    "telegram": {"name": "Telegram 分享", "privacy": "private",
        "url": "https://web.telegram.org/", "max_gb": 2,
        "formats": {".mp4", ".mov", ".mkv", ".mp3"},
        "best_for": "大啲嘅檔案傳畀指定聯絡人/群組"},
    "vimeo": {"name": "Vimeo（密碼/不公開）", "privacy": "unlisted",
        "url": "https://vimeo.com/upload", "max_gb": 5,
        "formats": {".mp4", ".mov", ".mkv"},
        "best_for": "機構/作品集，畫質優先"},
    "internal": {"name": "機構內部（NAS/內聯網）", "privacy": "private",
        "url": "", "max_gb": 0, "formats": {".mp4", ".mov", ".mkv", ".webm", ".mp3"},
        "best_for": "教會/學校/公司內部保存，唔出互聯網"},
}

def recommend_platforms(use_case: str = "family", size_mb: float = 0,
                        has_children: bool = False) -> list[str]:
    """按用途推薦平台（私隱優先）：家庭預設不公開/私人，唔推公開。"""
    if use_case == "public":
        order = ["youtube_public", "vimeo", "telegram"]
    elif use_case == "archive":
        order = ["google_drive", "icloud", "internal", "youtube_unlisted"]
    elif use_case == "institution":
        order = ["internal", "vimeo", "youtube_unlisted", "google_drive"]
    elif use_case == "share_short":
        order = ["whatsapp", "telegram", "youtube_unlisted"]
    else:  # family 預設
        order = ["youtube_unlisted", "google_drive", "telegram", "whatsapp"]
    if has_children:
        order = [k for k in order if UPLOAD_PLATFORMS[k]["privacy"] != "public"] \
            or ["youtube_unlisted", "google_drive"]
    if size_mb:
        order = sorted(order, key=lambda k: (
            0 < UPLOAD_PLATFORMS[k]["max_gb"] * 1024 < size_mb))
    return order

def upload_metadata_template(label: str, lang: str = "zh-Hant",
                             date: str = "") -> dict:
    """標題/說明/標籤範本（可複製貼去平台，用戶自行修改）。"""
    title = sanitize(label or "家庭影片")
    if lang == "en":
        return {"title": title,
                "description": f"{title}\nConverted from our family disc with DiscToVideo. "
                               "Private family sharing.",
                "tags": ["family", "home video", "disc archive"]}
    if lang == "zh-Hans":
        return {"title": title,
                "description": f"{title}\n由家庭光盘转档保存，私人分享。",
                "tags": ["家庭影片", "光盘保存", "回忆"]}
    return {"title": title,
            "description": f"{title}\n由屋企光碟轉檔保存，私人分享畀家人。",
            "tags": ["家庭影片", "光碟保存", "回憶"]}

def check_upload_spec(platform_key: str, filename: str,
                      size_mb: float = 0) -> list[str]:
    """檔案規格檢查：格式/大小警告清單（空=適合）。"""
    plat = UPLOAD_PLATFORMS.get(platform_key)
    if not plat:
        return [f"未知平台：{platform_key}"]
    warns = []
    ext = Path(filename).suffix.lower()
    if ext and ext not in plat["formats"]:
        warns.append(f"{plat['name']} 可能唔支援 {ext}，建議轉 MP4 再上載。")
    if size_mb and plat["max_gb"] and size_mb > plat["max_gb"] * 1024:
        warns.append(f"檔案約 {size_mb:.0f} MB，超過 {plat['name']} 上限約 "
                     f"{plat['max_gb']:g} GB，請揀細檔案預設或分段。")
    if platform_key == "whatsapp" and size_mb > 100:
        warns.append("WhatsApp 傳大檔會壓縮畫質，建議用「WhatsApp 分享」預設或改用 Telegram/YouTube 不公開。")
    return warns

def upload_guide(platform_key: str, label: str, filename: str = "",
                 size_mb: float = 0, has_children: bool = False,
                 lang: str = "zh-Hant") -> dict:
    """逐步引導清單 + 文案範本 + 規格警告 + 私隱預設。"""
    plat = UPLOAD_PLATFORMS[platform_key]
    meta = upload_metadata_template(label, lang)
    steps = [
        "1. 撳「開平台上載頁」，喺瀏覽器用你自己帳號登入（唔好喺程式入密碼）。",
        f"2. 揀要上載嘅檔案{('：' + filename) if filename else ''}，等佢上載完成。",
        "3. 貼上下面標題、說明同標籤（可自己改）。",
        f"4. 私隱揀「{plat['privacy']}」"
        + ("（家庭影片唔好公開）。" if plat["privacy"] != "public" else "（公開前諗清楚）。"),
    ]
    if has_children:
        steps.append("5. 有小朋友出鏡：按平台要求標示兒童內容，唔好公開小朋友全名/學校。")
    steps.append(f"{len(steps)+1}. 版權提醒：只上載自己拍攝/製作/獲授權分享嘅內容；"
                 "字幕檔（.srt）可一併上載做字幕軌。")
    steps.append(f"{len(steps)+1}. 上載完成後自己檢查播放同私隱設定，先至分享連結。")
    return {"platform": platform_key, "name": plat["name"], "url": plat["url"],
            "privacy_default": plat["privacy"], "steps": steps,
            "metadata": meta,
            "warnings": check_upload_spec(platform_key, filename, size_mb)}

# ---------------------------------------------------------------- 字幕 OCR
def ocr_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False

def ocr_bitmap_subtitle(job: Job, stream_index: int, out_srt: Path) -> tuple[bool, str]:
    """DVD 圖像字幕 OCR 轉文字 SRT。缺 RapidOCR 時誠實回報失敗，
    由呼叫者降級燒入/保留，唔會假裝轉到。"""
    if not ocr_available():
        return False, "未安裝 RapidOCR 字幕辨識引擎"
    if not FFMPEG:
        return False, "未有 FFmpeg 引擎"
    from rapidocr_onnxruntime import RapidOCR
    engine = RapidOCR()
    v = next((x for x in job.streams if x.get("codec_type") == "video"), {})
    w, h = int(v.get("width") or 720), int(v.get("height") or 576)
    fps = 2
    with tempfile.TemporaryDirectory() as td:
        # 將圖像字幕疊喺黑底，逐秒抽幀辨識
        fc = (f"color=black:s={w}x{h}:r={fps}[bg];"
              f"[bg][0:{stream_index}]overlay=0:0,format=rgb24[v]")
        r = subprocess.run([FFMPEG, "-hide_banner", "-y", "-i", str(job.inputs[0]),
                            "-filter_complex", fc, "-map", "[v]",
                            "-t", str(job.duration or 3600),
                            str(Path(td) / "f%06d.png")],
                           capture_output=True, text=True, timeout=3600)
        frames = sorted(Path(td).glob("f*.png"))
        if r.returncode != 0 or not frames:
            return False, "抽取字幕畫面失敗"
        cues: list[tuple[float, float, str]] = []
        last_text, last_start = "", 0.0
        for i, frame in enumerate(frames):
            result, _ = engine(str(frame))
            text = " ".join(x[1] for x in result).strip() if result else ""
            t = i / fps
            if text != last_text:
                if last_text:
                    cues.append((last_start, t, last_text))
                last_text, last_start = text, t
        if last_text:
            cues.append((last_start, len(frames) / fps, last_text))
    if not cues:
        return False, "OCR 辨識唔到任何字幕文字"
    def ts(sec: float) -> str:
        ms = int(sec * 1000)
        return f"{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d},{ms%1000:03d}"
    out_srt.parent.mkdir(parents=True, exist_ok=True)
    out_srt.write_text("".join(
        f"{i}\n{ts(a)} --> {ts(b)}\n{text}\n\n"
        for i, (a, b, text) in enumerate(cues, 1)), encoding="utf-8")
    return True, f"OCR 轉出 {len(cues)} 句文字字幕"

# ---------------------------------------------------------------- 轉換
HW_ENCODERS = {  # (h264, hevc) 硬件編碼器
    "nvenc":        ("h264_nvenc", "hevc_nvenc"),
    "qsv":          ("h264_qsv", "hevc_qsv"),
    "amf":          ("h264_amf", "hevc_amf"),
    "videotoolbox": ("h264_videotoolbox", "hevc_videotoolbox"),
}

def hw_candidates(mode: str) -> list[str]:
    if mode == "cpu":
        return []
    if mode in HW_ENCODERS:
        return [mode]
    system = platform.system()
    if system == "Darwin":
        order = ["videotoolbox"]
    elif system == "Windows":
        order = ["nvenc", "qsv", "amf"]
    else:
        order = ["nvenc", "qsv"]
    enc = available_encoders()
    return [m for m in order if HW_ENCODERS[m][0] in enc]

def _is_interlaced(job: Job) -> bool:
    for s in job.streams:
        if s.get("codec_type") == "video":
            return (s.get("field_order") or "progressive") not in (
                "progressive", "unknown", "")
    return False

def _video_filter(job: Job, max_width: int | None = None,
                  smooth: bool = True, pro: "ProOptions | None" = None) -> str:
    """流暢優先 + 專業畫面處理：
    - 交錯畫面用 bwdif 逐場還原，25i→50p、29.97i→59.94p，唔掉幀。
    - 逐行畫面原幀率直出；還原正確畫面比例。
    - 專業選項：去黑邊、降噪、銳化、色彩、旋轉、縮放、幀率、HDR 轉 SDR。"""
    pro = pro or ProOptions()
    if smooth and _is_interlaced(job):
        parts = ["bwdif=mode=send_field:parity=auto"]
    else:
        parts = ["bwdif=mode=send_frame:parity=auto:deint=interlaced"]
    # HDR (UHD Blu-ray) 轉 SDR，普通電視都唔會灰濛濛
    v = next((x for x in job.streams if x.get("codec_type") == "video"), {})
    if v.get("color_transfer") in ("smpte2084", "arib-std-b67"):
        parts.append("zscale=t=linear:npl=100,format=gbrpf32le,"
                     "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
                     "zscale=t=bt709:m=bt709:r=tv")
    crop = pro.crop_value if pro.crop == "auto" else (
        pro.crop if re.fullmatch(r"\d+:\d+:\d+:\d+", pro.crop or "") else "")
    if crop:
        parts.append(f"crop={crop}")
    if pro.denoise == "light":
        parts.append("hqdn3d=3:2:4:3")
    elif pro.denoise == "strong":
        parts.append("nlmeans=s=6:p=7:r=15")
    parts.append("scale=w='trunc(iw*max(sar\\,1)/2)*2':h='trunc(ih/2)*2',setsar=1")
    if max_width:
        parts.append(f"scale=w='min({max_width},iw)':h=-2")
    if pro.max_height:
        parts.append(f"scale=w=-2:h='min({pro.max_height},ih)'")
    if pro.rotate == 90:
        parts.append("transpose=1")
    elif pro.rotate == 180:
        parts.append("hflip,vflip")
    elif pro.rotate == 270:
        parts.append("transpose=2")
    if pro.brightness or pro.contrast != 1.0 or pro.saturation != 1.0:
        parts.append(f"eq=brightness={pro.brightness}:contrast={pro.contrast}"
                     f":saturation={pro.saturation}")
    if pro.sharpen:
        parts.append("unsharp=5:5:0.8:5:5:0.0")
    if pro.fps:
        parts.append(f"fps={pro.fps}")
    parts.append("format=yuv420p")
    return ",".join(parts)

@dataclass
class ProOptions:
    """專業設定：全部有預設值，唔開都唔影響一鍵轉換。"""
    quality: int | None = None        # CRF，細=畫質高檔案大；None=預設
    speed: str = "medium"             # ultrafast..veryslow
    target_size_mb: float = 0.0       # >0 就兩遍編碼瞄準檔案大小
    crop: str = "none"                # none / auto（去黑邊）/ W:H:X:Y
    crop_value: str = ""              # auto 偵測結果（內部用）
    denoise: str = "none"             # none / light / strong
    sharpen: bool = False
    brightness: float = 0.0           # -0.5..0.5
    contrast: float = 1.0             # 0.5..1.5
    saturation: float = 1.0           # 0..2
    rotate: int = 0                   # 0/90/180/270
    max_height: int = 0               # 0=原解析度；720/1080 等
    fps: float = 0.0                  # 0=保留原幀率（流暢）
    loudnorm: bool = False            # EBU R128 音量正規化
    audio_gain_db: float = 0.0
    downmix: str = "original"         # original / stereo / mono
    audio_delay_ms: int = 0           # 正=聲音延後，負=提早
    split_chapters: bool = False      # 按章節分割成多個檔
    preview_seconds: float = 0.0      # >0 只轉中段預覽片段
    tolerant_read: bool = True        # 花碟容錯讀取
    verify: bool = True               # 完成後全片解碼驗證 + SHA-256 報告（v2.4 預設開）
    thumbnail: bool = False           # 抽封面圖 .jpg
    meta_title: str = ""
    meta_year: str = ""
    meta_genre: str = ""
    filename_template: str = "{title}_{date}_{preset}"  # 智能檔名，可用 {title} {preset} {date}
    export_subtitles: str = ""   # "" / srt / vtt / both：文字字幕另存
    auto_cover: bool = False     # 抽代表幀做封面（避黑幀）另存 jpg
    embed_cover: bool = False    # 封面嵌入 MP4/MKV
    open_when_done: bool = False
    notify_when_done: bool = True
    sound_when_done: bool = False
    record_history: bool = True
    # v2.3
    remove_silence: bool = False      # 自動剪走長靜音段
    silence_min_seconds: float = 1.0  # 靜音段最短秒數
    sub_style: str = "large"          # large/standard/yellow/top 字幕樣式預設
    sub_font_size: int = 0            # 0=用樣式預設
    sub_color: str = ""               # 例如 white/yellow/#RRGGBB
    sub_bg: str = ""                  # 字幕底色
    sub_position: str = ""            # bottom/top/middle（空=樣式預設）
    sub_offset: float = 0.0           # 字幕時間偏移秒（正=延後）
    record_collection: bool = True    # v2.6 完成後自動入收藏目錄

def detect_crop(job: Job) -> str:
    """抽中段畫面偵測黑邊，回傳 crop=W:H:X:Y 或空字串。"""
    if not FFMPEG or not job.inputs:
        return ""
    seek = max(job.duration / 3, 0)
    cmd = [FFMPEG, "-hide_banner", "-ss", str(seek), "-i", str(job.inputs[0]),
           "-frames:v", "60", "-vf", "cropdetect=limit=24:round=2:reset=0",
           "-f", "null", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        found = re.findall(r"crop=([0-9]+:[0-9]+:[0-9]+:[0-9]+)", r.stderr)
        return found[-1] if found else ""
    except Exception:
        return ""

# ---------------------------------------------------------------- v2.2 預檢/智能檔名/字幕匯出/封面/歷史/設定
import datetime as _datetime

def render_filename(template: str, job: Job, preset: str,
                    date: str | None = None) -> str:
    """智能檔名範本：{title}=光碟標籤或標題、{preset}、{date}。
    未知佔位符原樣保留唔好爆錯；結果經 sanitize，重名由 unique_path 加序號。"""
    title = job.source_label or job.label
    values = {"title": sanitize(title), "preset": preset,
              "date": date or _datetime.date.today().isoformat(),
              "label": sanitize(job.label)}
    def repl(m):
        return values.get(m.group(1), m.group(0))
    return sanitize(re.sub(r"\{(\w+)\}", repl, template or "{title}"))

# 各預設約略總碼率 kbps（估算用，唔係保證）
_PRESET_KBPS = {"universal": 2600, "compatible": 1500, "hevc": 1600,
                "av1": 1100, "iphone": 2800, "android": 2800, "tv": 4500,
                "whatsapp": 1100, "youtube": 8000, "audio": 192}

def estimate_output_size(job: Job, preset: str,
                         pro: ProOptions | None = None) -> int:
    pro = pro or ProOptions()
    if pro.target_size_mb:
        return int(pro.target_size_mb * 1024 * 1024)
    if preset == "archive":
        return job.size
    dur = job.effective_duration or job.duration
    if not dur:
        return max(job.size // 2, 1024 * 1024)
    kbps = _PRESET_KBPS.get(preset, 2600)
    if pro.quality is not None and preset != "audio":
        kbps = int(kbps * max(0.35, min(2.5, 2 ** ((18 - pro.quality) / 6))))
    audio_extra = 192 * max(len(job.chosen_audio()) - 1, 0) if preset != "audio" else 0
    return int((kbps + audio_extra) * 1000 / 8 * dur)

def estimate_minutes(job: Job, preset: str, hw_mode: str = "auto") -> float:
    dur_min = (job.effective_duration or job.duration) / 60
    if preset == "archive":
        return max(dur_min * 0.05, 0.1)
    factor = {"av1": 2.5, "hevc": 1.2, "audio": 0.05}.get(preset, 0.6)
    if hw_mode not in ("cpu",):
        factor *= 0.45
    return max(dur_min * factor, 0.1)

def preflight(jobs: list[Job], preset: str, out_dir: Path,
              pro: ProOptions | None = None, hw_mode: str = "auto",
              detect_black: bool = True) -> dict:
    """轉換前預檢：標題/時長/交錯/黑邊/音軌字幕/預計大小時間/空間。"""
    pro = pro or ProOptions()
    est_size = sum(estimate_output_size(j, preset, pro) for j in jobs)
    est_min = sum(estimate_minutes(j, preset, hw_mode) for j in jobs)
    try:
        free = shutil.disk_usage(out_dir if out_dir.exists() else out_dir.parent).free
    except Exception:
        free = 0
    black = ""
    if detect_black and jobs:
        main = max(jobs, key=lambda j: j.duration)
        crop = detect_crop(main)
        v = next((x for x in main.streams if x.get("codec_type") == "video"), {})
        if crop and v.get("width") and v.get("height"):
            cw, ch = (int(x) for x in crop.split(":")[:2])
            if cw < int(v["width"]) - 8 or ch < int(v["height"]) - 8:
                black = crop
    return {
        "titles": len(jobs),
        "total_duration": sum(j.effective_duration or j.duration for j in jobs),
        "interlaced": any(_is_interlaced(j) for j in jobs),
        "black_bars": black,
        "audio_tracks": [track_label(t, n + 1) for j in jobs
                         for n, t in enumerate(j.audio_tracks())],
        "subtitle_tracks": [track_label(t, n + 1) for j in jobs
                            for n, t in enumerate(j.subtitle_tracks())],
        "estimated_size": est_size,
        "estimated_minutes": round(est_min, 1),
        "free_space": free,
        "enough_space": free >= est_size * 1.1 if free else False,
        "preset": preset,
    }

def preflight_simple_text(report: dict, lang: str = "zh-Hant") -> str:
    text = tr("preflight_simple", lang).format(
        size=fmt_size(report["estimated_size"]),
        minutes=max(1, round(report["estimated_minutes"])))
    if not report["enough_space"]:
        text += " " + tr("preflight_space_warn", lang)
    return text

def preflight_full_text(report: dict, lang: str = "zh-Hant") -> str:
    lines = [f"{tr('preflight_full', lang)}：{report['titles']} 個標題，"
             f"總時長 {fmt_duration(report['total_duration'])}，"
             f"預設 {report['preset']}",
             f"交錯畫面：{'係（流暢優先還原雙倍幀率）' if report['interlaced'] else '否（逐行）'}",
             f"黑邊：{report['black_bars'] or '未偵測到明顯黑邊'}",
             f"音軌 {len(report['audio_tracks'])} 條：{'; '.join(report['audio_tracks']) or '冇'}",
             f"字幕 {len(report['subtitle_tracks'])} 條：{'; '.join(report['subtitle_tracks']) or '冇'}",
             f"預計輸出約 {fmt_size(report['estimated_size'])}，"
             f"約 {report['estimated_minutes']} 分鐘；"
             f"可用空間 {fmt_size(report['free_space'])}"
             + ("" if report["enough_space"] else " ⚠️ 空間可能唔夠")]
    return "\n".join(lines)

def export_subtitles(job: Job, out_dir: Path, fmt: str = "srt") -> tuple[list[Path], list[str]]:
    """文字字幕另存 .srt/.vtt（fmt=srt|vtt|both）；OCR 結果同樣可存。
    圖像字幕冇 OCR 結果就誠實跳過並警告。"""
    require_ffmpeg()
    out_dir.mkdir(parents=True, exist_ok=True)
    formats = ["srt", "vtt"] if fmt == "both" else [fmt]
    codec = {"srt": "srt", "vtt": "webvtt"}
    made: list[Path] = []
    warnings: list[str] = []
    sources: list[tuple[str, list[str]]] = []   # (檔名後綴, 輸入參數)
    for n, t in enumerate(job.chosen_subs(), 1):
        if t.get("codec_name") in TEXT_SUB_CODECS:
            lang = (t.get("tags") or {}).get("language") or f"sub{n}"
            sources.append((lang, ["-i", str(job.inputs[0]),
                                   "-map", f"0:{t['index']}"]))
        elif not job.ocr_srt:
            warnings.append(f"字幕 {n} 係圖像字幕，未有 OCR 文字結果，冇匯出。")
    if job.ocr_srt and Path(job.ocr_srt).exists():
        sources.append(("ocr", ["-i", str(job.ocr_srt), "-map", "0:0"]))
    for suffix, inp in sources:
        for f in formats:
            out = unique_path(out_dir / f"{sanitize(job.label)}.{suffix}.{f}")
            r = subprocess.run([FFMPEG, "-hide_banner", "-y", *inp,
                                "-c:s", codec[f], str(out)],
                               capture_output=True, text=True, timeout=300)
            if r.returncode == 0 and out.exists() and out.stat().st_size:
                made.append(out)
            else:
                out.unlink(missing_ok=True)
                warnings.append(f"字幕匯出 {out.name} 失敗。")
    return made, warnings

def _frame_brightness(job: Job, at: float) -> float | None:
    """signalstats 量度某秒畫面平均亮度 YAVG（0-255），失敗回 None。"""
    if not FFMPEG or not job.inputs:
        return None
    r = subprocess.run([FFMPEG, "-hide_banner", "-ss", str(at),
                        "-i", str(job.inputs[0]), "-frames:v", "1",
                        "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG",
                        "-f", "null", "-"], capture_output=True, text=True, timeout=120)
    m = re.findall(r"YAVG=([0-9.]+)", r.stderr)
    return float(m[-1]) if m else None

def auto_cover(job: Job, out_path: Path) -> Path | None:
    """抽代表幀做封面：試多個時間點，避開黑幀/過曝，揀亮度適中嗰幀。"""
    if not FFMPEG or not job.inputs:
        return None
    dur = job.duration or 10
    best_at, best_score = dur * 0.1, None
    for frac in (0.08, 0.2, 0.35, 0.5, 0.65, 0.8):
        at = dur * frac
        y = _frame_brightness(job, at)
        if y is None or y < 25 or y > 235:      # 黑幀/過曝跳過
            continue
        score = abs(y - 115)
        if best_score is None or score < best_score:
            best_at, best_score = at, score
    out_path.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([FFMPEG, "-hide_banner", "-y", "-ss", str(best_at),
                        "-i", str(job.inputs[0]), "-frames:v", "1",
                        "-vf", "scale=640:-2", str(out_path)],
                       capture_output=True, timeout=120)
    return out_path if r.returncode == 0 and out_path.exists() \
        and out_path.stat().st_size else None

def embed_cover(video: Path, cover: Path) -> bool:
    """封面嵌入 MP4（attached_pic）/MKV（attachment），stream copy 唔重編碼。"""
    if not FFMPEG or video.suffix.lower() not in (".mp4", ".m4v", ".mkv"):
        return False
    tmp = video.with_name(video.stem + ".cover_tmp" + video.suffix)
    if video.suffix.lower() == ".mkv":
        cmd = [FFMPEG, "-hide_banner", "-y", "-i", str(video),
               "-attach", str(cover), "-metadata:s:t:0", "mimetype=image/jpeg",
               "-c", "copy", str(tmp)]
    else:
        cmd = [FFMPEG, "-hide_banner", "-y", "-i", str(video), "-i", str(cover),
               "-map", "0", "-map", "1", "-c", "copy",
               "-disposition:v:1", "attached_pic", str(tmp)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size:
        tmp.replace(video)
        return True
    tmp.unlink(missing_ok=True)
    return False

HISTORY_FILE = CONFIG_DIR / "history.json"

def load_history(path: Path | None = None) -> list[dict]:
    try:
        data = json.loads((path or HISTORY_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

def record_history(entry: dict, path: Path | None = None, limit: int = 100) -> list[dict]:
    """寫入歷史（唔含影片內容），最新喺最前，最多保留 100 項。"""
    target = path or HISTORY_FILE
    history = load_history(target)
    history.insert(0, {"time": _datetime.datetime.now().isoformat(timespec="seconds"),
                       **entry})
    history = history[:limit]
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return history

def open_folder_path(path: Path) -> None:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    try:
        if platform.system() == "Windows":
            os.startfile(path)  # noqa: S606
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass

def play_done_sound() -> None:
    try:
        if platform.system() == "Windows":
            import winsound
            winsound.MessageBeep()
        elif platform.system() == "Darwin":
            subprocess.Popen(["afplay", "/System/Library/Sounds/Glass.aiff"])
        else:
            subprocess.Popen(["paplay", "/usr/share/sounds/freedesktop/stereo/complete.oga"])
    except Exception:
        pass

def completion_actions(out_dir: Path, pro: ProOptions, message: str = "") -> None:
    if pro.notify_when_done:
        notify_done(APP_NAME, message or "轉換完成")
    if pro.sound_when_done:
        play_done_sound()
    if pro.open_when_done:
        open_folder_path(out_dir)

_PATH_KEYS = {"output", "source", "queue_file", "history_file"}

def export_settings(cfg: dict, path: Path, strip_paths: bool = True) -> Path:
    """匯出設定 JSON；預設剔走個人路徑，方便試用者回報問題附上。"""
    data = {k: v for k, v in cfg.items()
            if not any(x in k.lower() for x in ("api_key", "apikey", "secret", "token", "password"))
            and not (strip_paths and (k in _PATH_KEYS or
                    (isinstance(v, str) and (v.startswith("/") or ":\\" in v))))}
    data["_app"] = "DiscToVideo"
    data["_version"] = VERSION
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path

def import_settings(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("設定檔格式唔啱（要 JSON 物件）。")
    return {k: v for k, v in data.items() if not k.startswith("_")}

def build_command(job: Job, preset: str, out: Path, hw: str | None,
                  concat_list: Path | None, smooth: bool = True,
                  pro: ProOptions | None = None, pass_no: int = 0,
                  passlog: str = "") -> tuple[list[str], list[str]]:
    """回傳 (ffmpeg 指令, 警告清單)。所有編碼決定喺呢度自動做。"""
    require_ffmpeg()
    pro = pro or ProOptions()
    warnings: list[str] = []
    spec = DEVICE_PRESETS.get(preset)
    base = "universal" if spec else preset  # 裝置預設行通用 MP4 流程
    default_crf = spec["crf"] if spec else None
    cmd = [FFMPEG, "-hide_banner", "-y", "-progress", "pipe:1", "-nostats",
           "-fflags", "+genpts"]  # 修復光碟時間戳，防窒同音畫唔同步
    if pro.tolerant_read:        # 花碟容錯：跳過損壞幀，唔好成條片停低
        cmd += ["-err_detect", "ignore_err", "-fflags", "+discardcorrupt"]
    if concat_list:
        cmd += ["-f", "concat", "-safe", "0", "-i", str(concat_list)]
    else:
        cmd += ["-i", str(job.inputs[0])]
    ocr_input = bool(job.ocr_srt and Path(job.ocr_srt).exists())
    extra_subs = [Path(x) for x in (job.extra_subs or []) if Path(x).exists()]
    if ocr_input:
        cmd += ["-i", str(job.ocr_srt)]
    for extra in extra_subs:
        cmd += ["-i", str(extra)]
    if job.start:
        cmd += ["-ss", str(job.start)]
    if job.end > job.start:
        cmd += ["-t", str(job.end - job.start)]

    audios = job.chosen_audio()
    subs = job.chosen_subs()
    text_subs = [x for x in subs if x.get("codec_name") in TEXT_SUB_CODECS]
    bitmap_subs = [x for x in subs if x.get("codec_name") in BITMAP_SUB_CODECS]
    # MP4 放唔到 DVD 圖像字幕：auto/burn 模式將第一條揀咗嘅圖像字幕燒入畫面，
    # 其餘文字字幕照樣保留做可選軌；MKV 就全部保留做可選軌。
    burn_sub = None
    if base in ("universal", "hevc", "compatible") and bitmap_subs \
            and job.subtitle_mode in ("auto", "burn"):
        burn_sub = bitmap_subs[0]
        warnings.append("DVD 圖像字幕已燒入畫面（MP4 唔支援可選圖像字幕）；"
                        "想保留可開關字幕請揀 MKV 預設。")
    elif base in ("universal", "hevc", "compatible") and bitmap_subs:
        warnings.append(f"{len(bitmap_subs)} 條圖像字幕按你嘅選擇冇放入 MP4。")

    def target_video_kbps() -> int:
        dur = job.effective_duration or job.duration or 1
        audio_kbps = 192 * max(len(audios), 1) if preset != "audio" else 0
        total_kbps = pro.target_size_mb * 8192 / dur
        return max(int(total_kbps - audio_kbps - 32), 100)

    def video_codec(kind: str) -> list[str]:
        """kind: h264 / hevc / av1，自動揀硬件或軟件編碼器，套用專業品質設定。"""
        if hw and kind in ("h264", "hevc") and not pro.target_size_mb:
            enc = HW_ENCODERS[hw][0 if kind == "h264" else 1]
            if enc in available_encoders():
                q = str(pro.quality or 19)
                if hw == "nvenc":
                    return ["-c:v", enc, "-preset", "p5", "-cq", q, "-b:v", "0"]
                if hw == "qsv":
                    return ["-c:v", enc, "-preset", "medium", "-global_quality", q]
                if hw == "amf":
                    return ["-c:v", enc, "-quality", "quality",
                            "-qp_i", q, "-qp_p", q]
                return ["-c:v", enc, "-q:v", "65"]  # videotoolbox
        speed = pro.speed if pro.speed in (
            "ultrafast", "superfast", "veryfast", "faster", "fast",
            "medium", "slow", "slower", "veryslow") else "medium"
        if kind == "h264":
            enc = pick_encoder("libx264", "libopenh264", "h264")
            if not enc:
                return []
            if pro.target_size_mb:
                return ["-c:v", enc, "-preset", speed,
                        "-b:v", f"{target_video_kbps()}k"]
            return ["-c:v", enc, "-preset", speed,
                    "-crf", str(pro.quality or default_crf or 18)]
        if kind == "hevc":
            enc = pick_encoder("libx265", "hevc")
            if not enc:
                return []
            if pro.target_size_mb:
                return ["-c:v", enc, "-preset", speed,
                        "-b:v", f"{target_video_kbps()}k", "-tag:v", "hvc1"]
            return ["-c:v", enc, "-preset", speed,
                    "-crf", str(pro.quality or 20), "-tag:v", "hvc1"]
        enc = pick_encoder("libsvtav1", "libaom-av1", "av1")
        if enc == "libsvtav1":
            svt_speed = {"ultrafast": "10", "veryfast": "8", "fast": "7",
                         "medium": "6", "slow": "4", "veryslow": "2"}.get(speed, "6")
            return ["-c:v", enc, "-preset", svt_speed,
                    "-crf", str(pro.quality or 28)]
        return ["-c:v", enc, "-crf", str(pro.quality or 30), "-b:v", "0"] if enc else []

    def vf_args(max_width=None):
        """一般用 -vf；燒字幕就用 filter_complex 疊加。"""
        vf = _video_filter(job, max_width, smooth, pro)
        if job.burn_srt and Path(job.burn_srt).exists():
            esc = str(Path(job.burn_srt).resolve()).replace("\\", "/") \
                .replace(":", "\\:").replace("'", "\\'")
            vf = vf.replace(",format=yuv420p", "") + \
                f",subtitles='{esc}':force_style='{subtitle_force_style(pro)}'" \
                ",format=yuv420p"
        if burn_sub is None:
            return ["-map", "0:v:0", "-vf", vf]
        v = next((x for x in job.streams if x.get("codec_type") == "video"), {})
        w, h = int(v.get("width") or 720), int(v.get("height") or 576)
        try:
            num, den = (v.get("sample_aspect_ratio") or "1:1").split(":")
            sar = int(num) / max(int(den), 1)
        except Exception:
            sar = 1.0
        ow = max(2, int(w * max(sar, 1)) // 2 * 2)
        if max_width:
            ow = min(ow, max_width); h = int(h * ow / max(w * max(sar, 1), 1)) // 2 * 2
        base = vf.replace(",format=yuv420p", "")
        style = SUBTITLE_STYLES.get(pro.sub_style, SUBTITLE_STYLES["large"])
        pos = pro.sub_position or style["position"]
        oy = {"top": "0", "middle": "(H-h)/2", "bottom": "H-h"}.get(pos, "H-h")
        fc = (f"[0:v:0]{base}[v];[0:{burn_sub['index']}]scale={ow}:{h}[s];"
              f"[v][s]overlay=0:{oy},format=yuv420p[vout]")
        return ["-filter_complex", fc, "-map", "[vout]"]

    def audio_maps():
        return [a for x in audios for a in ("-map", f"0:{x['index']}")]

    def sub_maps():
        if extra_subs:            # 偏移後字幕檔取代原字幕軌
            base_idx = 2 if ocr_input else 1
            return [a for i in range(len(extra_subs))
                    for a in ("-map", f"{base_idx + i}:0")]
        if ocr_input:             # OCR 文字字幕取代圖像字幕
            return ["-map", "1:0"]
        if base == "av1":         # MKV 保留全部可選字幕
            return [a for x in subs for a in ("-map", f"0:{x['index']}")]
        return [a for x in text_subs for a in ("-map", f"0:{x['index']}")]

    if pass_no == 1:   # 兩遍編碼第一遍：分析畫面複雜度，唔出聲唔出字幕
        kind = "hevc" if base == "hevc" else "h264"
        cmd += vf_args(1280 if base == "compatible" else (spec["max_width"] if spec else None))
        cmd += video_codec(kind)
        cmd += ["-pass", "1", "-passlogfile", passlog, "-an", "-sn",
                "-f", "null", os.devnull]
        return cmd, warnings
    if base == "archive":
        cmd += ["-map", "0:v:0"] + audio_maps()
        cmd += [a for x in subs for a in ("-map", f"0:{x['index']}")]
        cmd += ["-c", "copy"]
    elif base == "audio":
        if not audios:
            raise ValueError("你冇揀任何音軌，無法只抽聲音。")
        cmd += ["-map", f"0:{audios[0]['index']}", "-c:a",
                pick_encoder("libmp3lame", "mp3") or "libmp3lame", "-q:a", "2",
                "-id3v2_version", "3"]
    elif base == "universal":
        cmd += vf_args(spec["max_width"] if spec else None) + audio_maps() + sub_maps() + video_codec("h264")
        cmd += ["-profile:v", "high", "-c:a", "aac",
                "-b:a", f"{spec['audio_kbps'] if spec else 192}k"]
        if spec and spec["stereo"]:
            cmd += ["-ac", "2"]
        if text_subs or ocr_input or extra_subs:
            cmd += ["-c:s", "mov_text"]
        cmd += ["-movflags", "+faststart"]
    elif base == "hevc":
        cmd += vf_args() + audio_maps() + sub_maps() + video_codec("hevc")
        cmd += ["-c:a", "aac", "-b:a", "192k"]
        if text_subs or ocr_input or extra_subs:
            cmd += ["-c:s", "mov_text"]
        cmd += ["-movflags", "+faststart"]
    elif base == "compatible":
        cmd += vf_args(1280) + audio_maps() + sub_maps() + video_codec("h264")
        cmd += ["-profile:v", "main", "-c:a", "aac", "-b:a", "128k", "-ac", "2"]
        if text_subs or ocr_input or extra_subs:
            cmd += ["-c:s", "mov_text"]
        cmd += ["-movflags", "+faststart"]
    elif base == "av1":
        cmd += vf_args() + audio_maps() + sub_maps() + video_codec("av1")
        cmd += ["-c:a", pick_encoder("libopus", "opus") or "aac", "-b:a", "128k",
                "-c:s", "copy"]
    else:
        raise ValueError(f"未知預設：{preset}")

    if pass_no == 2:
        cmd += ["-pass", "2", "-passlogfile", passlog]
    if base != "archive" and audios:
        af = ["aresample=async=1000:first_pts=0"]
        if pro.loudnorm:
            af.append("loudnorm=I=-16:TP=-1.5:LRA=11")
        if pro.audio_gain_db:
            af.append(f"volume={pro.audio_gain_db}dB")
        if pro.audio_delay_ms > 0:
            af.append(f"adelay={pro.audio_delay_ms}:all=1")
        elif pro.audio_delay_ms < 0:
            af.append(f"atrim=start={-pro.audio_delay_ms/1000},asetpts=PTS-STARTPTS")
        cmd += ["-af", ",".join(af), "-avoid_negative_ts", "make_zero"]
        if pro.downmix == "stereo":
            cmd += ["-ac", "2"]
        elif pro.downmix == "mono":
            cmd += ["-ac", "1"]
    # 第一條揀咗嘅音軌/字幕設為預設，播放器自動播啱嗰條
    if audios and base != "audio":
        cmd += ["-disposition:a:0", "default"]
        for i in range(1, len(audios)):
            cmd += [f"-disposition:a:{i}", "0"]
    kept_subs = extra_subs or ([1] if ocr_input else (subs if base in ("archive", "av1") else text_subs))
    if kept_subs:
        cmd += ["-disposition:s:0", "default"]
        for i in range(1, len(kept_subs)):
            cmd += [f"-disposition:s:{i}", "0"]
    cmd += ["-metadata", f"title={pro.meta_title or job.label}"]
    if pro.meta_year:
        cmd += ["-metadata", f"date={pro.meta_year}"]
    if pro.meta_genre:
        cmd += ["-metadata", f"genre={pro.meta_genre}"]
    cmd += ["-metadata", "comment=Converted with DiscToVideo", str(out)]
    return cmd, warnings

def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 1000):
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not cand.exists():
            return cand
    return path

def friendly_error(log_tail: str) -> str:
    low = log_tail.lower()
    if any(k in low for k in ("invalid data", "could not find codec parameters",
                              "moov atom not found")):
        return ("讀唔到呢隻碟嘅內容。可能係加密商業光碟、碟面損壞，"
                "或者未揀啱資料夾。本程式只處理未加密、你有權轉換嘅光碟。")
    if "no space left" in low:
        return "儲存空間不足，請清理空間或者揀另一個輸出位置再試。"
    if "permission denied" in low:
        return "冇權限寫入輸出位置，請揀另一個資料夾。"
    return "轉換失敗，詳情見紀錄檔。"

@dataclass
class Result:
    job: Job
    output: Path | None
    ok: bool
    message: str
    warnings: list[str] = field(default_factory=list)

def _post_process(job: Job, preset: str, out: Path, pro: ProOptions,
                  warnings: list[str]) -> None:
    """專業收尾：封面圖、全片解碼驗證、SHA-256 報告。"""
    import hashlib
    dur = float((probe_file(out).get("format") or {}).get("duration") or 0)
    if (pro.thumbnail or pro.auto_cover) and preset != "audio" and FFMPEG:
        thumb = auto_cover(job, out.with_suffix(".jpg"))
        if thumb:
            warnings.append(f"自動封面圖：{thumb.name}（已避開黑幀）")
            if pro.embed_cover and embed_cover(out, thumb):
                warnings.append("封面已嵌入影片檔。")
    if pro.export_subtitles:
        made, sub_warn = export_subtitles(job, out.parent, pro.export_subtitles)
        warnings += [f"字幕另存：{m.name}" for m in made] + sub_warn
    if pro.verify and FFMPEG:
        r = subprocess.run([FFMPEG, "-v", "error", "-i", str(out),
                            "-f", "null", "-"], capture_output=True,
                           text=True, timeout=3600)
        h = hashlib.sha256()
        with open(out, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        report = {"file": out.name, "size_bytes": out.stat().st_size,
                  "duration_seconds": dur, "sha256": h.hexdigest(),
                  "decode_ok": r.returncode == 0 and not r.stderr.strip(),
                  "decode_errors": r.stderr.strip()[:2000],
                  "preset": preset, "source": job.label}
        out.with_suffix(out.suffix + ".report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        warnings.append("全片解碼驗證" + ("通過" if report["decode_ok"] else "發現錯誤")
                        + f"，報告：{out.name}.report.json")

def convert(job: Job, preset: str, out_dir: Path, hw_mode: str = "auto",
            progress=None, cancel: threading.Event | None = None,
            smooth: bool = True, pro: ProOptions | None = None,
            _burn_retried: bool = False) -> Result:
    """轉換一個標題；硬件編碼失敗自動改 CPU，燒字幕失敗自動唔燒重試。"""
    pro = pro or ProOptions()
    out_dir.mkdir(parents=True, exist_ok=True)
    ocr_warnings: list[str] = []
    if job.subtitle_mode == "ocr":
        bitmap = [x for x in job.chosen_subs()
                  if x.get("codec_name") in BITMAP_SUB_CODECS]
        if bitmap:
            srt = out_dir / f"{sanitize(job.label)}_OCR字幕.srt"
            ok_ocr, msg = ocr_bitmap_subtitle(job, bitmap[0]["index"], srt)
            if ok_ocr:
                job.ocr_srt = srt
                job.subtitle_mode = "keep"
                ocr_warnings.append(msg + f"（{srt.name}），已放入影片做可開關字幕。")
            else:
                job.subtitle_mode = "auto"
                ocr_warnings.append(f"字幕 OCR 未能完成（{msg}），已誠實降級："
                                    "MP4 燒入圖像字幕／MKV 保留可選軌。")
        else:
            job.subtitle_mode = "auto"
            ocr_warnings.append("冇圖像字幕需要 OCR，文字字幕照常保留。")

    # v2.3 靜音剪走：先剪走長靜音段做臨時檔再轉（字幕唔保留，會警告）
    if pro.remove_silence and preset != "audio":
        silences = detect_silences(job, min_seconds=pro.silence_min_seconds)
        if silences:
            cleaned = trim_silence_file(
                job, out_dir / f".{sanitize(job.label)}_去靜音.mkv", silences)
            if cleaned:
                import copy as _copy
                job = _copy.copy(job)
                job.inputs = [cleaned]
                job.start = job.end = 0.0
                job.selected_audio = None
                job.selected_subs = set()
                job.subtitle_mode = "none"
                job = enrich(job)
                ocr_warnings.append(
                    f"已剪走 {len(silences)} 段長靜音；去靜音版本唔保留字幕軌。")
            else:
                ocr_warnings.append("靜音剪走唔成功，已用原片轉換。")
    # v2.3 字幕樣式燒入（文字字幕）＋時間偏移
    text_chosen = [x for x in job.chosen_subs()
                   if x.get("codec_name") in TEXT_SUB_CODECS]
    if job.subtitle_mode == "burn" and text_chosen and preset != "archive":
        srt = extract_subtitle_srt(
            job, text_chosen[0]["index"],
            out_dir / f".{sanitize(job.label)}_燒入字幕.srt", pro.sub_offset)
        if srt:
            job.burn_srt = srt
            job.selected_subs = {x["index"] for x in job.chosen_subs()} \
                - {text_chosen[0]["index"]}
            job.subtitle_mode = "keep"
            ocr_warnings.append("文字字幕已按所選樣式燒入畫面。")
    elif pro.sub_offset and text_chosen and job.subtitle_mode != "none":
        extras = []
        for track in text_chosen:
            srt = extract_subtitle_srt(
                job, track["index"],
                out_dir / f".{sanitize(job.label)}_字幕偏移{track['index']}.srt",
                pro.sub_offset)
            if srt:
                extras.append(srt)
        if extras:
            job.extra_subs = extras
            job.selected_subs = {x["index"] for x in job.chosen_subs()
                                 if x.get("codec_name") in BITMAP_SUB_CODECS}
            ocr_warnings.append(f"字幕已偏移 {pro.sub_offset:+.1f} 秒。")

    # 按章節分割：逐章轉成獨立檔案
    if pro.split_chapters and len(job.chapters) > 1 and not job.start:
        sub_pro = ProOptions(**{**pro.__dict__, "split_chapters": False, "record_history": False})
        results = []
        for i, ch in enumerate(job.chapters, 1):
            import copy as _copy
            sub = _copy.copy(job)
            sub.start = float(ch.get("start_time") or 0)
            sub.end = float(ch.get("end_time") or 0)
            title = (ch.get("tags") or {}).get("title") or f"第{i:02d}章"
            sub.label = f"{job.label}_{i:02d}_{sanitize(title)}"
            results.append(convert(sub, preset, out_dir, hw_mode, progress,
                                   cancel, smooth, sub_pro))
            if cancel and cancel.is_set():
                break
        ok = sum(r.ok for r in results)
        return Result(job, results[0].output if results else None,
                      ok == len(results) and ok > 0,
                      f"按章節分割完成 {ok}/{len(results)} 個檔案",
                      [w for r in results for w in r.warnings])

    # 預覽片段：只轉中段
    if pro.preview_seconds and job.duration > pro.preview_seconds and not job.start:
        import copy as _copy
        sub = _copy.copy(job)
        sub.start = max(job.duration / 2 - pro.preview_seconds / 2, 0)
        sub.end = sub.start + pro.preview_seconds
        sub.label = f"{job.label}_預覽"
        sub_pro = ProOptions(**{**pro.__dict__, "preview_seconds": 0, "record_history": False})
        return convert(sub, preset, out_dir, hw_mode, progress, cancel,
                       smooth, sub_pro)

    if pro.crop == "auto" and not pro.crop_value:
        pro.crop_value = detect_crop(job)

    ext = PRESETS[preset][1]
    out = unique_path(out_dir / f"{render_filename(pro.filename_template, job, preset)}{ext}")

    need = job.size if preset == "archive" else max(job.size // 2, 50 * 1024 * 1024)
    if pro.target_size_mb:
        need = int(pro.target_size_mb * 1024 * 1024 * 1.2)
    free = shutil.disk_usage(out_dir).free
    if free < need:
        msg = f"輸出位置只剩 {fmt_size(free)}，估計需要約 {fmt_size(need)}。"
        if pro.record_history:
            record_history({"source": str(job.inputs[0]) if job.inputs else job.label,
                            "label": job.label, "preset": preset,
                            "output": "", "ok": False, "message": msg})
        return Result(job, None, False, msg)

    concat_list = None
    if len(job.inputs) > 1:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                          encoding="utf-8")
        for p in job.inputs:
            tmp.write("file '%s'\n" % str(p.resolve()).replace("'", "'\\''"))
        tmp.close()
        concat_list = Path(tmp.name)

    two_pass = bool(pro.target_size_mb) and preset in MP4_PRESETS
    attempts: list[str | None] = []
    if preset not in ("archive", "audio", "av1") and not two_pass:
        attempts += hw_candidates(hw_mode)[:1]
    attempts.append(None)

    warnings: list[str] = []
    last_log = ""
    eff_dur = job.effective_duration or job.duration
    try:
        for attempt, hw in enumerate(attempts):
            if cancel and cancel.is_set():
                return Result(job, None, False, "已取消。")
            passes = [1, 2] if two_pass else [0]
            passlog = str(out.with_suffix(".passlog"))
            rc = 1
            for pi, pass_no in enumerate(passes):
                cmd, warnings = build_command(job, preset, out, hw,
                                              concat_list, smooth, pro,
                                              pass_no, passlog)
                if progress:
                    label = {0: "", 1: "（第一遍分析）", 2: "（第二遍編碼）"}[pass_no]
                    progress(pi / len(passes),
                             f"開始轉換 {job.label}{label}"
                             + (f"（硬件加速 {hw}）" if hw else "（CPU 編碼）"))
                log_path = out.with_suffix(out.suffix + ".log")
                started = time.time()
                with open(log_path, "w", encoding="utf-8", errors="ignore") as logf:
                    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                            stderr=logf, text=True,
                                            encoding="utf-8", errors="ignore")
                    assert proc.stdout is not None
                    for line in proc.stdout:
                        if cancel and cancel.is_set():
                            proc.terminate()
                            break
                        if line.startswith("out_time_ms=") and eff_dur and progress:
                            try:
                                done = int(line.split("=", 1)[1]) / 1_000_000
                                frac = (pi + min(done / eff_dur, 0.999)) / len(passes)
                                elapsed = time.time() - started
                                eta = elapsed / max(frac, 0.01) - elapsed if frac > 0.01 else 0
                                progress(frac, f"{job.label}  {frac*100:.0f}%"
                                               + (f"，約剩 {fmt_duration(eta)}" if eta else ""))
                            except ValueError:
                                pass
                    proc.wait()
                rc = proc.returncode
                last_log = log_path.read_text(encoding="utf-8", errors="ignore")[-4000:]
                if cancel and cancel.is_set():
                    out.unlink(missing_ok=True)
                    return Result(job, None, False, "已取消。", warnings)
                if rc != 0:
                    break
            for junk in Path(out_dir).glob(out.name + ".passlog*"):
                junk.unlink(missing_ok=True)
            Path(passlog + "-0.log").unlink(missing_ok=True)
            Path(passlog + "-0.log.mbtree").unlink(missing_ok=True)

            if rc == 0 and out.exists() and out.stat().st_size > 0:
                info = probe_file(out)
                dur = float((info.get("format") or {}).get("duration") or 0)
                if dur <= 0:
                    warnings.append("輸出檔驗證唔到時長，請播放檢查。")
                log_path.unlink(missing_ok=True)
                _post_process(job, preset, out, pro, warnings)
                if progress:
                    progress(1.0, f"完成 {out.name}")
                if pro.record_history:
                    record_history({"source": str(job.inputs[0]) if job.inputs else job.label,
                                    "label": job.label, "preset": preset,
                                    "output": str(out), "ok": True,
                                    "message": out.name})
                if pro.record_collection:
                    try:
                        cover = out.with_suffix(".jpg")
                        add_to_collection({
                            "title": job.label, "output": str(out),
                            "cover": str(cover) if cover.exists() else "",
                            "preset": preset, "duration": dur,
                            "chapters": len(job.chapters), "tags": []})
                    except Exception:
                        pass
                return Result(job, out, True,
                              f"{out.name}（{fmt_size(out.stat().st_size)}"
                              f"{'，' + fmt_duration(dur) if dur else ''}）",
                              ocr_warnings + warnings)
            out.unlink(missing_ok=True)
            if attempt < len(attempts) - 1 and progress:
                progress(0.0, "硬件編碼唔成功，自動改用 CPU 重試…")
        if (not _burn_retried and preset in MP4_PRESETS
                and job.subtitle_mode in ("auto", "burn")
                and any(x.get("codec_name") in BITMAP_SUB_CODECS
                        for x in job.chosen_subs())):
            job.subtitle_mode = "keep"
            r = convert(job, preset, out_dir, hw_mode, progress, cancel,
                        smooth, pro, _burn_retried=True)
            r.warnings.insert(0, "字幕燒入唔成功，已自動改為唔燒字幕完成轉換；"
                                  "想保留字幕請揀 MKV 預設。")
            return r
        msg = friendly_error(last_log)
        if pro.record_history:
            record_history({"source": str(job.inputs[0]) if job.inputs else job.label,
                            "label": job.label, "preset": preset,
                            "output": "", "ok": False, "message": msg})
        return Result(job, None, False, msg, ocr_warnings + warnings)
    finally:
        if concat_list:
            concat_list.unlink(missing_ok=True)


def _parse_track_choice(spec: str | None, tracks: list[dict]) -> set[int] | None:
    """'all'/None=全部；'none'=唔要；'1,3'=揀第 1、3 條。"""
    if spec is None or spec.lower() == "all":
        return None
    if spec.lower() == "none":
        return set()
    chosen = set()
    for part in spec.split(","):
        n = int(part.strip())
        if not 1 <= n <= len(tracks):
            raise ValueError(f"軌道編號 {n} 超出範圍（共 {len(tracks)} 條）。")
        chosen.add(tracks[n - 1]["index"])
    return chosen

def apply_track_choices(jobs: list[Job], args) -> None:
    for j in jobs:
        j.selected_audio = _parse_track_choice(getattr(args, "audio", None),
                                               j.audio_tracks())
        j.selected_subs = _parse_track_choice(getattr(args, "subtitle", None),
                                              j.subtitle_tracks())
        j.subtitle_mode = getattr(args, "subtitle_mode", "auto")

# ---------------------------------------------------------------- 批量佇列
@dataclass
class QueueItem:
    source: str
    preset: str = "universal"
    output: str = ""
    status: str = "pending"      # pending / running / done / failed
    message: str = ""
    audio: str = "all"
    subtitle: str = "all"
    subtitle_mode: str = "auto"
    smooth: bool = True
    hw: str = "auto"

QUEUE_FILE = CONFIG_DIR / "queue.json"

def save_queue(items: list[QueueItem], path: Path = QUEUE_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps([i.__dict__ for i in items],
                              ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

def load_queue(path: Path = QUEUE_FILE) -> list[QueueItem]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [QueueItem(**{k: v for k, v in d.items()
                             if k in QueueItem.__dataclass_fields__})
                for d in data]
    except Exception:
        return []

def run_queue(items: list[QueueItem], queue_file: Path | None = QUEUE_FILE,
              progress=None, cancel: threading.Event | None = None,
              pro: ProOptions | None = None) -> list[QueueItem]:
    """逐項轉換：失敗自動跳過繼續；每完成一項即儲存佇列，
    中斷後用 load_queue + run_queue 續跑（done 項自動跳過）。"""
    for item in items:
        if item.status == "done":
            continue
        if cancel and cancel.is_set():
            break
        item.status = "running"
        if queue_file:
            save_queue(items, queue_file)
        try:
            jobs = discover(Path(item.source))
            for j in jobs:
                j.selected_audio = _parse_track_choice(item.audio, j.audio_tracks())
                j.selected_subs = _parse_track_choice(item.subtitle, j.subtitle_tracks())
                j.subtitle_mode = item.subtitle_mode
            out_dir = Path(item.output).expanduser() if item.output else \
                Path.home() / "Videos" / "DiscToVideo"
            results = []
            for j in jobs:
                r = convert(j, item.preset, out_dir, item.hw, progress,
                            cancel, item.smooth, pro)
                results.append(r)
                if cancel and cancel.is_set():
                    break
            ok = sum(r.ok for r in results)
            item.status = "done" if ok == len(results) and ok else "failed"
            item.message = f"完成 {ok}/{len(results)}：" + "；".join(
                r.message for r in results)
        except Exception as e:   # 單項失敗唔拖垮成條佇列
            item.status = "failed"
            item.message = str(e)
        if queue_file:
            save_queue(items, queue_file)
        if progress:
            progress(1.0, f"佇列 {item.source}：{item.status} {item.message}")
    return items

def notify_done(title: str, body: str) -> None:
    """完成通知（系統通知，失敗唔影響轉換）。"""
    try:
        system = platform.system()
        if system == "Darwin":
            subprocess.Popen(["osascript", "-e",
                              f'display notification "{body}" with title "{title}"'])
        elif system == "Linux":
            subprocess.Popen(["notify-send", title, body])
        elif system == "Windows":
            subprocess.Popen(["powershell", "-Command",
                              "[Windows.UI.Notifications.ToastNotificationManager,"
                              "Windows.UI.Notifications,ContentType=WindowsRuntime] | Out-Null"])
    except Exception:
        pass

# ---------------------------------------------------------------- v2.3 剪輯/合併/靜音/字幕樣式/動圖/音訊工具/光碟偵測
def parse_time_spec(spec, fps: float = 25.0) -> float:
    """時間規格 → 秒。支援：90 / 90.5 / 1:30 / 1:02:03.5 / f250（第250幀）/ 250f。"""
    if spec is None or str(spec).strip() == "":
        return 0.0
    if isinstance(spec, (int, float)):
        return float(spec)
    s = str(spec).strip().lower()
    if s.startswith("f") and s[1:].replace(".", "").isdigit():
        return float(s[1:]) / max(fps, 1)
    if s.endswith("f") and s[:-1].replace(".", "").isdigit():
        return float(s[:-1]) / max(fps, 1)
    if ":" in s:
        parts = [float(x) for x in s.split(":")]
        total = 0.0
        for part in parts:
            total = total * 60 + part
        return total
    return float(s)

def _job_fps(job: Job) -> float:
    v = next((x for x in job.streams if x.get("codec_type") == "video"), {})
    rate = v.get("avg_frame_rate") or v.get("r_frame_rate") or "25/1"
    try:
        num, den = str(rate).split("/")
        return float(num) / max(float(den), 1) or 25.0
    except Exception:
        return 25.0

def apply_clip(job: Job, start_spec="", end_spec="") -> Job:
    """片段剪輯：設定起止（普通模式分:秒、進階可精確到幀 f250）。"""
    fps = _job_fps(job)
    job.start = parse_time_spec(start_spec, fps)
    job.end = parse_time_spec(end_spec, fps)
    if job.end and job.end <= job.start:
        raise ValueError("片段結束時間要大過開始時間。")
    return job

SUBTITLE_STYLES = {
    # 大字易讀預設：白字黑邊半透明底，長者都睇得清
    "large":    {"font_size": 28, "color": "white", "bg": "black", "position": "bottom"},
    "standard": {"font_size": 20, "color": "white", "bg": "black", "position": "bottom"},
    "yellow":   {"font_size": 24, "color": "yellow", "bg": "black", "position": "bottom"},
    "top":      {"font_size": 24, "color": "white", "bg": "black", "position": "top"},
}
_COLOR_HEX = {"white": "FFFFFF", "yellow": "FFFF00", "black": "000000",
              "red": "FF0000", "green": "00FF00", "cyan": "00FFFF"}

def _ass_color(name: str, alpha: str = "00") -> str:
    """顏色名/#RRGGBB → ASS &HAABBGGRR。"""
    hexv = _COLOR_HEX.get((name or "").lower(),
                          (name or "FFFFFF").lstrip("#").upper())
    if not re.fullmatch(r"[0-9A-F]{6}", hexv):
        hexv = "FFFFFF"
    return f"&H{alpha}{hexv[4:6]}{hexv[2:4]}{hexv[0:2]}"

def subtitle_force_style(pro: ProOptions) -> str:
    """燒入字幕 force_style：字體大小/顏色/底色/位置。"""
    style = SUBTITLE_STYLES.get(pro.sub_style, SUBTITLE_STYLES["large"])
    size = pro.sub_font_size or style["font_size"]
    color = pro.sub_color or style["color"]
    bg = pro.sub_bg or style["bg"]
    pos = pro.sub_position or style["position"]
    align = {"bottom": 2, "top": 8, "middle": 5}.get(pos, 2)
    return (f"FontSize={size},PrimaryColour={_ass_color(color)},"
            f"BackColour={_ass_color(bg, '80')},BorderStyle=3,Outline=2,"
            f"Alignment={align},MarginV=24,Bold=1")

def shift_srt_text(text: str, offset: float) -> str:
    """SRT 全部時間戳偏移 offset 秒（唔會變負數）。"""
    def shift(m):
        h, mi, sec, ms = (int(m.group(1)), int(m.group(2)),
                          int(m.group(3)), int(m.group(4)))
        t = max(h * 3600 + mi * 60 + sec + ms / 1000 + offset, 0.0)
        total_ms = int(round(t * 1000))
        return (f"{total_ms//3600000:02d}:{total_ms//60000%60:02d}:"
                f"{total_ms//1000%60:02d},{total_ms%1000:03d}")
    return re.sub(r"(\d+):(\d{2}):(\d{2})[,.](\d{3})", shift, text)

def extract_subtitle_srt(job: Job, stream_index: int, out: Path,
                         offset: float = 0.0) -> Path | None:
    """抽一條文字字幕做 SRT，可同時偏移時間。失敗回 None。"""
    if not FFMPEG or not job.inputs:
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([FFMPEG, "-hide_banner", "-y", "-i", str(job.inputs[0]),
                        "-map", f"0:{stream_index}", "-c:s", "srt", str(out)],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not out.exists() or not out.stat().st_size:
        return None
    if offset:
        out.write_text(shift_srt_text(
            out.read_text(encoding="utf-8", errors="ignore"), offset),
            encoding="utf-8")
    return out

def detect_silences(job: Job, noise: str = "-40dB",
                    min_seconds: float = 1.0) -> list[tuple[float, float]]:
    """靜音偵測：回傳 [(開始秒, 結束秒), ...] 長靜音段。"""
    if not FFMPEG or not job.inputs or not job.audio_tracks():
        return []
    cmd = [FFMPEG, "-hide_banner", "-i", str(job.inputs[0]),
           "-map", f"0:{job.audio_tracks()[0]['index']}",
           "-af", f"silencedetect=noise={noise}:d={min_seconds}",
           "-f", "null", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    except Exception:
        return []
    starts = [float(x) for x in re.findall(r"silence_start:\s*([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", r.stderr)]
    pairs = list(zip(starts, ends))
    if len(starts) > len(ends) and job.duration:  # 靜音到片尾
        pairs.append((starts[-1], job.duration))
    return [(a, b) for a, b in pairs if b - a >= min_seconds * 0.9]

def keep_segments(duration: float, silences: list[tuple[float, float]],
                  pad: float = 0.15) -> list[tuple[float, float]]:
    """由靜音段計出保留段（前後留少少呼吸位，唔會剪得太貼）。"""
    segments, cursor = [], 0.0
    for a, b in sorted(silences):
        a2, b2 = max(a + pad, cursor), max(b - pad, a + pad)
        if a2 > cursor + 0.05:
            segments.append((cursor, min(a2, duration)))
        cursor = max(cursor, min(b2, duration))
    if duration - cursor > 0.05:
        segments.append((cursor, duration))
    return segments or [(0.0, duration)]

def trim_silence_file(job: Job, out: Path,
                      silences: list[tuple[float, float]]) -> Path | None:
    """剪走靜音段，輸出統一規格 MKV（H.264+AAC 全音軌）。"""
    if not FFMPEG or not job.inputs or not silences:
        return None
    segments = keep_segments(job.duration, silences)
    if len(segments) == 1 and segments[0][0] == 0 and \
            abs(segments[0][1] - job.duration) < 0.2:
        return None
    audios = job.chosen_audio() or job.audio_tracks()
    fc, maps = [], []
    for i, (a, b) in enumerate(segments):
        fc.append(f"[0:v]trim=start={a}:end={b},setpts=PTS-STARTPTS[v{i}]")
        for j, track in enumerate(audios):
            fc.append(f"[0:{track['index']}]atrim=start={a}:end={b},"
                      f"asetpts=PTS-STARTPTS[a{j}_{i}]")
    fc.append("".join(f"[v{i}]" for i in range(len(segments)))
              + f"concat=n={len(segments)}:v=1:a=0[vout]")
    for j in range(len(audios)):
        fc.append("".join(f"[a{j}_{i}]" for i in range(len(segments)))
                  + f"concat=n={len(segments)}:v=0:a=1[aout{j}]")
    cmd = [FFMPEG, "-hide_banner", "-y", "-i", str(job.inputs[0]),
           "-filter_complex", ";".join(fc), "-map", "[vout]"]
    for j in range(len(audios)):
        cmd += ["-map", f"[aout{j}]"]
    enc = pick_encoder("libx264", "h264") or "libx264"
    cmd += ["-c:v", enc, "-preset", "veryfast", "-crf", "18",
            "-c:a", "aac", "-b:a", "192k", str(out)]
    out.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    return out if r.returncode == 0 and out.exists() and out.stat().st_size else None

def _spec_signature(job: Job) -> tuple:
    v = next((x for x in job.streams if x.get("codec_type") == "video"), {})
    return (v.get("codec_name"), v.get("width"), v.get("height"),
            tuple(a.get("codec_name") for a in job.audio_tracks()),
            tuple(s.get("codec_name") for s in job.subtitle_tracks()))

def _chapters_metadata(jobs: list[Job], durations: list[float]) -> str:
    """ffmetadata 章節：每段一個章節，段內原章節一併保留（時間平移）。"""
    lines = [";FFMETADATA1", "title=合併影片"]
    offset = 0.0
    for job, dur in zip(jobs, durations):
        marks = [(0.0, job.label)]
        for ch in job.chapters:
            marks.append((float(ch.get("start_time") or 0),
                          (ch.get("tags") or {}).get("title") or "章節"))
        marks.sort()
        for i, (start, title) in enumerate(marks):
            end = marks[i + 1][0] if i + 1 < len(marks) else dur
            if end <= start:
                continue
            lines += ["[CHAPTER]", "TIMEBASE=1/1000",
                      f"START={int((offset + start) * 1000)}",
                      f"END={int((offset + end) * 1000)}",
                      f"title={title}"]
        offset += dur
    return "\n".join(lines) + "\n"

def merge_jobs(jobs: list[Job], out_dir: Path, preset: str = "universal",
               label: str = "合併影片", fast: bool | None = None,
               progress=None, pro: ProOptions | None = None) -> Result:
    """合併模式：同規格 stream copy 快速合併；唔同規格統一轉碼再合併。
    章節保留（每段一個章節＋段內原章節）。"""
    pro = pro or ProOptions()
    if len(jobs) < 2:
        return Result(jobs[0] if jobs else Job(label, []), None, False,
                      "合併至少要揀兩個標題或檔案。")
    out_dir.mkdir(parents=True, exist_ok=True)
    same_spec = len({_spec_signature(j) for j in jobs}) == 1
    use_fast = same_spec if fast is None else (fast and same_spec)
    ext = ".mkv" if use_fast else PRESETS[preset][1]
    out = unique_path(out_dir / f"{sanitize(label)}{ext}")
    warnings = []
    with tempfile.TemporaryDirectory(prefix="dtv-merge-") as td:
        td = Path(td)
        if use_fast:
            parts = [p for j in jobs for p in j.inputs]
            durations = [j.effective_duration or j.duration for j in jobs]
            warnings.append("同規格快速合併（stream copy，零畫質損失）。")
        else:
            parts, durations = [], []
            sub_pro = ProOptions(**{**pro.__dict__, "record_history": False,
                                    "remove_silence": False})
            for i, job in enumerate(jobs):
                if progress:
                    progress(i / len(jobs), f"合併前統一規格 {i+1}/{len(jobs)}：{job.label}")
                r = convert(job, preset, td, "cpu", None, None, True, sub_pro)
                if not r.ok or not r.output:
                    return Result(job, None, False,
                                  f"合併失敗：第 {i+1} 段「{job.label}」轉換唔成功。{r.message}",
                                  warnings + r.warnings)
                part = r.output
                if part.suffix.lower() == ".mp4":
                    # MP4 直接 concat 會有時間戳空隙，轉 TS 中間檔再合併最穩
                    ts_part = td / f"part{i}.ts"
                    remux = subprocess.run(
                        [FFMPEG, "-hide_banner", "-y", "-i", str(part),
                         "-map", "0", "-c", "copy",
                         "-bsf:v", "h264_mp4toannexb", str(ts_part)],
                        capture_output=True, text=True, timeout=600)
                    if remux.returncode == 0 and ts_part.exists():
                        part = ts_part
                parts.append(part)
                durations.append(float((probe_file(r.output).get("format") or {})
                                       .get("duration") or 0))
            warnings.append("唔同規格已統一轉碼合併。")
        concat = td / "concat.txt"
        concat.write_text("".join(
            "file '%s'\n" % str(p.resolve()).replace("'", "'\\''")
            for p in parts), encoding="utf-8")
        meta = td / "chapters.ffmeta"
        meta.write_text(_chapters_metadata(jobs, durations), encoding="utf-8")
        cmd = [FFMPEG, "-hide_banner", "-y", "-f", "concat", "-safe", "0",
               "-i", str(concat), "-i", str(meta), "-map", "0",
               "-map_metadata", "1", "-c", "copy"]
        if ext == ".mp4":
            cmd += ["-movflags", "+faststart"]
        cmd.append(str(out))
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        if r.returncode != 0 or not out.exists() or not out.stat().st_size:
            # 章節 metadata 唔夾時退回無章節合併，唔好成件事失敗
            r = subprocess.run([FFMPEG, "-hide_banner", "-y", "-f", "concat",
                                "-safe", "0", "-i", str(concat),
                                "-map", "0", "-c", "copy", str(out)],
                               capture_output=True, text=True, timeout=3600)
            warnings.append("章節寫入唔成功，已合併但冇章節。")
    if not out.exists() or not out.stat().st_size:
        return Result(jobs[0], None, False, "合併失敗，詳情見紀錄。", warnings)
    dur = float((probe_file(out).get("format") or {}).get("duration") or 0)
    if pro.record_history:
        record_history({"source": " + ".join(j.label for j in jobs),
                        "label": label, "preset": preset,
                        "output": str(out), "ok": True, "message": out.name})
    if pro.record_collection:
        try:
            add_to_collection({"title": label, "output": str(out), "cover": "",
                               "preset": preset, "duration": dur,
                               "chapters": sum(len(j.chapters) for j in jobs) or len(jobs),
                               "tags": []})
        except Exception:
            pass
    if progress:
        progress(1.0, f"合併完成 {out.name}")
    return Result(jobs[0], out, True,
                  f"{out.name}（{fmt_size(out.stat().st_size)}，{fmt_duration(dur)}）",
                  warnings)

def estimate_animated_size(seconds: float, width: int, fps: int,
                           fmt: str = "gif") -> int:
    """動圖大小粗估（bytes）：畀用戶轉之前有個概念，唔係保證。"""
    per_frame = width * (width * 9 // 16) * (0.09 if fmt == "gif" else 0.045)
    return int(seconds * fps * per_frame)

def export_animated(job: Job, out_dir: Path, fmt: str = "gif",
                    width: int = 480, fps: int = 12) -> Result:
    """片段匯出 GIF/WebP 動圖（用 job.start/end 揀片段，預設頭 5 秒）。"""
    if not FFMPEG or not job.inputs:
        return Result(job, None, False, "未有轉換引擎。")
    fmt = fmt.lower()
    if fmt not in ("gif", "webp"):
        return Result(job, None, False, f"唔支援嘅動圖格式：{fmt}")
    start = job.start or 0.0
    end = job.end if job.end > start else min(start + 5, job.duration or start + 5)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = unique_path(out_dir / f"{sanitize(job.label)}.{fmt}")
    vf = f"fps={fps},scale={width}:-2:flags=lanczos"
    if fmt == "gif":
        vf += ",split[a][b];[a]palettegen[p];[b][p]paletteuse"
    cmd = [FFMPEG, "-hide_banner", "-y", "-ss", str(start),
           "-i", str(job.inputs[0]), "-t", str(end - start),
           "-vf", vf, "-an"]
    if fmt == "webp":
        cmd += ["-c:v", "libwebp_anim", "-loop", "0", "-q:v", "75"]
    cmd.append(str(out))
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0 or not out.exists() or not out.stat().st_size:
        return Result(job, None, False, f"{fmt.upper()} 匯出失敗。")
    est = estimate_animated_size(end - start, width, fps, fmt)
    return Result(job, out, True,
                  f"{out.name}（{fmt_size(out.stat().st_size)}，預估約 {fmt_size(est)}）")

def export_audio_tracks(job: Job, out_dir: Path, fmt: str = "mp3") -> list[Path]:
    """音訊工具：每條音軌分軌匯出一個檔。"""
    made = []
    if not FFMPEG or not job.inputs:
        return made
    out_dir.mkdir(parents=True, exist_ok=True)
    codec = {"mp3": (pick_encoder("libmp3lame", "mp3") or "libmp3lame", ["-q:a", "2"]),
             "m4a": ("aac", ["-b:a", "192k"]),
             "flac": ("flac", [])}.get(fmt, ("aac", ["-b:a", "192k"]))
    for n, track in enumerate(job.audio_tracks(), 1):
        lang = (track.get("tags") or {}).get("language") or f"track{n}"
        out = unique_path(out_dir / f"{sanitize(job.label)}_音軌{n}_{lang}.{fmt}")
        cmd = [FFMPEG, "-hide_banner", "-y", "-i", str(job.inputs[0])]
        if job.start:
            cmd += ["-ss", str(job.start)]
        if job.end > job.start:
            cmd += ["-t", str(job.end - job.start)]
        cmd += ["-map", f"0:{track['index']}", "-vn", "-c:a", codec[0]] \
            + codec[1] + [str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if r.returncode == 0 and out.exists() and out.stat().st_size:
            made.append(out)
    return made

def waveform_png(job: Job, out: Path, width: int = 1200,
                 height: int = 240) -> Path | None:
    """音訊波形圖匯出 PNG（第一條音軌）。"""
    if not FFMPEG or not job.inputs or not job.audio_tracks():
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [FFMPEG, "-hide_banner", "-y", "-i", str(job.inputs[0]),
           "-filter_complex",
           f"[0:{job.audio_tracks()[0]['index']}]showwavespic="
           f"s={width}x{height}:colors=0x0e7490[wave]",
           "-map", "[wave]", "-frames:v", "1", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return out if r.returncode == 0 and out.exists() and out.stat().st_size else None

def _default_disc_roots() -> list[Path]:
    system = platform.system()
    if system == "Windows":
        return [Path(f"{c}:\\") for c in "DEFGHIJKLMNOPQRSTUVWXYZ"]
    if system == "Darwin":
        base = Path("/Volumes")
        return sorted(base.iterdir()) if base.is_dir() else []
    roots = []
    for base in (Path("/media") / os.environ.get("USER", ""),
                 Path("/run/media") / os.environ.get("USER", ""),
                 Path("/mnt")):
        if base.is_dir():
            roots += [p for p in sorted(base.iterdir()) if p.is_dir()]
    return roots

def find_disc_sources(roots: list[Path] | None = None) -> list[Path]:
    """搵已掛載嘅光碟（有 VIDEO_TS/MPEGAV/BDMV 嘅位置）。"""
    found = []
    for root in (roots if roots is not None else _default_disc_roots()):
        try:
            if root.is_dir() and any(
                    _find_child_dir(root, name)
                    for name in ("VIDEO_TS", "MPEGAV", "BDMV")):
                found.append(root)
        except Exception:
            continue
    return found

class DiscWatcher:
    """光碟插入偵測：定時 poll，回傳新出現嘅光碟（唔自動轉換）。"""
    def __init__(self, roots: list[Path] | None = None):
        self.roots = roots
        self.seen = {str(p) for p in find_disc_sources(roots)}
    def poll(self) -> list[Path]:
        now = find_disc_sources(self.roots)
        new = [p for p in now if str(p) not in self.seen]
        self.seen = {str(p) for p in now}
        return new

# ---------------------------------------------------------------- CLI
def run_cli(args) -> int:
    sources = args.source if isinstance(args.source, list) else [args.source]
    if getattr(args, "resume", ""):
        items = load_queue(Path(args.resume))
        if not items:
            print("佇列檔案冇待續跑項目。", file=sys.stderr)
            return 2
        print(f"續跑佇列：{len(items)} 項（已完成自動跳過）")
        run_queue(items, Path(args.resume),
                  lambda f, m: print(f"\r{m:<70}", end="", flush=True),
                  pro=pro_from_args(args))
        print()
        for i in items:
            print(f"  {'✓' if i.status=='done' else '✗'} {i.source}：{i.message}")
        completion_actions(Path(args.output).expanduser() if args.output else Path.home()/"Videos"/"DiscToVideo", pro_from_args(args), "批量佇列完成")
        return 0 if all(i.status == "done" for i in items) else 1
    if getattr(args, "merge", False):
        try:
            require_ffmpeg()
            all_jobs = []
            for src in sources:
                all_jobs += discover(Path(src))
        except Exception as e:
            print(f"錯誤：{e}", file=sys.stderr)
            return 2
        if getattr(args, "main_only", False) and len(sources) > 1:
            all_jobs = [max(discover(Path(src)), key=lambda j: j.duration)
                        for src in sources]
        apply_track_choices(all_jobs, args)
        out_dir = Path(args.output).expanduser() if args.output else Path.home() / "Videos" / "DiscToVideo"
        r = merge_jobs(all_jobs, out_dir, args.preset, args.merge_label,
                       progress=lambda f, m: print(f"\r{m:<70}", end="", flush=True),
                       pro=pro_from_args(args))
        print()
        for w in r.warnings:
            print(f"  注意：{w}")
        print(("  ✓ " if r.ok else "  ✗ ") + r.message)
        return 0 if r.ok else 1
    if len(sources) > 1 or getattr(args, "queue_file", ""):
        qf = Path(args.queue_file) if args.queue_file else QUEUE_FILE
        items = [QueueItem(source=src, preset=args.preset,
                           output=args.output or "", audio=args.audio,
                           subtitle=args.subtitle,
                           subtitle_mode=args.subtitle_mode,
                           smooth=not args.no_smooth, hw=args.hw)
                 for src in sources]
        save_queue(items, qf)
        print(f"批量佇列 {len(items)} 項，狀態存喺 {qf}（中斷可 --resume 續跑）")
        run_queue(items, qf,
                  lambda f, m: print(f"\r{m:<70}", end="", flush=True),
                  pro=pro_from_args(args))
        print()
        for i in items:
            print(f"  {'✓' if i.status=='done' else '✗'} {i.source}：{i.message}")
        completion_actions(Path(args.output).expanduser() if args.output else Path.home()/"Videos"/"DiscToVideo", pro_from_args(args), "批量佇列完成")
        return 0 if all(i.status == "done" for i in items) else 1
    try:
        require_ffmpeg()
        jobs = discover(Path(sources[0]))
    except Exception as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 2
    print(f"偵測到 {len(jobs)} 個標題：")
    for i, j in enumerate(jobs, 1):
        print(f"  {i}. {j.label}  [{j.summary}]  來源 {fmt_size(j.size)}")
        for line in chapter_lines(j):
            print(f"       {line}")
        if getattr(args, "thumbnails", ""):
            thumb = extract_thumbnail(j, Path(args.thumbnails) / f"{sanitize(j.label)}.jpg")
            print(f"       縮圖：{thumb if thumb else '抽唔到'}")
        for n, t in enumerate(j.audio_tracks(), 1):
            print(f"       {track_label(t, n)}")
        for n, t in enumerate(j.subtitle_tracks(), 1):
            print(f"       {track_label(t, n)}")
    apply_track_choices(jobs, args)
    for j in jobs:
        if getattr(args, "clip_start", "") or getattr(args, "clip_end", ""):
            apply_clip(j, args.clip_start, args.clip_end)
    out_dir_tools = Path(args.output).expanduser() if args.output else Path.home() / "Videos" / "DiscToVideo"
    if getattr(args, "upload_guide", ""):
        job = max(jobs, key=lambda j: j.duration)
        guide = upload_guide(args.upload_guide, job.label,
                             filename=f"{sanitize(job.label)}.mp4",
                             size_mb=estimate_output_size(job, args.preset) / 1048576,
                             lang=args.lang)
        print(f"平台：{guide['name']}  私隱預設：{guide['privacy_default']}")
        print("\n".join(guide["steps"]))
        meta = guide["metadata"]
        print(f"\n標題：{meta['title']}\n說明：{meta['description']}"
              f"\n標籤：{', '.join(meta['tags'])}")
        for w in guide["warnings"]:
            print(f"⚠️ {w}")
        print(tr("upload_hint", args.lang))
        return 0
    if getattr(args, "preview_clip", 0) or getattr(args, "preview_frames", 0):
        job = max(jobs, key=lambda j: j.duration)
        if args.preview_clip:
            clip = make_preview_clip(
                job, out_dir_tools / f"{sanitize(job.label)}_預覽.mp4",
                seconds=args.preview_clip)
            print(f"  ✓ 預覽片段：{clip}" if clip else "  ✗ 預覽片段抽唔到")
            if not clip:
                return 1
        if args.preview_frames:
            made = preview_frames(job, out_dir_tools / "預覽畫面",
                                  count=args.preview_frames)
            for f in made:
                print(f"  ✓ 預覽畫面：{f}")
            if not made:
                return 1
        return 0
    if getattr(args, "chapter_menu", False):
        job = max(jobs, key=lambda j: j.duration)
        out_html = export_chapter_menu(
            job, out_dir_tools / f"{sanitize(job.label)}_章節選單.html",
            lang=args.lang)
        print(f"  ✓ 章節選單：{out_html}")
        return 0
    if getattr(args, "silence_report", False):
        for j in jobs:
            found = detect_silences(j, min_seconds=args.silence_min)
            print(tr("silence_found", args.lang).format(count=len(found))
                  if found else tr("silence_none", args.lang))
            for a, b in found:
                print(f"  靜音 {fmt_duration(a)} → {fmt_duration(b)}（{b-a:.1f} 秒）")
        return 0
    if getattr(args, "gif", False) or getattr(args, "webp", False):
        fmt = "gif" if args.gif else "webp"
        r = export_animated(jobs[0], out_dir_tools, fmt, args.anim_width, args.anim_fps)
        print(("  ✓ " if r.ok else "  ✗ ") + r.message)
        return 0 if r.ok else 1
    if getattr(args, "audio_tracks", False):
        made = export_audio_tracks(jobs[0], out_dir_tools)
        for m in made:
            print(f"  ✓ {m.name}")
        return 0 if made else 1
    if getattr(args, "waveform", False):
        out_png = waveform_png(jobs[0], out_dir_tools / f"{sanitize(jobs[0].label)}_波形.png")
        print(f"  ✓ {out_png}" if out_png else "  ✗ 波形圖匯出失敗")
        return 0 if out_png else 1
    if getattr(args, "min_minutes", 0):
        jobs = [j for j in jobs if j.duration >= args.min_minutes * 60] or jobs
    if getattr(args, "main_only", False) and jobs:
        jobs = [max(jobs, key=lambda j: j.duration)]
        print(f"只轉主片（最長標題）：{jobs[0].label}")
    if getattr(args, "preflight", False) or args.list:
        report = preflight(jobs, args.preset,
                           Path(args.output).expanduser() if args.output
                           else Path.home() / "Videos" / "DiscToVideo",
                           pro_from_args(args), args.hw)
        print(preflight_full_text(report, getattr(args, "lang", "zh-Hant")))
        print(preflight_simple_text(report, getattr(args, "lang", "zh-Hant")))
        if args.preflight and not args.yes:
            return 0
    if args.list:
        return 0
    out_dir = Path(args.output).expanduser() if args.output else Path.home() / "Videos" / "DiscToVideo"
    print(f"預設：{PRESETS[args.preset][0]} → {out_dir}")
    if not args.yes and sys.stdin.isatty():
        if input("開始轉換？[Enter]=開始，n=取消 ").strip().lower() == "n":
            return 0
    ok = 0
    for job in jobs:
        def prog(frac, msg):
            print(f"\r{msg:<70}", end="", flush=True)
            if frac >= 1.0:
                print()
        r = convert(job, args.preset, out_dir, args.hw, prog, smooth=not args.no_smooth, pro=pro_from_args(args))
        for w in r.warnings:
            print(f"  注意：{w}")
        print(("  ✓ " if r.ok else "  ✗ ") + r.message)
        ok += r.ok
    print(f"完成 {ok}/{len(jobs)}。")
    completion_actions(out_dir, pro_from_args(args), f"轉換完成 {ok}/{len(jobs)}")
    if getattr(args, "eject", False) and ok:
        eject_disc()
    return 0 if ok == len(jobs) else 1

def eject_disc() -> None:
    try:
        if platform.system() == "Darwin":
            subprocess.Popen(["drutil", "eject"])
        elif platform.system() == "Windows":
            subprocess.Popen(["powershell", "-Command",
                              "(New-Object -ComObject Shell.Application).Namespace(17).Items() | "
                              "Where-Object {$_.Type -eq 'CD Drive'} | ForEach-Object {$_.InvokeVerb('Eject')}"])
        else:
            subprocess.Popen(["eject"])
    except Exception:
        pass

def pro_from_args(args) -> ProOptions:
    pro = ProOptions(
        quality=args.quality, speed=args.speed,
        target_size_mb=args.target_size, crop=args.crop,
        denoise=args.denoise, sharpen=args.sharpen,
        brightness=args.brightness, contrast=args.contrast,
        saturation=args.saturation, rotate=args.rotate,
        max_height=args.max_height, fps=args.fps,
        loudnorm=args.loudnorm, audio_gain_db=args.audio_gain,
        downmix=args.downmix, audio_delay_ms=args.audio_delay,
        split_chapters=args.split_chapters,
        preview_seconds=args.preview,
        verify=(args.verify or not getattr(args, 'no_verify', False)),
        thumbnail=args.thumbnail, meta_title=args.meta_title or "",
        meta_year=args.meta_year or "", meta_genre=args.meta_genre or "",
        filename_template=args.filename_template,
        export_subtitles=args.export_subtitles, auto_cover=args.auto_cover,
        embed_cover=args.embed_cover, open_when_done=args.open_when_done,
        notify_when_done=not args.no_notify, sound_when_done=args.done_sound,
        remove_silence=getattr(args, "remove_silence", False),
        silence_min_seconds=getattr(args, "silence_min", 1.0),
        sub_style=getattr(args, "sub_style", "large"),
        sub_font_size=getattr(args, "sub_font_size", 0),
        sub_color=getattr(args, "sub_color", ""),
        sub_bg=getattr(args, "sub_bg", ""),
        sub_position=getattr(args, "sub_position", ""),
        sub_offset=getattr(args, "sub_offset", 0.0))
    # 自訂預設覆蓋（CLI 明確參數優先過預設值嘅簡化處理：預設填未指定項）
    custom = getattr(args, "custom_preset", "")
    if custom:
        try:
            _base, pro = apply_custom_preset(custom, pro)
        except Exception:
            pass
    return pro

# ---------------------------------------------------------------- GUI

# ---------------------------------------------------------------- v2.4 無障礙/自訂預設/診斷/ETA/批次改名
FONT_SCALES = ("standard", "large", "extra")

def normalize_font_scale(value, mode: str = "normal") -> str:
    """字體三檔；普通模式預設大字（長者友善），進階預設標準。"""
    if value in FONT_SCALES:
        return value
    return "large" if normalize_mode(mode) == "normal" else "standard"

def font_sizes(scale: str, mode: str = "normal") -> dict:
    """回傳各元素字體大小（pt），普通模式再放大一級。"""
    base = {"standard": 11, "large": 14, "extra": 18}[normalize_font_scale(scale, mode)]
    bump = 2 if normalize_mode(mode) == "normal" else 0
    return {"body": base + bump, "title": base + 9 + bump,
            "button": base + 4 + bump, "card": base + 3 + bump,
            "small": max(base - 1, 10)}

def theme_colors(high_contrast: bool) -> dict:
    """高對比配色（黑底白字黃重點）/ 一般配色。"""
    if high_contrast:
        return {"bg": "#000000", "fg": "#ffffff", "muted": "#e8e8e8",
                "accent": "#ffd400", "on_accent": "#000000", "button_bg": "#000000",
                "button_fg": "#ffffff", "focus": "#ffd400"}
    return {"bg": "#f7f7f7", "fg": "#1a1a1a", "muted": "#555555",
            "accent": "#cffafe", "on_accent": "#1a1a1a", "button_bg": "#ffffff",
            "button_fg": "#1a1a1a", "focus": "#0e7490"}

def animation_enabled(cfg: dict) -> bool:
    """減少動畫開咗就唔播任何閃爍/不定進度動畫。"""
    return not bool((cfg or {}).get("reduce_motion", False))

SHORTCUTS = {"start": "<Control-Return>", "cancel": "<Escape>",
             "toggle_mode": "<Control-m>", "open_source": "<Control-o>",
             "mode_normal": "<Control-Key-1>", "mode_advanced": "<Control-Key-2>"}

def focus_order(mode: str) -> list[str]:
    """鍵盤 Tab 焦點順序：由上而下、由左至右，開始掣喺最後一步。"""
    if normalize_mode(mode) == "normal":
        return ["language", "mode_toggle", "font_size", "pick_disc",
                "pick_file", "preset_cards", "output", "start", "cancel"]
    return ["language", "mode_toggle", "font_size", "source", "pick_folder",
            "pick_file", "output", "titles", "tracks", "presets", "accel",
            "smooth", "start", "add_queue", "cancel", "pro", "about"]

def announce_status(state: str, lang: str = "zh-Hant") -> str:
    """朗讀友善狀態句（螢幕閱讀器/狀態列用完整句子，唔用術語）。"""
    key = {"ready": "announce_ready", "running": "announce_running",
           "done": "announce_done", "failed": "announce_failed"}.get(state, "announce_ready")
    return tr(key, lang)

class ProgressEstimator:
    """EWMA 平滑速度估計剩餘時間，唔會因瞬時波動跳嚟跳去。"""
    def __init__(self, alpha: float = 0.3):
        self.alpha = alpha
        self._speed = None      # 每秒進度比例
        self._last_t = None
        self._last_p = 0.0
    def update(self, progress: float, now: float) -> None:
        progress = min(max(progress, 0.0), 1.0)
        if self._last_t is not None and now > self._last_t and progress > self._last_p:
            inst = (progress - self._last_p) / (now - self._last_t)
            self._speed = inst if self._speed is None else (
                self.alpha * inst + (1 - self.alpha) * self._speed)
        self._last_t, self._last_p = now, progress
    def eta_seconds(self, progress: float) -> float | None:
        if not self._speed or progress >= 1.0:
            return 0.0 if progress >= 1.0 else None
        return (1.0 - progress) / self._speed
    def eta_text(self, progress: float, lang: str = "zh-Hant") -> str:
        eta = self.eta_seconds(progress)
        eta_str = "—" if eta is None else fmt_duration(eta)
        return tr("eta_text", lang).format(pct=int(progress * 100), eta=eta_str)

def diagnose_failure(log_tail: str, lang: str = "zh-Hant") -> list[dict]:
    """失敗自動診斷：回傳 [{code, suggestion}]，簡單語言＋下一步建議。"""
    low = (log_tail or "").lower()
    rules = [
        ("space", ("no space left", "disk full", "not enough space")),
        ("permission", ("permission denied", "access is denied", "read-only")),
        ("encrypted", ("css", "aacs", "encrypted", "invalid data",
                       "could not find codec parameters", "moov atom not found")),
        ("scratched", ("input/output error", "read error", "crc error",
                       "error while decoding", "corrupt")),
        ("codec", ("unknown encoder", "encoder not found", "no such filter",
                   "device creation failed", "hwaccel")),
    ]
    found = [{"code": code, "suggestion": tr("diag_" + code, lang)}
             for code, keys in rules if any(k in low for k in keys)]
    return found or [{"code": "unknown", "suggestion": tr("diag_unknown", lang)}]

PRESETS_FILE = Path.home() / ".disc2video" / "presets.json"

def _preset_store(path: Path | None = None) -> dict:
    path = path or PRESETS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_custom_preset(name: str, base_preset: str, options: dict,
                       path: Path | None = None) -> dict:
    """儲存自訂預設（基於內置預設＋專業參數），可分享。"""
    name = sanitize(name).strip()
    if not name:
        raise ValueError("預設名唔可以空白")
    if base_preset not in PRESETS:
        raise ValueError(f"未知基本預設：{base_preset}")
    allowed = {"quality", "speed", "target_size_mb", "max_height", "loudnorm",
               "downmix", "filename_template", "sub_style"}
    clean = {k: v for k, v in (options or {}).items() if k in allowed}
    store = _preset_store(path)
    store[name] = {"base": base_preset, "options": clean}
    path = path or PRESETS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    return store[name]

def list_custom_presets(path: Path | None = None) -> dict:
    return _preset_store(path)

def apply_custom_preset(name: str, pro: "ProOptions | None" = None,
                        path: Path | None = None) -> tuple[str, "ProOptions"]:
    """套用自訂預設：回傳 (基本預設, 已填好嘅 ProOptions)。"""
    entry = _preset_store(path).get(name)
    if not entry:
        raise ValueError(f"搵唔到自訂預設：{name}")
    pro = pro or ProOptions()
    for k, v in entry.get("options", {}).items():
        if hasattr(pro, k):
            setattr(pro, k, v)
    return entry["base"], pro

def export_presets(out_path: Path, path: Path | None = None) -> Path:
    """匯出預設分享檔（唔含任何個人路徑）。"""
    payload = {"app": "DiscToVideo", "kind": "custom-presets",
               "version": VERSION, "presets": _preset_store(path)}
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    return out_path

def import_presets(in_path: Path, path: Path | None = None) -> list[str]:
    """匯入分享檔預設（同名覆蓋），回傳匯入名稱清單。"""
    payload = json.loads(Path(in_path).read_text(encoding="utf-8"))
    incoming = payload.get("presets", payload) if isinstance(payload, dict) else {}
    store = _preset_store(path)
    added = []
    for name, entry in incoming.items():
        if isinstance(entry, dict) and entry.get("base") in PRESETS:
            store[sanitize(name)] = {"base": entry["base"],
                                     "options": entry.get("options", {})}
            added.append(sanitize(name))
    path = path or PRESETS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    return added

def batch_rename(paths: list[Path], template: str, start: int = 1,
                 dry_run: bool = False) -> list[tuple[Path, Path]]:
    """批次改名規則：{n} {n:03d} {name} {ext}；唔覆寫現有檔。"""
    results = []
    for i, src in enumerate(paths):
        n = start + i
        try:
            stem = template.format(n=n, name=src.stem, ext=src.suffix.lstrip("."))
        except (KeyError, IndexError, ValueError):
            stem = f"{src.stem}_{n}"
        dest = unique_path(src.with_name(sanitize(stem) + src.suffix)) \
            if not dry_run else src.with_name(sanitize(stem) + src.suffix)
        if not dry_run and dest != src:
            src.rename(dest)
        results.append((src, dest))
    return results

# ---------------------------------------------------------------- v2.6 字幕翻譯引導/收藏目錄/章節選單
# 原則：AI Key 由用戶本人申請同輸入，只存本機（權限保護），唔上傳後端，
# 費用自付明示；冇 Key 誠實降級，唔假裝翻譯咗。測試用 mock transport，
# 唔會真連外部 API。
AI_KEY_FILE = CONFIG_DIR / "ai_keys.json"
AI_KEY_SLOTS = 5  # 最多 5 個槽位（含本地免 Key 槽位）
# tier: local=本地免費唔上傳 / free=雲端免費額度 / paid=付費可選明示收費 / custom
AI_TIER_ORDER = {"local": 0, "free": 1, "paid": 2, "custom": 3}
AI_PROVIDERS = {
    "ollama": {"name": "Ollama（本地，唔使 Key）", "tier": "local",
               "base_url": "http://localhost:11434/v1", "model": "qwen2.5",
               "signup_url": "https://ollama.com/download", "needs_key": False,
               "cost": "完全免費，用自己電腦算力；要自己安裝同下載模型",
               "privacy": "全本機處理，字幕唔出呢部電腦（私隱最好）",
               "best_for": "私隱優先、唔想畀錢、最易上手",
               "hardware": "建議 8GB RAM 起（細模型）；16GB 較順，唔一定要顯示卡",
               "model_size": "qwen2.5 7B 約 4.7GB；細啲可用 qwen2.5:3b 約 1.9GB",
               "setup": "安裝後開終端機執行：ollama pull qwen2.5（下載模型，只需一次）"},
    "lmstudio": {"name": "LM Studio（本地，唔使 Key）", "tier": "local",
               "base_url": "http://localhost:1234/v1", "model": "local-model",
               "signup_url": "https://lmstudio.ai/download", "needs_key": False,
               "cost": "完全免費，用自己電腦算力；圖形介面揀模型下載",
               "privacy": "全本機處理，字幕唔出呢部電腦（私隱最好）",
               "best_for": "唔想打指令、想圖形介面揀模型",
               "hardware": "建議 8GB RAM 起（細模型）；16GB 較順，Apple Silicon 或顯示卡更快",
               "model_size": "7B 量化模型約 4–5GB；3B 約 2GB",
               "setup": "安裝後喺程式內搜尋下載模型，Developer 分頁開啟本機伺服器（Start Server）"},
    "jan": {"name": "Jan（本地，唔使 Key）", "tier": "local",
               "base_url": "http://localhost:1337/v1", "model": "local-model",
               "signup_url": "https://jan.ai/download", "needs_key": False,
               "cost": "完全免費開源，用自己電腦算力",
               "privacy": "全本機處理，字幕唔出呢部電腦（私隱最好）",
               "best_for": "開源圖形介面、私隱優先",
               "hardware": "建議 8GB RAM 起（細模型）；16GB 較順",
               "model_size": "7B 量化模型約 4–5GB；3B 約 2GB",
               "setup": "安裝後下載模型，Settings → Local API Server → Start Server"},
    "gpt4all": {"name": "GPT4All（本地，唔使 Key）", "tier": "local",
               "base_url": "http://localhost:4891/v1", "model": "local-model",
               "signup_url": "https://www.nomic.ai/gpt4all", "needs_key": False,
               "cost": "完全免費開源，舊電腦 CPU 都行到細模型",
               "privacy": "全本機處理，字幕唔出呢部電腦（私隱最好）",
               "best_for": "舊電腦、CPU 運行",
               "hardware": "建議 8GB RAM 起；CPU 運行較慢，細模型較實際",
               "model_size": "3B 模型約 2GB；7B 約 4–5GB",
               "setup": "安裝後下載模型，Settings 開啟 Local API Server（預設關閉，要手動開）"},
    "llamacpp": {"name": "llama.cpp（本地，唔使 Key）", "tier": "local",
               "base_url": "http://localhost:8080/v1", "model": "local-model",
               "signup_url": "https://github.com/ggml-org/llama.cpp", "needs_key": False,
               "cost": "完全免費開源，進階用戶自己起伺服器",
               "privacy": "全本機處理，字幕唔出呢部電腦（私隱最好）",
               "best_for": "進階用戶、想完全控制",
               "hardware": "建議 8GB RAM 起（細模型）；有顯示卡可加速",
               "model_size": "GGUF 7B Q4 約 4.1GB；3B 約 1.9GB",
               "setup": "下載 llama.cpp 後執行：llama-server -m 模型.gguf --port 8080"},
    "groq": {"name": "Groq（雲端免費額度）", "tier": "free",
               "base_url": "https://api.groq.com/openai/v1",
               "model": "openai/gpt-oss-120b",
               "signup_url": "https://console.groq.com/keys", "needs_key": True,
               "cost": "有免費計劃（唔綁卡，額度同模型以官網為準）；升級付費先要付款方式",
               "privacy": "字幕文字會傳去 Groq 處理",
               "best_for": "免費額度、速度快、唔想裝本地模型"},
    "openrouter": {"name": "OpenRouter 免費模型（雲端）", "tier": "free",
               "base_url": "https://openrouter.ai/api/v1", "model": "openrouter/free",
               "signup_url": "https://openrouter.ai/keys", "needs_key": True,
               "cost": "免費模型唔綁卡（每日額度以官網為準）；付費模型可選並明示收費",
               "privacy": "字幕文字經 OpenRouter 傳去所選模型供應商",
               "best_for": "一個 Key 試多個免費模型"},
    "qwen": {"name": "通義千問 Qwen（阿里雲，付費可選）", "tier": "paid",
             "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
             "model": "qwen-turbo", "signup_url": "https://bailian.console.aliyun.com/",
             "needs_key": True,
             "cost": "付費可選：按用量收費（間中有免費額度活動，以官網為準），申請前先睇收費",
             "privacy": "字幕文字會傳去阿里雲處理",
             "best_for": "簡繁中文強、大中華用戶"},
    "deepseek": {"name": "DeepSeek（付費可選）", "tier": "paid",
                 "base_url": "https://api.deepseek.com/v1",
                 "model": "deepseek-chat", "signup_url": "https://platform.deepseek.com/api_keys",
                 "needs_key": True,
                 "cost": "付費可選：按用量收費，通常較平；價錢以官網為準",
                 "privacy": "字幕文字會傳去 DeepSeek 處理",
                 "best_for": "付費入面預算優先、中文唔錯"},
    "openai": {"name": "OpenAI（付費可選）", "tier": "paid",
               "base_url": "https://api.openai.com/v1",
               "model": "gpt-4o-mini", "signup_url": "https://platform.openai.com/api-keys",
               "needs_key": True,
               "cost": "付費可選：按用量收費，細模型平；價錢以官網為準",
               "privacy": "字幕文字會傳去 OpenAI 處理",
               "best_for": "質素穩定、文件齊全"},
    "custom": {"name": "自訂（OpenAI 相容 API）", "tier": "custom",
               "base_url": "", "model": "",
               "signup_url": "", "needs_key": False,
               "cost": "視乎你嘅供應商（自架伺服器可以完全免費同本機）",
               "privacy": "字幕文字會傳去你填嘅伺服器；填 localhost 就係全本機",
               "best_for": "已有公司/自架 API"},
}
AI_LANG_NAMES = {"zh-Hant": "繁體中文（香港用字）", "zh-Hans": "简体中文",
                 "en": "English"}

def ai_provider_tier(provider: str) -> str:
    return AI_PROVIDERS.get(provider, {}).get("tier", "custom")

def ai_needs_key(provider: str) -> bool:
    return bool(AI_PROVIDERS.get(provider, {}).get("needs_key", True))

def recommend_ai_providers(use_case: str = "subtitle", budget: str = "low",
                           privacy: str = "normal") -> list[str]:
    """免費優先推薦：本地免費唔上傳 → 雲端免費額度 → 付費可選（明示收費）。
    私隱敏感只推本地＋自訂本機；只推薦，帳號由用戶本人申請。"""
    local = ["ollama", "lmstudio", "jan", "gpt4all", "llamacpp"]
    free = ["groq", "openrouter"]
    paid = ["deepseek", "qwen", "openai"]
    if privacy == "high":
        return local + ["custom"]
    if budget == "free":
        return local + free
    if budget == "quality":
        return local + free + ["openai", "qwen", "deepseek"]
    return local + free + paid

def ai_provider_guide(budget: str = "low", privacy: str = "normal",
                      lang: str = "zh-Hant") -> list[dict]:
    """結構化引導清單（GUI/CLI 共用）：含層級、硬件、模型大小、收費明示。"""
    tier_keys = {"local": "ai_tier_local", "free": "ai_tier_free",
                 "paid": "ai_tier_paid", "custom": "ai_tier_custom"}
    out = []
    for k in recommend_ai_providers(budget=budget, privacy=privacy):
        info = AI_PROVIDERS[k]
        out.append({"provider": k, "name": info["name"], "tier": info["tier"],
                    "tier_label": tr(tier_keys[info["tier"]], lang),
                    "needs_key": ai_needs_key(k), "cost": info["cost"],
                    "privacy": info["privacy"], "best_for": info["best_for"],
                    "hardware": info.get("hardware", ""),
                    "model_size": info.get("model_size", ""),
                    "base_url": info["base_url"], "model": info["model"],
                    "signup_url": info["signup_url"]})
    return out

def ai_signup_steps(provider: str, lang: str = "zh-Hant") -> list[str]:
    """逐步引導清單（用戶本人申請/安裝，程式唔代辦、唔收密碼）。
    本地：安裝→下載模型→開本機伺服器→測試；雲端：免費額度優先、付費明示。"""
    info = AI_PROVIDERS.get(provider)
    if not info:
        return [f"未知供應商：{provider}"]
    if info["tier"] == "local":
        return [f"1. 去官方頁下載安裝 {info['name']}（免費）：{info['signup_url']}",
                f"2. {info['setup']}。",
                f"3. 模型大小：{info['model_size']}（下載一次，之後離線都用得）。",
                f"4. 硬件要求：{info['hardware']}。",
                "5. 返嚟呢度揀呢個供應商槽位，唔使填 Key，撳「測試連線」。",
                "6. 私隱最好：字幕全程喺你部電腦處理，完全唔上傳，唔使帳號、唔使畀錢。"]
    if info["tier"] == "free":
        return [f"1. 開申請頁（{info['name']}）：{info['signup_url']}",
                "2. 用你自己嘅電郵註冊/登入（唔好喺 DiscToVideo 入帳號密碼）。",
                "3. 先用免費額度，唔綁卡；如頁面要求綁卡先用得，停低改用本地免費 AI。",
                "4. 喺 API Keys 頁面建立新 Key，複製一次（通常只顯示一次）。",
                "5. 返嚟 DiscToVideo 進階模式「字幕翻譯引導」，貼入 Key 槽位儲存，"
                "撳「測試連線」確認。",
                f"6. 費用：{info['cost']}。額度用完程式會自動保留原文字幕，唔會彈付費升級。",
                f"7. 私隱：{info['privacy']}；敏感內容請改用本地 AI（Ollama／LM Studio 等）。"]
    return [f"1. 開申請頁（{info['name']}）：{info['signup_url']}",
            "2. 用你自己嘅電郵註冊/登入（唔好喺 DiscToVideo 入帳號密碼）。",
            "3. 呢個係付費可選：先睇清楚收費同用量上限，建議設定每月用量上限防超支；"
            "唔想畀錢請改用本地免費 AI 或雲端免費額度。",
            "4. 喺 API Keys 頁面建立新 Key，複製一次（通常只顯示一次）。",
            "5. 返嚟 DiscToVideo 進階模式「字幕翻譯引導」，貼入 Key 槽位儲存，"
            "撳「測試連線」確認。",
            f"6. 費用：{info['cost']}；由你嘅供應商帳戶支付，DiscToVideo 唔經手。",
            f"7. 私隱：{info['privacy']}；敏感內容請考慮本地 AI 本機模式。"]

def guess_ai_provider(api_key: str) -> str:
    """由 Key 前綴估計供應商（只作填表方便，估唔到回傳空）。"""
    key = (api_key or "").strip()
    if key.startswith("sk-or-"):
        return "openrouter"
    if key.startswith("sk-"):
        return "openai"
    return ""

def mask_key(api_key: str) -> str:
    key = (api_key or "").strip()
    if not key:
        return ""
    return (key[:3] + "…" + key[-2:]) if len(key) > 6 else "•••"

def load_ai_slots(path: Path | None = None) -> dict:
    try:
        data = json.loads((path or AI_KEY_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def _write_ai_slots(data: dict, path: Path | None = None) -> Path:
    target = path or AI_KEY_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target.parent, 0o700)
    except Exception:
        pass
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    tmp.replace(target)
    try:
        os.chmod(target, 0o600)
    except Exception:
        pass
    return target

def save_ai_slot(slot: int, provider: str, api_key: str = "",
                 base_url: str = "", model: str = "",
                 path: Path | None = None) -> dict:
    """儲存槽位（最多 5 個，含本地免 Key）。Key 只存本機權限保護檔案，唔上傳。"""
    if not 1 <= int(slot) <= AI_KEY_SLOTS:
        raise ValueError(f"槽位要 1–{AI_KEY_SLOTS}。")
    if provider not in AI_PROVIDERS:
        raise ValueError(f"未知供應商：{provider}")
    info = AI_PROVIDERS[provider]
    if ai_needs_key(provider) and not (api_key or "").strip():
        raise ValueError("呢個供應商需要 API Key（本地 AI 先唔使 Key）。")
    data = load_ai_slots(path)
    entry = {"provider": provider, "api_key": (api_key or "").strip(),
             "base_url": (base_url or info["base_url"]).rstrip("/"),
             "model": model or info["model"]}
    if provider == "custom" and not entry["base_url"]:
        raise ValueError("自訂供應商要填 Base URL。")
    data[str(int(slot))] = entry
    _write_ai_slots(data, path)
    return ai_slot_status(path)[str(int(slot))]

def delete_ai_slot(slot: int, path: Path | None = None) -> bool:
    data = load_ai_slots(path)
    if str(int(slot)) in data:
        del data[str(int(slot))]
        _write_ai_slots(data, path)
        return True
    return False

def ai_slot_status(path: Path | None = None) -> dict:
    """槽位狀態（唔回傳完整 Key，只回遮罩）。"""
    data = load_ai_slots(path)
    out = {}
    for i in range(1, AI_KEY_SLOTS + 1):
        e = data.get(str(i)) or {}
        out[str(i)] = {"slot": i, "provider": e.get("provider", ""),
                       "model": e.get("model", ""), "base_url": e.get("base_url", ""),
                       "tier": ai_provider_tier(e["provider"]) if e.get("provider") else "",
                       "local": ai_provider_tier(e.get("provider", "")) == "local",
                       "needs_key": ai_needs_key(e["provider"]) if e.get("provider") else True,
                       "has_key": bool(e.get("api_key")) or bool(e.get("provider"))
                       and not ai_needs_key(e["provider"]),
                       "key_masked": mask_key(e.get("api_key", ""))}
    return out

def _ai_usable(e: dict | None) -> bool:
    return bool(e and e.get("provider")
                and (e.get("api_key") or not ai_needs_key(e["provider"])))

def _ai_entries(slot: int | None = None, path: Path | None = None) -> list[dict]:
    """可用槽位次序：指定槽位只用嗰個；未指定就本地優先、免費額度其次、
    付費最後（同層按槽位號），失敗自動試下一個，最後降級原文。"""
    data = load_ai_slots(path)
    if slot:
        e = data.get(str(int(slot)))
        return [e] if _ai_usable(e) else []
    entries = [(i, data[str(i)]) for i in range(1, AI_KEY_SLOTS + 1)
               if _ai_usable(data.get(str(i)))]
    entries.sort(key=lambda x: (AI_TIER_ORDER.get(
        ai_provider_tier(x[1]["provider"]), 9), x[0]))
    return [e for _i, e in entries]

def _ai_entry(slot: int | None = None, path: Path | None = None) -> dict | None:
    entries = _ai_entries(slot, path)
    return entries[0] if entries else None

def _ai_failure_hint(entry: dict, error: Exception) -> str:
    """失敗提示：額度/連線問題只降級原文，唔推付費升級。"""
    text = str(error).lower()
    name = AI_PROVIDERS.get(entry.get("provider", ""), {}).get("name", "AI")
    if any(x in text for x in ("429", "quota", "rate limit", "insufficient",
                                "balance", "credit")):
        return (f"{name} 免費額度可能用完或被限速，已自動保留原文字幕，"
                "唔會彈付費升級；可以等額度重置，或改用本地免費 AI"
                "（Ollama／LM Studio 等）。")
    if ai_provider_tier(entry.get("provider", "")) == "local":
        return (f"連唔到本地 AI（{name}）：確認程式已開啟、本機伺服器已啟動、"
                "模型已下載，再撳「測試連線」。已自動保留原文字幕。")
    return (f"翻譯失敗（{error}），已自動保留原文字幕，唔會彈付費升級；"
            "檢查 Key 同網絡，或改用本地免費 AI 再試。")

def _openai_compatible_transport(entry: dict):
    """真連線 transport：OpenAI 相容 /chat/completions（用戶自帶 Key）。"""
    import urllib.request
    def transport(messages: list[dict]) -> str:
        body = json.dumps({"model": entry.get("model") or "gpt-4o-mini",
                           "messages": messages, "temperature": 0.2}).encode("utf-8")
        req = urllib.request.Request(
            entry["base_url"].rstrip("/") + "/chat/completions", data=body,
            headers={"Content-Type": "application/json",
                     **({"Authorization": "Bearer " + entry["api_key"]}
                        if entry.get("api_key") else {})})
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]
    return transport

def ai_test_connection(slot: int | None = None, transport=None,
                       path: Path | None = None) -> dict:
    entry = _ai_entry(slot, path)
    if not entry:
        return {"ok": False, "message": tr("ai_no_key")}
    try:
        reply = (transport or _openai_compatible_transport(entry))(
            [{"role": "user", "content": "Reply with OK only."}])
        return {"ok": bool(str(reply).strip()),
                "message": f"{AI_PROVIDERS.get(entry['provider'], {}).get('name', entry['provider'])} 連線成功。"}
    except Exception as e:
        return {"ok": False, "message": "連線失敗：" + _ai_failure_hint(entry, e)}

_SRT_TIME = re.compile(r"^\d{2}:\d{2}:\d{2}[,.]\d{3}\s*-->")

def parse_srt(text: str) -> list[dict]:
    """解析 SRT 成 cues：[{index, timing, text}]，保留原時間軸。"""
    cues, block = [], []
    def flush():
        if not block:
            return
        lines = [x.rstrip("\n") for x in block]
        timing_at = next((i for i, x in enumerate(lines) if _SRT_TIME.match(x)), None)
        if timing_at is None:
            return
        cues.append({"index": lines[0].strip() if timing_at else str(len(cues) + 1),
                     "timing": lines[timing_at].strip(),
                     "text": "\n".join(lines[timing_at + 1:]).strip()})
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        if line.strip() == "":
            flush(); block = []
        else:
            block.append(line)
    flush()
    return cues

def render_srt(cues: list[dict]) -> str:
    return "\n\n".join(f"{i}\n{c['timing']}\n{c['text']}"
                       for i, c in enumerate(cues, 1)) + ("\n" if cues else "")

def translate_srt_text(text: str, target_lang: str = "en", slot: int | None = None,
                       transport=None, path: Path | None = None,
                       batch_size: int = 20, transport_factory=None) -> dict:
    """翻譯 SRT：只譯文字行，時間軸原封不動。
    未指定槽位時按本地→免費額度→付費次序逐個試；全部失敗（額度用完/
    連線失敗）自動降級保留原文，唔彈付費升級。無 AI 誠實降級回原文。
    transport/transport_factory 可注入 mock，測試唔真連外部 API。"""
    cues = parse_srt(text)
    if not cues:
        return {"ok": False, "degraded": False, "text": text, "cues": 0,
                "message": "呢個檔案解析唔到字幕段落，請確認係 SRT 格式。"}
    if transport is not None:
        attempts = [(None, transport)]
    else:
        entries = _ai_entries(slot, path)
        if not entries:
            return {"ok": False, "degraded": True, "text": render_srt(cues),
                    "cues": len(cues), "message": tr("ai_no_key")}
        make = transport_factory or _openai_compatible_transport
        attempts = [(e, make(e)) for e in entries]
    target = AI_LANG_NAMES.get(target_lang, target_lang)
    failures = []
    for entry, send in attempts:
        out_cues, mismatch = [], False
        try:
            for start in range(0, len(cues), batch_size):
                batch = cues[start:start + batch_size]
                numbered = "\n".join(f"{i+1}. {c['text'].replace(chr(10), ' ')}"
                                     for i, c in enumerate(batch))
                reply = send([
                    {"role": "system", "content":
                     f"你係字幕翻譯員。將每行譯做{target}，保持編號同行數，"
                     "只回傳編號加譯文，唔好加解釋。"},
                    {"role": "user", "content": numbered}])
                got = {}
                for line in str(reply).splitlines():
                    m = re.match(r"\s*(\d+)[.、)]\s*(.*)", line)
                    if m:
                        got[int(m.group(1))] = m.group(2).strip()
                if len(got) != len(batch):
                    mismatch = True
                    break
                for i, c in enumerate(batch, 1):
                    out_cues.append({**c, "text": got[i] or c["text"]})
        except Exception as e:
            failures.append(_ai_failure_hint(entry, e) if entry
                            else f"翻譯失敗（{e}），已保留原文。")
            continue
        if mismatch:
            failures.append("AI 回傳行數唔吻合，為免字幕錯位，已保留原文，"
                            "請再試或換模型。")
            continue
        name = (AI_PROVIDERS.get(entry["provider"], {}).get("name", "")
                if entry else "")
        return {"ok": True, "degraded": False, "text": render_srt(out_cues),
                "cues": len(out_cues),
                "provider": entry["provider"] if entry else "",
                "message": f"已翻譯 {len(out_cues)} 段字幕做{target}"
                           + (f"（{name}）。" if name else "。")}
    return {"ok": False, "degraded": True, "text": render_srt(cues),
            "cues": len(cues),
            "message": failures[-1] if failures else tr("ai_no_key")}

def translate_srt_file(in_path: Path, out_path: Path, target_lang: str = "en",
                       slot: int | None = None, transport=None,
                       path: Path | None = None) -> dict:
    result = translate_srt_text(Path(in_path).read_text(encoding="utf-8-sig"),
                                target_lang, slot, transport, path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(result["text"], encoding="utf-8")
    return {**result, "output": str(out_path)}

# ---------------------------------------------------------------- 光碟收藏目錄
COLLECTION_FILE = CONFIG_DIR / "collection.json"

def load_collection(path: Path | None = None) -> list[dict]:
    try:
        data = json.loads((path or COLLECTION_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

def _write_collection(items: list[dict], path: Path | None = None) -> None:
    target = path or COLLECTION_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)

def add_to_collection(entry: dict, path: Path | None = None,
                      limit: int = 1000) -> list[dict]:
    """入收藏目錄：同輸出檔去重（更新唔重複），最新喺最前。"""
    import datetime as _dt
    items = load_collection(path)
    output = str(entry.get("output") or "")
    items = [x for x in items if not output or x.get("output") != output]
    items.insert(0, {"time": _dt.datetime.now().isoformat(timespec="seconds"),
                     "date": _dt.date.today().isoformat(),
                     "title": entry.get("title") or "未命名",
                     "cover": entry.get("cover") or "", "output": output,
                     "preset": entry.get("preset") or "",
                     "duration": float(entry.get("duration") or 0),
                     "chapters": int(entry.get("chapters") or 0),
                     "tags": list(entry.get("tags") or [])})
    items = items[:limit]
    _write_collection(items, path)
    return items

def set_collection_tags(output: str, tags: list[str],
                        path: Path | None = None) -> bool:
    items = load_collection(path)
    for x in items:
        if x.get("output") == output:
            x["tags"] = [t.strip() for t in tags if t.strip()]
            _write_collection(items, path)
            return True
    return False

def search_collection(query: str = "", path: Path | None = None) -> list[dict]:
    q = (query or "").strip().lower()
    items = load_collection(path)
    if not q:
        return items
    return [x for x in items if q in (x.get("title") or "").lower()
            or any(q in t.lower() for t in x.get("tags") or [])]

def export_collection(out_path: Path, fmt: str = "md",
                      path: Path | None = None) -> Path:
    """匯出收藏清單（md/csv/json），方便家人傳閱或備份。"""
    import csv as _csv, io as _io
    items = load_collection(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "json":
        out_path.write_text(json.dumps(items, ensure_ascii=False, indent=2),
                            encoding="utf-8")
    elif fmt == "csv":
        buf = _io.StringIO()
        w = _csv.writer(buf)
        w.writerow(["title", "date", "preset", "duration", "chapters", "tags", "output"])
        for x in items:
            w.writerow([x.get("title"), x.get("date"), x.get("preset"),
                        x.get("duration"), x.get("chapters"),
                        ",".join(x.get("tags") or []), x.get("output")])
        out_path.write_text(buf.getvalue(), encoding="utf-8-sig")
    else:
        lines = ["# 我的光碟收藏", ""]
        for x in items:
            lines.append(f"- **{x.get('title')}**（{x.get('date')}，"
                         f"{fmt_duration(float(x.get('duration') or 0))}，"
                         f"{x.get('chapters')} 章）"
                         + (f" 標籤：{', '.join(x['tags'])}" if x.get("tags") else "")
                         + f"\n  檔案：{x.get('output')}")
        if not items:
            lines.append("（收藏目錄仲係空嘅）")
        out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path

# ---------------------------------------------------------------- 章節選單匯出
def chapter_menu_data(job: Job) -> list[dict]:
    """章節選單資料：編號/標題/開始時間（無章節就成條片一項）。"""
    if not job.chapters:
        return [{"n": 1, "title": job.label, "start": 0.0,
                 "start_text": fmt_duration(0)}]
    out = []
    for i, ch in enumerate(job.chapters, 1):
        start = float(ch.get("start_time") or 0)
        out.append({"n": i,
                    "title": (ch.get("tags") or {}).get("title") or f"第{i:02d}章",
                    "start": start, "start_text": fmt_duration(start)})
    return out

def export_chapter_menu(job: Job, out_path: Path, with_thumbnails: bool = True,
                        lang: str = "zh-Hant") -> Path:
    """匯出章節選單 HTML（大字、列印友善、縮圖內嵌），家人揀段睇。
    縮圖抽唔到就只出文字，唔假裝有圖。"""
    import base64 as _b64, html as _html
    rows = []
    for item in chapter_menu_data(job):
        img = ""
        if with_thumbnails and FFMPEG and job.inputs:
            thumb = extract_thumbnail(
                job, out_path.parent / f".chapter_{item['n']:02d}.jpg",
                at=(job.start or 0.0) + item["start"] + 1.0)
            if thumb and thumb.exists():
                img = ("<img alt='' src='data:image/jpeg;base64,"
                       + _b64.b64encode(thumb.read_bytes()).decode() + "'>")
                thumb.unlink(missing_ok=True)
        rows.append(f"<section>{img}<div><h2>{item['n']:02d}．"
                    f"{_html.escape(item['title'])}</h2>"
                    f"<p>{_html.escape(item['start_text'])}</p></div></section>")
    title = _html.escape(job.label)
    doc = f"""<!DOCTYPE html>
<html lang="{lang}"><head><meta charset="utf-8">
<title>{title} — 章節選單</title>
<style>body{{font-family:sans-serif;margin:32px;color:#111}}
h1{{font-size:32px}}section{{display:flex;gap:20px;align-items:center;
padding:16px 0;border-bottom:1px solid #ddd}}img{{width:240px;border-radius:10px}}
h2{{font-size:24px;margin:0 0 6px}}p{{font-size:20px;color:#555;margin:0}}
@media print{{body{{margin:16px}}section{{break-inside:avoid}}}}</style></head>
<body><h1>{title}</h1><p>章節選單：揀一段，喺播放器跳去嗰個時間睇。</p>
{''.join(rows)}
<footer><p>由 DiscToVideo 匯出</p></footer></body></html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(doc, encoding="utf-8")
    return out_path

# ---------------------------------------------------------------- v2.7 首次引導精靈
WIZARD_STEPS = ("mode", "lang", "font_scale", "output", "ai_translate")
def wizard_needed(cfg: dict | None) -> bool:
    """未完成引導（onboarded 唔係 True）就顯示；舊用戶已有設定亦可跳過。"""
    return not bool((cfg or {}).get("onboarded"))
def wizard_defaults(cfg: dict | None = None) -> dict:
    cfg = cfg or {}
    return {"mode": normalize_mode(cfg.get("mode")),
            "lang": cfg.get("lang") if cfg.get("lang") in LANGS else "zh-Hant",
            "font_scale": normalize_font_scale(cfg.get("font_scale"), cfg.get("mode")),
            "output": cfg.get("output") or str(Path.home() / "Videos" / "DiscToVideo"),
            "ai_translate": bool(cfg.get("ai_translate_wanted", False))}
def apply_wizard_answers(cfg: dict | None, answers: dict | None) -> dict:
    """套用引導答案（全部驗證、唔識嘅用預設），標記完成；可重開再改。"""
    out = dict(cfg or {})
    a = {**wizard_defaults(out), **(answers or {})}
    out["mode"] = normalize_mode(a.get("mode"))
    out["lang"] = a["lang"] if a.get("lang") in LANGS else "zh-Hant"
    out["font_scale"] = normalize_font_scale(a.get("font_scale"), out["mode"])
    output = str(a.get("output") or "").strip()
    out["output"] = output or wizard_defaults(out)["output"]
    out["ai_translate_wanted"] = bool(a.get("ai_translate"))
    out["onboarded"] = True
    return out
def reset_wizard(cfg: dict | None) -> dict:
    out = dict(cfg or {}); out.pop("onboarded", None); return out

# ---------------------------------------------------------------- v2.7 收藏目錄加強
def _collection_year(item: dict) -> str:
    for key in ("year", "date", "time"):
        v = str(item.get(key) or "")
        if len(v) >= 4 and v[:4].isdigit():
            return v[:4]
    return ""
def collection_years(path: Path | None = None) -> list[str]:
    return sorted({y for x in load_collection(path) if (y := _collection_year(x))},
                  reverse=True)
def collection_tags_all(path: Path | None = None) -> list[str]:
    return sorted({t for x in load_collection(path) for t in (x.get("tags") or [])})
def filter_collection(query: str = "", year: str = "", tag: str = "",
                      path: Path | None = None) -> list[dict]:
    items = search_collection(query, path)
    if year:
        items = [x for x in items if _collection_year(x) == str(year)]
    if tag:
        items = [x for x in items if tag in (x.get("tags") or [])]
    return items
def _dup_key(item: dict) -> tuple:
    title = "".join(ch for ch in (item.get("title") or "").lower() if ch.isalnum())
    dur = round(float(item.get("duration") or 0) / 5) * 5  # 5 秒容差
    return (title, dur)
def find_duplicate_collection(path: Path | None = None) -> list[list[dict]]:
    """重複偵測：同標題（去符號）＋時長相差 ≤10 秒，或同輸出檔名。"""
    items = load_collection(path)
    parent = list(range(len(items)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i
    def union(i, j):
        parent[find(i)] = find(j)
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            same_title = _dup_key(a)[0] and _dup_key(a)[0] == _dup_key(b)[0]
            close_dur = abs(float(a.get("duration") or 0)
                            - float(b.get("duration") or 0)) <= 10
            base_a = Path(a.get("output") or "").name.lower()
            same_file = bool(base_a) and base_a == Path(b.get("output") or "").name.lower()
            if (same_title and close_dur) or same_file:
                union(i, j)
    groups: dict[int, list[dict]] = {}
    for i, x in enumerate(items):
        groups.setdefault(find(i), []).append(x)
    return [g for g in groups.values() if len(g) > 1]
def backup_collection(out_path: Path, path: Path | None = None) -> Path:
    """備份收藏目錄 JSON（連版本同時間，方便還原核對）。"""
    import datetime as _dt
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"app": "DiscToVideo", "version": VERSION,
               "exported_at": _dt.datetime.now().isoformat(timespec="seconds"),
               "items": load_collection(path)}
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    return out_path
def restore_collection(in_path: Path, path: Path | None = None,
                       merge: bool = True) -> int:
    """還原收藏目錄；merge=True 合併去重（同輸出保留較新），False 全取代。
    回傳還原後總數。檔案唔啱格式就 raise ValueError，唔會整爛現有目錄。"""
    data = json.loads(Path(in_path).read_text(encoding="utf-8"))
    items_in = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items_in, list) or not all(isinstance(x, dict) for x in items_in):
        raise ValueError("備份檔格式唔啱：搵唔到收藏清單。")
    if not merge:
        _write_collection(items_in[:1000], path)
        return len(items_in[:1000])
    merged = {x.get("output") or f"__{i}": x
              for i, x in enumerate(load_collection(path))}
    for x in items_in:
        key = x.get("output") or f"__in{len(merged)}"
        old = merged.get(key)
        if old is None or str(x.get("time") or "") >= str(old.get("time") or ""):
            merged[key] = x
    items = sorted(merged.values(), key=lambda x: str(x.get("time") or ""),
                   reverse=True)[:1000]
    _write_collection(items, path)
    return len(items)
def cover_wall_data(path: Path | None = None, query: str = "", year: str = "",
                    tag: str = "") -> list[dict]:
    """封面牆資料：標題/封面/日期/標籤/輸出，封面唔存在就誠實標示。"""
    out = []
    for x in filter_collection(query, year, tag, path):
        cover = x.get("cover") or ""
        out.append({"title": x.get("title") or "未命名", "cover": cover,
                    "cover_exists": bool(cover and Path(cover).exists()),
                    "date": x.get("date") or "", "year": _collection_year(x),
                    "tags": list(x.get("tags") or []),
                    "duration": float(x.get("duration") or 0),
                    "output": x.get("output") or ""})
    return out

# ---------------------------------------------------------------- v2.7 轉換品質報告
def _fps_of(stream: dict) -> float:
    for key in ("avg_frame_rate", "r_frame_rate"):
        v = str(stream.get(key) or "")
        if "/" in v:
            try:
                n, d = v.split("/", 1)
                if float(d):
                    return float(n) / float(d)
            except ValueError:
                pass
        elif v:
            try:
                return float(v)
            except ValueError:
                pass
    return 0.0
def quality_report(path: Path, verify: bool = False) -> dict:
    """一頁品質報告資料：流暢幀率、音畫同步（音/影時長差）、字幕軌、
    檔案大小、解碼驗證（verify=True 先做全片解碼＋SHA-256）。"""
    path = Path(path)
    info = probe_file(path) if path.exists() else {}
    streams = info.get("streams") or []
    fmt = info.get("format") or {}
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    audios = [s for s in streams if s.get("codec_type") == "audio"]
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]
    def _dur(s):
        try:
            return float(s.get("duration") or 0)
        except (TypeError, ValueError):
            return 0.0
    vdur = _dur(video) if video else 0.0
    adur = max((_dur(a) for a in audios), default=0.0)
    total = float(fmt.get("duration") or vdur or adur or 0)
    sync_diff = abs(vdur - adur) if vdur and adur else 0.0
    fps = _fps_of(video) if video else 0.0
    report = {
        "file": path.name, "path": str(path), "exists": path.exists(),
        "size_bytes": path.stat().st_size if path.exists() else 0,
        "duration_seconds": total,
        "video": ({"codec": video.get("codec_name"), "width": video.get("width"),
                   "height": video.get("height"), "fps": round(fps, 3),
                   "field_order": video.get("field_order") or "progressive"}
                  if video else None),
        "smooth": bool(fps >= 48 or (video and fps >= 23)),
        "audio_tracks": [{"codec": a.get("codec_name"),
                          "channels": a.get("channels"),
                          "language": (a.get("tags") or {}).get("language", "")}
                         for a in audios],
        "subtitle_tracks": [{"codec": s.get("codec_name"),
                             "language": (s.get("tags") or {}).get("language", "")}
                            for s in subs],
        "av_sync_diff_seconds": round(sync_diff, 3),
        "av_sync_ok": sync_diff <= 0.5,
        "decode_ok": None, "sha256": "",
    }
    if verify and path.exists() and FFMPEG:
        import hashlib
        r = subprocess.run([FFMPEG, "-v", "error", "-i", str(path),
                            "-f", "null", "-"], capture_output=True,
                           text=True, timeout=3600)
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        report["decode_ok"] = r.returncode == 0 and not r.stderr.strip()
        report["sha256"] = h.hexdigest()
    report["ok"] = bool(report["exists"] and report["smooth"]
                        and report["av_sync_ok"]
                        and report["decode_ok"] is not False)
    return report
def quality_report_text(report: dict, lang: str = "zh-Hant",
                        simple: bool = False) -> str:
    fps = (report.get("video") or {}).get("fps") or 0
    if simple:
        if report.get("ok"):
            return tr("quality_simple_ok", lang).format(
                fps=f"{fps:g}", size=fmt_size(report.get("size_bytes") or 0))
        return tr("quality_simple_warn", lang)
    v = report.get("video") or {}
    lines = [f"{tr('quality_report', lang)}：{report.get('file')}",
             f"時長 {fmt_duration(report.get('duration_seconds') or 0)}｜"
             f"大小 {fmt_size(report.get('size_bytes') or 0)}",
             f"畫面 {v.get('codec') or '—'} {v.get('width') or '—'}x{v.get('height') or '—'}"
             f"｜幀率 {fps:g} fps｜{v.get('field_order') or '—'}"
             f"｜流暢 {'✓' if report.get('smooth') else '⚠'}",
             f"音畫同步：音/影時長差 {report.get('av_sync_diff_seconds')} 秒"
             f"（{'✓ 同步' if report.get('av_sync_ok') else '⚠ 可能唔同步'}）",
             "音軌：" + ("、".join(f"{a['codec']} {a['channels']}ch {a['language']}"
                                    for a in report.get("audio_tracks") or []) or "冇"),
             "字幕軌：" + ("、".join(f"{s['codec']} {s['language']}"
                                      for s in report.get("subtitle_tracks") or []) or "冇"),
             "解碼驗證：" + ("未做" if report.get("decode_ok") is None
                             else "✓ 通過" if report["decode_ok"] else "✗ 發現錯誤")]
    if report.get("sha256"):
        lines.append(f"SHA-256：{report['sha256']}")
    return "\n".join(lines)
def export_quality_report(path: Path, out_path: Path, verify: bool = False,
                          lang: str = "zh-Hant") -> Path:
    """匯出品質報告（.html 大字一頁 / .md / .json）。"""
    import html as _html
    report = quality_report(path, verify=verify)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    suffix = out_path.suffix.lower()
    if suffix == ".json":
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                            encoding="utf-8")
    elif suffix in (".md", ".txt"):
        out_path.write_text("# " + quality_report_text(report, lang) + "\n",
                            encoding="utf-8")
    else:
        body = _html.escape(quality_report_text(report, lang)).replace("\n", "<br>")
        simple = _html.escape(quality_report_text(report, lang, simple=True))
        out_path.write_text(
            f"<!DOCTYPE html>\n<html lang=\"{lang}\"><head><meta charset=\"utf-8\">"
            f"<title>{_html.escape(report['file'])} — 品質報告</title>"
            "<style>body{font-family:sans-serif;margin:32px;color:#111;font-size:20px;"
            "line-height:1.7}h1{font-size:30px}.simple{font-size:24px;background:#ecfeff;"
            "padding:16px 20px;border-radius:12px}</style></head><body>"
            f"<h1>✅ 品質報告</h1><p class='simple'>{simple}</p><p>{body}</p>"
            "<footer><p>由 DiscToVideo 匯出</p></footer></body></html>\n",
            encoding="utf-8")
    return out_path


def run_gui() -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title(APP_NAME)
    root.geometry(LAYOUT["window"])
    root.minsize(*LAYOUT["minsize"])
    style = ttk.Style()
    style.configure("Big.TButton", font=("", 18, "bold"), padding=LAYOUT["button_padding"])
    style.configure("Huge.TButton", font=("", 16, "bold"), padding=16)
    style.configure("Card.TRadiobutton", font=("", 15, "bold"), padding=LAYOUT["card_padding"])
    style.configure("Mode.TButton", font=("", 12, "bold"), padding=8)
    style.configure("TLabel", font=("", 11))
    style.configure("TRadiobutton", font=("", 11))

    state = {"jobs": [], "cancel": threading.Event(), "busy": False,
             "track_vars": {}, "queue": load_queue(), "i18n": [], "queue_paused": False,
             "last_output": ""}
    cfg = load_config()
    lang = cfg.get("lang") if cfg.get("lang") in LANGS else "zh-Hant"
    lang_var = tk.StringVar(value=LANGS[lang])
    _schedule_update_gui(root, lambda: lang)
    def T(key):
        return tr(key, lang)
    def reg(widget, key):
        state["i18n"].append((widget, key))
        return widget
    source_var = tk.StringVar()
    output_var = tk.StringVar(value=cfg.get("output") or str(Path.home() / "Videos" / "DiscToVideo"))
    preset_var = tk.StringVar(value=cfg.get("preset") or "universal")
    hw_var = tk.StringVar(value=cfg.get("hw") or "auto")
    smooth_var = tk.BooleanVar(value=cfg.get("smooth", True))
    status_var = tk.StringVar(value=T("step1"))
    mode_var = tk.StringVar(value=normalize_mode(cfg.get("mode")))
    clip_start_var = tk.StringVar(value="")
    clip_end_var = tk.StringVar(value="")
    disc_watch_var = tk.BooleanVar(value=cfg.get("disc_watch", True))
    font_var = tk.StringVar(value=normalize_font_scale(cfg.get("font_scale"), cfg.get("mode")))
    contrast_var = tk.BooleanVar(value=cfg.get("high_contrast", False))
    motion_var = tk.BooleanVar(value=cfg.get("reduce_motion", False))
    church_var = tk.BooleanVar(value=cfg.get("church_mode", False))
    paid_var = tk.BooleanVar(value=cfg.get("paid_no_ads", False))
    ad_closed_var = tk.BooleanVar(value=cfg.get("ad_closed", False))
    estimator = ProgressEstimator()

    # 主區可捲動：大字/特大字都唔會遮住底部按鈕（截圖檢查發現）
    _canvas = tk.Canvas(root, highlightthickness=0)
    _scroll = ttk.Scrollbar(root, orient="vertical", command=_canvas.yview)
    _canvas.configure(yscrollcommand=_scroll.set)
    _scroll.pack(side="right", fill="y")
    _canvas.pack(side="left", fill="both", expand=True)
    frm = ttk.Frame(_canvas, padding=LAYOUT["outer_padding"])
    _win = _canvas.create_window((0, 0), window=frm, anchor="nw")
    frm.bind("<Configure>", lambda e: _canvas.configure(
        scrollregion=_canvas.bbox("all")))
    _canvas.bind("<Configure>", lambda e: _canvas.itemconfigure(_win, width=e.width))
    root.bind_all("<MouseWheel>", lambda e: _canvas.yview_scroll(
        -1 if e.delta > 0 else 1, "units"))
    root.bind_all("<Button-4>", lambda e: _canvas.yview_scroll(-1, "units"))
    root.bind_all("<Button-5>", lambda e: _canvas.yview_scroll(1, "units"))
    top = ttk.Frame(frm); top.pack(fill="x")
    reg(ttk.Label(top, text=T("title"), font=("", 20, "bold")), "title").pack(side="left", anchor="w")
    lang_box = ttk.Combobox(top, textvariable=lang_var, state="readonly",
                            values=list(LANGS.values()), width=12)
    lang_box.pack(side="right")
    mode_btns = {}
    for mkey in ("advanced", "normal"):
        b = reg(ttk.Button(top, text=T("mode_" + mkey), style="Mode.TButton",
                           command=lambda m=mkey: set_mode(m)), "mode_" + mkey)
        b.pack(side="right", padx=3)
        mode_btns[mkey] = b
    reg(ttk.Label(top, text=T("language")), "language").pack(side="right", padx=4)
    reg(ttk.Label(frm, text=T("subtitle"), wraplength=LAYOUT["wrap"]), "subtitle").pack(anchor="w", pady=(0, 4))
    reg(ttk.Label(frm, text=T("mode_hint"), foreground="#0e7490", wraplength=LAYOUT["wrap"]), "mode_hint").pack(anchor="w", pady=(0, 8))
    a11y_row = ttk.Frame(frm); a11y_row.pack(fill="x", pady=(0, 6))
    reg(ttk.Label(a11y_row, text=T("a11y")), "a11y").pack(side="left")
    reg(ttk.Label(a11y_row, text=T("font_size")), "font_size").pack(side="left", padx=(8, 2))
    font_box = ttk.Combobox(a11y_row, textvariable=font_var, state="readonly",
                            values=list(FONT_SCALES), width=10)
    font_box.pack(side="left")
    reg(ttk.Checkbutton(a11y_row, text=T("high_contrast"), variable=contrast_var,
                        command=lambda: apply_a11y()), "high_contrast").pack(side="left", padx=8)
    reg(ttk.Checkbutton(a11y_row, text=T("reduce_motion"), variable=motion_var,
                        command=lambda: apply_a11y()), "reduce_motion").pack(side="left")
    reg(ttk.Checkbutton(a11y_row, text=T("church_mode"), variable=church_var,
                        command=lambda: apply_a11y()), "church_mode").pack(side="left", padx=8)
    reg(ttk.Checkbutton(a11y_row, text=T("paid_no_ads"), variable=paid_var,
                        command=lambda: apply_a11y()), "paid_no_ads").pack(side="left")
    ad_frame = ttk.Frame(frm)
    reg(ttk.Label(ad_frame, text=T("ad_demo")), "ad_demo").pack(side="left", padx=8, pady=6)
    def _close_ad():
        ad_closed_var.set(True); apply_a11y()
    reg(ttk.Button(ad_frame, text=T("ad_close"), command=_close_ad),
        "ad_close").pack(side="right", padx=8, pady=4)
    reg(ttk.Label(frm, text=T("shortcuts"), wraplength=LAYOUT["wrap"]), "shortcuts").pack(anchor="w", pady=(0, 6))
    normal_frame = ttk.Frame(frm)
    adv_frame = ttk.Frame(frm)

    row = ttk.Frame(adv_frame); row.pack(fill="x", pady=4)
    reg(ttk.Label(row, text=T("source"), width=12), "source").pack(side="left")
    ttk.Entry(row, textvariable=source_var).pack(side="left", fill="x", expand=True)
    reg(ttk.Button(row, text=T("pick_folder"),
               command=lambda: pick(filedialog.askdirectory)), "pick_folder").pack(side="left", padx=4)
    reg(ttk.Button(row, text=T("pick_file"),
               command=lambda: pick(filedialog.askopenfilename)), "pick_file").pack(side="left")

    row = ttk.Frame(adv_frame); row.pack(fill="x", pady=4)
    reg(ttk.Label(row, text=T("save_to"), width=12), "save_to").pack(side="left")
    ttk.Entry(row, textvariable=output_var).pack(side="left", fill="x", expand=True)
    reg(ttk.Button(row, text=T("pick_place"),
               command=lambda: output_var.set(
                   filedialog.askdirectory() or output_var.get())), "pick_place").pack(side="left", padx=4)

    reg(ttk.Label(adv_frame, text=T("detected")), "detected").pack(anchor="w", pady=(10, 2))
    listbox = tk.Listbox(adv_frame, height=6, selectmode="extended", font=("", 11))
    listbox.pack(fill="x")

    # 音軌 / 字幕選擇（預設全部剔好，唔理都得）
    track_frame = reg(ttk.LabelFrame(adv_frame, text=T("tracks")), "tracks")
    track_frame.pack(fill="x", pady=(10, 2))
    audio_col = ttk.Frame(track_frame); audio_col.pack(side="left", anchor="n", padx=8, pady=4)
    sub_col = ttk.Frame(track_frame); sub_col.pack(side="left", anchor="n", padx=8, pady=4)
    reg(ttk.Label(audio_col, text=T("audio"), font=("", 11, "bold")), "audio").pack(anchor="w")
    reg(ttk.Label(sub_col, text=T("subs"), font=("", 11, "bold")), "subs").pack(anchor="w")
    mode_row = ttk.Frame(track_frame); mode_row.pack(side="right", anchor="n", padx=8, pady=4)
    reg(ttk.Label(mode_row, text=T("sub_mode")), "sub_mode").pack(anchor="w")
    sub_mode_var = tk.StringVar(value="自動（推薦）")
    ttk.Combobox(mode_row, textvariable=sub_mode_var, state="readonly", width=18,
                 values=["自動（推薦）", "保留可開關字幕", "燒入畫面", "OCR 轉文字字幕", "唔要字幕"]).pack(anchor="w")
    ttk.Label(mode_row, text="DVD 圖像字幕入 MP4\n會自動燒入畫面；\nMKV 保留可開關。",
              foreground="#555").pack(anchor="w", pady=4)

    reg(ttk.Label(adv_frame, text=T("use")), "use").pack(anchor="w", pady=(10, 2))
    preset_btns = {}
    for key, (name, _ext, desc) in PRESETS.items():
        btn = ttk.Radiobutton(adv_frame, text=f"{PRESET_NAMES[key][lang]} — {desc}",
                              variable=preset_var, value=key)
        btn.pack(anchor="w")
        preset_btns[key] = (btn, desc)

    row = ttk.Frame(adv_frame); row.pack(fill="x", pady=(8, 4))
    reg(ttk.Label(row, text=T("accel")), "accel").pack(side="left")
    ttk.Combobox(row, textvariable=hw_var, state="readonly", width=22,
                 values=["auto", "cpu", "nvenc", "qsv", "amf", "videotoolbox"]).pack(side="left")
    reg(ttk.Label(row, text=T("accel_hint"), foreground="#555"), "accel_hint").pack(side="left")
    reg(ttk.Checkbutton(adv_frame, text=T("smooth"), variable=smooth_var), "smooth").pack(anchor="w", pady=(2, 0))
    queue_var = tk.StringVar(value="")
    def refresh_queue_label():
        pending = sum(1 for i in state["queue"] if i.status != "done")
        queue_var.set(f"{T('queue')}：{len(state['queue'])} 項（待處理 {pending}）"
                      if state["queue"] else "")
    ttk.Label(adv_frame, textvariable=queue_var, foreground="#0e7490").pack(anchor="w", pady=(4, 0))
    preflight_var = tk.StringVar(value="")
    ttk.Label(adv_frame, textvariable=preflight_var, wraplength=700,
              foreground="#334155").pack(anchor="w", pady=(4, 0))

    bar = ttk.Progressbar(adv_frame, maximum=1.0)
    bar.pack(fill="x", pady=(10, 4))
    ttk.Label(adv_frame, textvariable=status_var, wraplength=700).pack(anchor="w")

    row = ttk.Frame(adv_frame); row.pack(fill="x", pady=10)
    start_btn = reg(ttk.Button(row, text=T("start"), style="Big.TButton",
                               command=lambda: start()), "start")
    start_btn.pack(side="left", fill="x", expand=True)
    reg(ttk.Button(row, text=T("add_queue"), command=lambda: add_to_queue()),
        "add_queue").pack(side="left", padx=6)
    reg(ttk.Button(row, text=T("cancel"),
                   command=lambda: state["cancel"].set()), "cancel").pack(side="left")
    reg(ttk.Button(row, text=T("open_out"), command=lambda: open_folder()),
        "open_out").pack(side="left", padx=6)
    reg(ttk.Button(row, text=T("pro"), command=lambda: open_pro()), "pro").pack(side="left")
    reg(ttk.Button(row, text=T("about"), command=lambda: about()), "about").pack(side="left", padx=6)
    row2 = ttk.Frame(adv_frame); row2.pack(fill="x", pady=2)
    reg(ttk.Button(row2, text=T("history"), command=lambda: show_history()),
        "history").pack(side="left")
    reg(ttk.Button(row2, text=T("export_settings"),
                   command=lambda: settings_io(True)), "export_settings").pack(side="left", padx=6)
    reg(ttk.Button(row2, text=T("import_settings"),
                   command=lambda: settings_io(False)), "import_settings").pack(side="left")
    crow = ttk.Frame(adv_frame); crow.pack(fill="x", pady=(8, 2))
    reg(ttk.Label(crow, text=T("clip")), "clip").pack(side="left")
    reg(ttk.Label(crow, text=T("clip_start")), "clip_start").pack(side="left", padx=(8, 2))
    ttk.Entry(crow, textvariable=clip_start_var, width=10).pack(side="left")
    reg(ttk.Label(crow, text=T("clip_end")), "clip_end").pack(side="left", padx=(8, 2))
    ttk.Entry(crow, textvariable=clip_end_var, width=10).pack(side="left")
    ttk.Label(crow, text="（進階可填 f250 精確到幀）", foreground="#555").pack(side="left", padx=6)
    tools_box = reg(ttk.LabelFrame(adv_frame, text=T("tools_group")), "tools_group")
    tools_box.pack(fill="x", pady=(14, 4))
    trow = ttk.Frame(tools_box); trow.pack(fill="x", padx=10, pady=8)
    reg(ttk.Button(trow, text=T("merge"), command=lambda: merge_selected()),
        "merge").pack(side="left")
    reg(ttk.Button(trow, text=T("silence"), command=lambda: silence_report()),
        "silence").pack(side="left", padx=6)
    reg(ttk.Button(trow, text=T("export_gif"), command=lambda: anim_export("gif")),
        "export_gif").pack(side="left")
    reg(ttk.Button(trow, text=T("export_webp"), command=lambda: anim_export("webp")),
        "export_webp").pack(side="left", padx=6)
    reg(ttk.Button(trow, text=T("audio_tracks"), command=lambda: audio_export()),
        "audio_tracks").pack(side="left")
    reg(ttk.Button(trow, text=T("waveform"), command=lambda: waveform_export()),
        "waveform").pack(side="left", padx=6)
    reg(ttk.Button(trow, text=T("preview"), command=lambda: preview_current()),
        "preview").pack(side="left", padx=6)
    pause_btn = reg(ttk.Button(trow, text=T("queue_pause"),
                               command=lambda: toggle_queue_pause()), "queue_pause")
    pause_btn.pack(side="left", padx=6)
    reg(ttk.Button(trow, text=T("upload_guide"),
                   command=lambda: show_upload_guide()), "upload_guide").pack(
        side="left", padx=6)
    trow2 = ttk.Frame(tools_box); trow2.pack(fill="x", padx=10, pady=(0, 8))
    reg(ttk.Button(trow2, text=T("ai_translate"),
                   command=lambda: show_ai_translate()), "ai_translate").pack(side="left")
    reg(ttk.Button(trow2, text=T("collection"),
                   command=lambda: show_collection()), "collection").pack(
        side="left", padx=6)
    reg(ttk.Button(trow2, text=T("chapter_menu"),
                   command=lambda: export_chapter_menu_current()), "chapter_menu").pack(
        side="left")
    reg(ttk.Button(trow2, text=T("quality_report"),
                   command=lambda: show_quality()), "quality_report").pack(
        side="left", padx=6)
    reg(ttk.Button(trow2, text=T("wizard"),
                   command=lambda: show_wizard()), "wizard").pack(side="left")


    # ---------------- 普通模式：大字大掣三步搞掂 ----------------
    reg(ttk.Label(normal_frame, text=T("simple_step1"), font=("", 16, "bold")),
        "simple_step1").pack(anchor="w", pady=(6, 10))
    nrow = ttk.Frame(normal_frame); nrow.pack(fill="x")
    reg(ttk.Button(nrow, text=T("simple_disc"), style="Huge.TButton",
                   command=lambda: pick(filedialog.askdirectory)),
        "simple_disc").pack(side="left", fill="x", expand=True, padx=(0, 6))
    reg(ttk.Button(nrow, text=T("simple_file"), style="Huge.TButton",
                   command=lambda: pick(filedialog.askopenfilename)),
        "simple_file").pack(side="left", fill="x", expand=True)
    reg(ttk.Label(normal_frame, text=T("simple_drop"), foreground="#555"),
        "simple_drop").pack(anchor="w", pady=(4, 2))
    ttk.Entry(normal_frame, textvariable=source_var, font=("", 13)).pack(fill="x", pady=2)
    reg(ttk.Label(normal_frame, text=T("simple_step2"), font=("", 16, "bold")),
        "simple_step2").pack(anchor="w", pady=(LAYOUT["section_gap"], 10))
    card_btns = {}
    for preset_key, label_key in SIMPLE_CARDS:
        b = reg(ttk.Radiobutton(normal_frame, text=T(label_key),
                                style="Card.TRadiobutton",
                                variable=preset_var, value=preset_key), label_key)
        b.pack(anchor="w", fill="x", pady=LAYOUT["card_gap"])
        card_btns[preset_key] = b
    reg(ttk.Label(normal_frame, text=T("simple_auto"), foreground="#0e7490"),
        "simple_auto").pack(anchor="w", pady=(6, 2))
    summary_card = ttk.LabelFrame(normal_frame, text=T("preflight_title"))
    summary_card.pack(fill="x", pady=(14, 4))
    summary_var = tk.StringVar(value="")
    ttk.Label(summary_card, textvariable=summary_var, wraplength=680,
              font=("", 13)).pack(anchor="w", padx=8, pady=6)
    reg(summary_card, "preflight_title")
    filename_var = tk.StringVar(value="")
    ttk.Label(normal_frame, textvariable=filename_var, wraplength=LAYOUT["wrap"],
              foreground="#334155", font=("", 12)).pack(anchor="w", pady=(6, 2))
    prow = ttk.Frame(normal_frame); prow.pack(fill="x", pady=(8, 2))
    reg(ttk.Button(prow, text=T("preview"), style="Huge.TButton",
                   command=lambda: preview_current()), "preview").pack(
        side="left", fill="x", expand=True)
    reg(ttk.Label(normal_frame, text=T("preview_hint"), foreground="#555"),
        "preview_hint").pack(anchor="w", pady=(4, 2))
    srow = ttk.Frame(normal_frame); srow.pack(fill="x", pady=(10, 2))
    reg(ttk.Label(srow, text=T("simple_save"), font=("", 13)), "simple_save").pack(side="left")
    ttk.Entry(srow, textvariable=output_var, font=("", 13)).pack(
        side="left", fill="x", expand=True, padx=4)
    reg(ttk.Button(srow, text=T("pick_place"),
                   command=lambda: output_var.set(
                       filedialog.askdirectory() or output_var.get())),
        "pick_place").pack(side="left")
    more_var = tk.BooleanVar(value=False)
    def toggle_more():
        if more_var.get():
            more_frame.pack(fill="x", pady=(6, 2))
        else:
            more_frame.pack_forget()
    reg(ttk.Checkbutton(normal_frame, text=T("more_options"), variable=more_var,
                        command=toggle_more), "more_options").pack(anchor="w", pady=(12, 2))
    more_frame = ttk.Frame(normal_frame)
    reg(ttk.Label(more_frame, text=T("clip"), font=("", 13)),
        "clip").pack(anchor="w", pady=(4, 2))
    ncrow = ttk.Frame(more_frame); ncrow.pack(fill="x")
    reg(ttk.Label(ncrow, text=T("clip_start"), font=("", 13)), "clip_start").pack(side="left")
    ttk.Entry(ncrow, textvariable=clip_start_var, width=10, font=("", 13)).pack(side="left", padx=4)
    reg(ttk.Label(ncrow, text=T("clip_end"), font=("", 13)), "clip_end").pack(side="left", padx=(10, 0))
    ttk.Entry(ncrow, textvariable=clip_end_var, width=10, font=("", 13)).pack(side="left", padx=4)
    reg(ttk.Label(normal_frame, text=T("simple_step3"), font=("", 16, "bold")),
        "simple_step3").pack(anchor="w", pady=(LAYOUT["section_gap"], 10))
    bar_normal = ttk.Progressbar(normal_frame, maximum=1.0)
    bar_normal.pack(fill="x", pady=(0, 4))
    ttk.Label(normal_frame, textvariable=status_var, wraplength=700,
              font=("", 13)).pack(anchor="w")
    start_btn_normal = reg(ttk.Button(normal_frame, text=T("start"),
                                      style="Big.TButton",
                                      command=lambda: start()), "start")
    start_btn_normal.pack(fill="x", pady=(14, 10))
    reg(ttk.Button(normal_frame, text=T("open_out"),
                   command=lambda: open_folder()), "open_out").pack(fill="x")
    reg(ttk.Button(normal_frame, text=T("history"),
                   command=lambda: show_history()), "history").pack(fill="x", pady=(6, 0))
    reg(ttk.Button(normal_frame, text=T("share_family"), style="Huge.TButton",
                   command=lambda: show_upload_guide(simple=True)),
        "share_family").pack(fill="x", pady=(10, 0))
    reg(ttk.Button(normal_frame, text=T("collection"), style="Huge.TButton",
                   command=lambda: show_collection()),
        "collection").pack(fill="x", pady=(10, 0))
    reg(ttk.Button(normal_frame, text=T("quality_report"), style="Huge.TButton",
                   command=lambda: show_quality()),
        "quality_report").pack(fill="x", pady=(10, 0))
    reg(ttk.Button(normal_frame, text=T("wizard"),
                   command=lambda: show_wizard()),
        "wizard").pack(fill="x", pady=(10, 0))

    def toggle_queue_pause():
        state["queue_paused"] = not state["queue_paused"]
        pause_btn.configure(text=T("queue_resume" if state["queue_paused"]
                                   else "queue_pause"))
        if state["queue_paused"]:
            status_var.set(T("queue_paused"))
        refresh_queue_label()

    def preview_current():
        jobs = state["jobs"]
        if not jobs:
            status_var.set(T("preview_none"))
            return
        job = max(jobs, key=lambda j: j.duration)
        status_var.set(T("preview_making"))
        def work():
            out = Path(tempfile.gettempdir()) / "DiscToVideo預覽" / \
                f"{sanitize(job.label)}_預覽.mp4"
            clip = make_preview_clip(job, out)
            def done():
                if clip and open_with_system_player(clip):
                    status_var.set(T("preview_ready").format(path=clip))
                elif clip:
                    status_var.set(T("preview_ready").format(path=clip))
                else:
                    status_var.set(T("preview_failed"))
            root.after(0, done)
        threading.Thread(target=work, daemon=True).start()

    def set_progress(frac):
        bar.configure(value=frac)
        bar_normal.configure(value=frac)
        estimator.update(frac, time.monotonic())
        if 0 < frac < 1:
            status_var.set(estimator.eta_text(frac, lang))

    def apply_a11y():
        sizes = font_sizes(font_var.get(), mode_var.get())
        colors = theme_colors(contrast_var.get())
        style.configure("Big.TButton", font=("", sizes["button"], "bold"), padding=LAYOUT["button_padding"])
        style.configure("Huge.TButton", font=("", sizes["button"], "bold"), padding=16)
        style.configure("Card.TRadiobutton", font=("", sizes["card"], "bold"), padding=LAYOUT["card_padding"])
        style.configure("TLabel", font=("", sizes["body"]),
                        foreground=colors["fg"], background=colors["bg"])
        style.configure("TRadiobutton", font=("", sizes["body"]),
                        foreground=colors["fg"], background=colors["bg"])
        style.configure("TCheckbutton", font=("", sizes["body"]),
                        foreground=colors["fg"], background=colors["bg"])
        style.configure("TFrame", background=colors["bg"])
        style.map("Card.TRadiobutton",
                  background=[("selected", colors["accent"]), ("active", colors["bg"])],
                  foreground=[("selected", colors["on_accent"]), ("active", colors["fg"])])
        style.configure("Card.TRadiobutton", background=colors["bg"],
                        foreground=colors["fg"])
        style.configure("TButton", background=colors["bg"], foreground=colors["fg"])
        _canvas.configure(background=colors["bg"])
        root.configure(background=colors["bg"])
        cfg2 = load_config()
        cfg2.update({"font_scale": font_var.get(),
                     "high_contrast": contrast_var.get(),
                     "reduce_motion": motion_var.get(),
                     "church_mode": church_var.get(),
                     "paid_no_ads": paid_var.get(),
                     "ad_closed": ad_closed_var.get()})
        save_config(cfg2)
        ad_frame.pack_forget()
        if ad_slot_visible(cfg2):
            ad_frame.pack(fill="x", pady=(10, 0))
    font_box.bind("<<ComboboxSelected>>", lambda _e: apply_a11y())

    def set_mode(mode):
        mode = normalize_mode(mode)
        mode_var.set(mode)
        normal_frame.pack_forget(); adv_frame.pack_forget()
        (normal_frame if mode == "normal" else adv_frame).pack(
            fill="both", expand=True)
        for mkey, b in mode_btns.items():
            b.state(["disabled"] if mkey == mode else ["!disabled"])
        cfg2 = load_config(); cfg2["mode"] = mode; save_config(cfg2)
        apply_a11y()
        if not state["busy"]:
            status_var.set(announce_status("ready", lang))

    # 拖放（有 tkinterdnd2 先啟用，冇就用按鈕/貼路徑，唔假裝）
    try:
        from tkinterdnd2 import DND_FILES  # type: ignore
        root.drop_target_register(DND_FILES)
        def _on_drop(event):
            paths = parse_dropped_paths(event.data)
            if len(paths) > 1:
                n = add_sources_to_queue(state["queue"], paths, preset_var.get(),
                                         output_var.get(),
                                         smooth=smooth_var.get(), hw=hw_var.get())
                save_queue(state["queue"]); refresh_queue_label()
                status_var.set(T("drop_many").format(count=n))
            elif paths:
                source_var.set(paths[0]); scan()
        root.dnd_bind("<<Drop>>", _on_drop)
    except Exception:
        pass

    def switch_lang(_event=None):
        nonlocal lang
        lang = next(k for k, v in LANGS.items() if v == lang_var.get())
        for widget, key in state["i18n"]:
            try:
                widget.configure(text=T(key))
            except Exception:
                pass
        for key, (btn, desc) in preset_btns.items():
            btn.configure(text=f"{PRESET_NAMES[key][lang]} — {desc}")
        status_var.set(T("step1"))
        refresh_queue_label()
        cfg2 = load_config(); cfg2["lang"] = lang; save_config(cfg2)
    lang_box.bind("<<ComboboxSelected>>", switch_lang)

    def add_to_queue():
        src = source_var.get().strip()
        if not src:
            status_var.set(T("step1"))
            return
        mode_map = {"自動（推薦）": "auto", "保留可開關字幕": "keep",
                    "燒入畫面": "burn", "OCR 轉文字字幕": "ocr", "唔要字幕": "none"}
        state["queue"].append(QueueItem(
            source=src, preset=preset_var.get(), output=output_var.get(),
            subtitle_mode=mode_map[sub_mode_var.get()],
            smooth=smooth_var.get(), hw=hw_var.get()))
        save_queue(state["queue"])
        refresh_queue_label()
        say(f"已加入佇列：{src}（共 {len(state['queue'])} 項；中斷後重開會自動續跑未完成項）")
    refresh_queue_label()

    def update_summary():
        jobs = state["jobs"]
        if not jobs:
            summary_var.set(""); preflight_var.set(""); return
        chosen = [max(jobs, key=lambda j: j.duration)] \
            if mode_var.get() == "normal" else jobs
        def work():
            try:
                report = preflight(chosen, preset_var.get(),
                                   Path(output_var.get()), build_pro(),
                                   hw_var.get())
                fname, conflict = filename_preview(
                    chosen[0], preset_var.get(), Path(output_var.get()))
                root.after(0, lambda: (
                    summary_var.set(preflight_simple_text(report, lang)),
                    preflight_var.set(preflight_full_text(report, lang)),
                    filename_var.set(T("filename_preview").format(name=fname)
                                     + (T("filename_conflict") if conflict else ""))))
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def settings_io(exporting):
        if exporting:
            path = filedialog.asksaveasfilename(
                defaultextension=".json", initialfile="DiscToVideo設定.json")
            if path:
                export_settings(load_config(), Path(path))
                messagebox.showinfo(APP_NAME, "設定已匯出（唔含個人路徑）。")
        else:
            path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
            if path:
                try:
                    cfg2 = load_config()
                    cfg2.update(import_settings(Path(path)))
                    save_config(cfg2)
                    messagebox.showinfo(APP_NAME, "設定已匯入，重新開啟程式生效。")
                except Exception as e:
                    messagebox.showerror(APP_NAME, str(e))

    def show_upload_guide(simple=False):
        import webbrowser
        jobs = state["jobs"]
        label = max(jobs, key=lambda j: j.duration).label if jobs else "家庭影片"
        win = tk.Toplevel(root); win.title(T("upload_guide"))
        win.geometry("720x640")
        frm2 = ttk.Frame(win, padding=20); frm2.pack(fill="both", expand=True)
        ttk.Label(frm2, text=T("upload_hint"), wraplength=640).pack(anchor="w", pady=(0, 8))
        ttk.Label(frm2, text=T("upload_privacy"), wraplength=640,
                  foreground="#0e7490").pack(anchor="w", pady=(0, 12))
        rec = recommend_platforms("family" if simple else "family")
        plat_var = tk.StringVar(value=rec[0])
        names = {k: UPLOAD_PLATFORMS[k]["name"] for k in UPLOAD_PLATFORMS}
        if not simple:
            prow2 = ttk.Frame(frm2); prow2.pack(fill="x", pady=(0, 8))
            ttk.Combobox(prow2, textvariable=plat_var, state="readonly", width=28,
                         values=rec + [k for k in UPLOAD_PLATFORMS if k not in rec]
                         ).pack(side="left")
            ttk.Label(prow2, text="（已按私隱優先推薦排序）",
                      foreground="#555").pack(side="left", padx=6)
        txt = tk.Text(frm2, wrap="word", font=("", 12), height=18)
        txt.pack(fill="both", expand=True)
        def render(*_a):
            guide = upload_guide(plat_var.get(), label, lang=lang)
            meta = guide["metadata"]
            body = (f"平台：{guide['name']}\n私隱預設：{guide['privacy_default']}\n\n"
                    + "\n".join(guide["steps"])
                    + f"\n\n標題：{meta['title']}\n說明：{meta['description']}"
                    + f"\n標籤：{', '.join(meta['tags'])}")
            if guide["warnings"]:
                body += "\n\n⚠️ " + "\n⚠️ ".join(guide["warnings"])
            txt.delete("1.0", "end"); txt.insert("1.0", body)
            return guide
        plat_var.trace_add("write", render)
        render()
        brow = ttk.Frame(frm2); brow.pack(fill="x", pady=(12, 0))
        def copy_meta():
            meta = upload_guide(plat_var.get(), label, lang=lang)["metadata"]
            root.clipboard_clear()
            root.clipboard_append(f"{meta['title']}\n{meta['description']}\n"
                                  f"{', '.join(meta['tags'])}")
            status_var.set(T("upload_copied"))
        def open_page():
            url = UPLOAD_PLATFORMS[plat_var.get()]["url"]
            if url:
                webbrowser.open(url)
            else:
                messagebox.showinfo(APP_NAME, "機構內部平台請用你哋嘅 NAS/內聯網上載。")
        reg(ttk.Button(brow, text=T("upload_copy"), command=copy_meta),
            "upload_copy").pack(side="left")
        reg(ttk.Button(brow, text=T("upload_open"), command=open_page),
            "upload_open").pack(side="left", padx=8)



    def show_wizard():
        """首次引導精靈：一次一問大字大掣，可跳過/返回/重開。"""
        answers = wizard_defaults(load_config())
        win = tk.Toplevel(root); win.title(T("wizard")); win.geometry("720x620")
        win.transient(root)
        box = ttk.Frame(win, padding=28); box.pack(fill="both", expand=True)
        prog_var = tk.StringVar(); q_var = tk.StringVar()
        ttk.Label(box, textvariable=prog_var, foreground="#0e7490",
                  font=("", 13)).pack(anchor="w", pady=(0, 8))
        ttk.Label(box, textvariable=q_var, wraplength=640,
                  font=("", 22, "bold")).pack(anchor="w", pady=(0, 20))
        opts = ttk.Frame(box); opts.pack(fill="x")
        nav = ttk.Frame(box); nav.pack(fill="x", pady=(24, 0))
        step = {"i": 0}
        def finish():
            cfg2 = apply_wizard_answers(load_config(), answers)
            save_config(cfg2)
            mode_var.set(cfg2["mode"]); set_mode(cfg2["mode"])
            font_var.set(cfg2["font_scale"]); output_var.set(cfg2["output"])
            if cfg2["lang"] != lang:
                lang_var.set(LANGS[cfg2["lang"]]); switch_lang()
            apply_a11y()
            status_var.set(T("wizard_done"))
            win.destroy()
            if cfg2.get("ai_translate_wanted"):
                set_mode("advanced"); show_ai_translate()
        def render():
            for w in opts.winfo_children():
                w.destroy()
            for w in nav.winfo_children():
                w.destroy()
            i = step["i"]
            prog_var.set(T("wizard_progress").format(n=i + 1, total=len(WIZARD_STEPS)))
            key = WIZARD_STEPS[i]
            def choose(field, value, advance=True):
                answers[field] = value
                if advance:
                    step["i"] += 1
                    finish() if step["i"] >= len(WIZARD_STEPS) else render()
            def big(text, cmd):
                ttk.Button(opts, text=text, style="Huge.TButton",
                           command=cmd).pack(fill="x", pady=6)
            if key == "mode":
                q_var.set(T("wizard_welcome") + "\n\n" + T("wizard_q_mode"))
                big(T("wizard_mode_normal"), lambda: choose("mode", "normal"))
                big(T("wizard_mode_advanced"), lambda: choose("mode", "advanced"))
            elif key == "lang":
                q_var.set(T("wizard_q_lang"))
                for code, name in LANGS.items():
                    big(name, lambda c=code: choose("lang", c))
            elif key == "font_scale":
                q_var.set(T("wizard_q_font"))
                for scale in FONT_SCALES:
                    big(T("wizard_font_" + scale),
                        lambda v=scale: choose("font_scale", v))
            elif key == "output":
                q_var.set(T("wizard_q_output") + "\n" + answers["output"])
                big(T("wizard_output_default"), lambda: choose("output", answers["output"]))
                def pick_out():
                    chosen_dir = filedialog.askdirectory()
                    if chosen_dir:
                        choose("output", chosen_dir)
                big(T("wizard_output_pick"), pick_out)
            else:
                q_var.set(T("wizard_q_ai"))
                big(T("wizard_ai_yes"), lambda: choose("ai_translate", True))
                big(T("wizard_ai_no"), lambda: choose("ai_translate", False))
            if i > 0:
                ttk.Button(nav, text=T("wizard_back"),
                           command=lambda: (step.__setitem__("i", i - 1), render())
                           ).pack(side="left")
            ttk.Button(nav, text=T("wizard_skip"), command=finish).pack(side="right")
        render()

    def show_quality(path_str=""):
        target = path_str or state.get("last_output") or ""
        if not target or not Path(target).exists():
            chosen_file = filedialog.askopenfilename(
                title=T("quality_report"),
                filetypes=[("影片", "*.mp4 *.mkv *.mov *.mp3"), ("全部", "*.*")])
            if not chosen_file:
                status_var.set(T("quality_none")); return
            target = chosen_file
        status_var.set(T("quality_report") + "…")
        def work():
            report = quality_report(Path(target), verify=True)
            def show():
                win = tk.Toplevel(root); win.title(T("quality_report"))
                win.geometry("760x600")
                frmq = ttk.Frame(win, padding=24); frmq.pack(fill="both", expand=True)
                ttk.Label(frmq, text=quality_report_text(
                    report, lang, simple=mode_var.get() == "normal"),
                    wraplength=680, font=("", 16, "bold")).pack(anchor="w", pady=(0, 16))
                ttk.Label(frmq, text=quality_report_text(report, lang),
                          wraplength=680, font=("", 13)).pack(anchor="w")
                def export():
                    out = filedialog.asksaveasfilename(
                        defaultextension=".html",
                        initialfile=Path(target).stem + "_品質報告.html",
                        filetypes=[("HTML", "*.html"), ("Markdown", "*.md"),
                                   ("JSON", "*.json")])
                    if out:
                        export_quality_report(Path(target), Path(out),
                                              verify=True, lang=lang)
                        status_var.set(out)
                ttk.Button(frmq, text=T("quality_export"), style="Huge.TButton",
                           command=export).pack(fill="x", pady=(20, 0))
                status_var.set(quality_report_text(report, lang, simple=True))
            root.after(0, show)
        threading.Thread(target=work, daemon=True).start()

    def show_collection():
        win = tk.Toplevel(root); win.title(T("collection")); win.geometry("860x680")
        frm2 = ttk.Frame(win, padding=20); frm2.pack(fill="both", expand=True)
        q_var = tk.StringVar(); year_var = tk.StringVar(value=T("collection_all"))
        tagf_var = tk.StringVar(value=T("collection_all"))
        wall_var = tk.BooleanVar(value=False)
        srow2 = ttk.Frame(frm2); srow2.pack(fill="x", pady=(0, 8))
        ttk.Label(srow2, text=T("collection_search"), font=("", 13)).pack(side="left")
        ttk.Entry(srow2, textvariable=q_var, font=("", 13)).pack(
            side="left", fill="x", expand=True, padx=8)
        ttk.Checkbutton(srow2, text=T("collection_wall"), variable=wall_var,
                        command=lambda: refresh()).pack(side="left")
        frow = ttk.Frame(frm2); frow.pack(fill="x", pady=(0, 8))
        ttk.Label(frow, text=T("collection_year")).pack(side="left")
        year_box = ttk.Combobox(frow, textvariable=year_var, state="readonly",
                                width=10, values=[T("collection_all")] + collection_years())
        year_box.pack(side="left", padx=(4, 12))
        ttk.Label(frow, text=T("collection_tag_filter")).pack(side="left")
        tag_box = ttk.Combobox(frow, textvariable=tagf_var, state="readonly",
                               width=16, values=[T("collection_all")] + collection_tags_all())
        tag_box.pack(side="left", padx=4)
        info_var = tk.StringVar()
        ttk.Label(frm2, textvariable=info_var, foreground="#0e7490").pack(
            anchor="w", pady=(0, 6))
        lb = tk.Listbox(frm2, font=("", 13), height=13)
        lb.pack(fill="both", expand=True)
        wall = tk.Canvas(frm2, highlightthickness=0)
        wall_inner = ttk.Frame(wall)
        wall.create_window((0, 0), window=wall_inner, anchor="nw")
        items = []
        def refresh(*_a):
            nonlocal items
            year = "" if year_var.get() == T("collection_all") else year_var.get()
            tag = "" if tagf_var.get() == T("collection_all") else tagf_var.get()
            items = filter_collection(q_var.get(), year, tag)
            dups = find_duplicate_collection()
            info_var.set(T("collection_count").format(count=len(items)) + "　" + (
                T("collection_duplicates").format(count=len(dups)) if dups
                else T("collection_no_duplicates")))
            if wall_var.get():
                lb.pack_forget(); wall.pack(fill="both", expand=True)
                for w in wall_inner.winfo_children():
                    w.destroy()
                if not items:
                    ttk.Label(wall_inner, text=T("collection_empty"),
                              font=("", 14)).pack(padx=12, pady=12)
                for idx, x in enumerate(cover_wall_data(query=q_var.get(),
                                                       year=year, tag=tag)):
                    card = ttk.Frame(wall_inner, padding=10, relief="groove")
                    card.grid(row=idx // 3, column=idx % 3, padx=8, pady=8, sticky="nsew")
                    ttk.Label(card, text="🖼" if x["cover_exists"] else "💿",
                              font=("", 36)).pack()
                    ttk.Label(card, text=x["title"], font=("", 13, "bold"),
                              wraplength=200).pack()
                    ttk.Label(card, text=f"{x['date']}　{fmt_duration(x['duration'])}"
                              + ("　" + ", ".join(x["tags"]) if x["tags"] else ""),
                              wraplength=200).pack()
                wall.configure(scrollregion=wall.bbox("all"))
            else:
                wall.pack_forget(); lb.pack(fill="both", expand=True)
                lb.delete(0, "end")
                if not items:
                    lb.insert("end", T("collection_empty"))
                for x in items:
                    lb.insert("end", f"{x.get('date','')}  {x.get('title','')}  "
                                     f"{fmt_duration(float(x.get('duration') or 0))}  "
                                     + (", ".join(x.get("tags") or [])))
        q_var.trace_add("write", refresh)
        year_box.bind("<<ComboboxSelected>>", refresh)
        tag_box.bind("<<ComboboxSelected>>", refresh)
        refresh()
        tag_var = tk.StringVar()
        trow3 = ttk.Frame(frm2); trow3.pack(fill="x", pady=(10, 0))
        ttk.Label(trow3, text=T("collection_tags")).pack(side="left")
        ttk.Entry(trow3, textvariable=tag_var).pack(side="left", fill="x", expand=True, padx=8)
        def chosen():
            sel = lb.curselection()
            return items[sel[0]] if sel and items and not wall_var.get() else None
        def save_tags():
            x = chosen()
            if x and set_collection_tags(x["output"], tag_var.get().split(",")):
                tag_box.configure(values=[T("collection_all")] + collection_tags_all())
                refresh()
        def open_item():
            x = chosen()
            if x and x.get("output"):
                open_folder_path(Path(x["output"]).parent)
        def export_list():
            path = filedialog.asksaveasfilename(
                defaultextension=".md", initialfile="我的光碟收藏.md",
                filetypes=[("Markdown", "*.md"), ("CSV", "*.csv"), ("JSON", "*.json")])
            if path:
                fmt = Path(path).suffix.lstrip(".").lower() or "md"
                export_collection(Path(path), fmt if fmt in ("md", "csv", "json") else "md")
                status_var.set(path)
        def backup():
            path = filedialog.asksaveasfilename(
                defaultextension=".json", initialfile="收藏目錄備份.json",
                filetypes=[("JSON", "*.json")])
            if path:
                backup_collection(Path(path)); status_var.set(path)
        def restore():
            path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
            if not path:
                return
            try:
                total = restore_collection(Path(path), merge=True)
                year_box.configure(values=[T("collection_all")] + collection_years())
                tag_box.configure(values=[T("collection_all")] + collection_tags_all())
                refresh(); status_var.set(T("collection_count").format(count=total))
            except Exception as e:
                messagebox.showerror(APP_NAME, str(e))
        brow = ttk.Frame(frm2); brow.pack(fill="x", pady=(12, 0))
        ttk.Button(brow, text=T("open_out"), command=open_item).pack(side="left")
        ttk.Button(brow, text="儲存標籤", command=save_tags).pack(side="left", padx=6)
        ttk.Button(brow, text=T("collection_export"), command=export_list).pack(side="left")
        brow2 = ttk.Frame(frm2); brow2.pack(fill="x", pady=(8, 0))
        ttk.Button(brow2, text=T("collection_backup"), command=backup).pack(side="left")
        ttk.Button(brow2, text=T("collection_restore"), command=restore).pack(
            side="left", padx=6)

    def export_chapter_menu_current():
        jobs = state["jobs"]
        if not jobs:
            status_var.set(T("preview_none")); return
        job = max(jobs, key=lambda j: j.duration)
        path = filedialog.asksaveasfilename(
            defaultextension=".html", initialfile=f"{sanitize(job.label)}_章節選單.html",
            filetypes=[("HTML", "*.html")])
        if not path:
            return
        def work():
            out = export_chapter_menu(job, Path(path), lang=lang)
            root.after(0, lambda: status_var.set(str(out)))
        threading.Thread(target=work, daemon=True).start()

    def show_ai_translate():
        import webbrowser
        win = tk.Toplevel(root); win.title(T("ai_translate")); win.geometry("820x780")
        frm2 = ttk.Frame(win, padding=20); frm2.pack(fill="both", expand=True)
        ttk.Label(frm2, text=T("ai_hint"), wraplength=700).pack(anchor="w", pady=(0, 10))
        rec = recommend_ai_providers()
        ttk.Label(frm2, text=T("ai_free_first"), wraplength=700,
                  foreground="#0e7490").pack(anchor="w", pady=(0, 4))
        ttk.Label(frm2, text="推薦次序：" + " → ".join(
            AI_PROVIDERS[k]["name"].split("（")[0] for k in rec), wraplength=740,
            foreground="#0e7490").pack(anchor="w", pady=(0, 10))
        slot_var = tk.StringVar(value="1")
        prov_var = tk.StringVar(value=rec[0])
        key_var = tk.StringVar(); base_var = tk.StringVar(); model_var = tk.StringVar()
        status2 = tk.StringVar(value="")
        def slot_text():
            st = ai_slot_status()
            return "；".join(f"槽位{i}：{v['provider'] or '未設定'}"
                             f"{('（'+v['key_masked']+'）') if v['key_masked'] else ''}"
                             for i, v in st.items())
        status2.set(slot_text())
        for label_key, var, values in (
                ("ai_slot", slot_var, [str(i) for i in range(1, AI_KEY_SLOTS + 1)]),
                ("ai_provider", prov_var, rec + [k for k in AI_PROVIDERS
                                                 if k not in rec])):
            r = ttk.Frame(frm2); r.pack(fill="x", pady=3)
            ttk.Label(r, text=T(label_key), width=16).pack(side="left")
            ttk.Combobox(r, textvariable=var, state="readonly", width=24,
                         values=values).pack(side="left")
        for label_key, var, show in (("ai_key", key_var, "•"),
                                     (None, base_var, ""), (None, model_var, "")):
            r = ttk.Frame(frm2); r.pack(fill="x", pady=3)
            ttk.Label(r, text=T(label_key) if label_key else
                      ("Base URL（自訂先填）" if var is base_var else "模型（留空用預設）"),
                      width=22).pack(side="left")
            ttk.Entry(r, textvariable=var, show=show).pack(
                side="left", fill="x", expand=True)
        txt = tk.Text(frm2, wrap="word", font=("", 12), height=9)
        txt.pack(fill="both", expand=True, pady=(10, 0))
        def render_steps(*_a):
            txt.delete("1.0", "end")
            info = AI_PROVIDERS[prov_var.get()]
            head = (f"【{info['name']}】{info['best_for']}\n"
                    f"費用：{info['cost']}\n私隱：{info['privacy']}\n\n")
            txt.insert("1.0", head + "\n".join(
                ai_signup_steps(prov_var.get(), lang)))
        prov_var.trace_add("write", render_steps); render_steps()
        def save_key():
            try:
                save_ai_slot(int(slot_var.get()), prov_var.get(), key_var.get(),
                             base_var.get(), model_var.get())
                key_var.set(""); status2.set(slot_text() + "（已儲存）")
            except Exception as e:
                messagebox.showerror(APP_NAME, str(e))
        def delete_key():
            delete_ai_slot(int(slot_var.get())); status2.set(slot_text())
        def test_key():
            def work():
                r = ai_test_connection(int(slot_var.get()))
                root.after(0, lambda: status2.set(r["message"]))
            threading.Thread(target=work, daemon=True).start()
        brow = ttk.Frame(frm2); brow.pack(fill="x", pady=(10, 0))
        ttk.Button(brow, text=T("ai_save_key"), command=save_key).pack(side="left")
        ttk.Button(brow, text=T("ai_delete_key"), command=delete_key).pack(side="left", padx=6)
        ttk.Button(brow, text=T("ai_test"), command=test_key).pack(side="left")
        ttk.Button(brow, text=T("ai_signup"), command=lambda: webbrowser.open(
            AI_PROVIDERS[prov_var.get()]["signup_url"]) if
            AI_PROVIDERS[prov_var.get()]["signup_url"] else None).pack(side="left", padx=6)
        trow4 = ttk.Frame(frm2); trow4.pack(fill="x", pady=(14, 0))
        ttk.Label(trow4, text=T("ai_target")).pack(side="left")
        target_var = tk.StringVar(value="en")
        ttk.Combobox(trow4, textvariable=target_var, state="readonly", width=14,
                     values=list(AI_LANG_NAMES)).pack(side="left", padx=6)
        def pick_srt():
            src = filedialog.askopenfilename(filetypes=[("SRT", "*.srt")])
            if not src:
                return
            dest = filedialog.asksaveasfilename(
                defaultextension=".srt",
                initialfile=Path(src).stem + f"_{target_var.get()}.srt")
            if not dest:
                return
            def work():
                r = translate_srt_file(Path(src), Path(dest), target_var.get(),
                                       int(slot_var.get()))
                root.after(0, lambda: status2.set(r["message"]))
            threading.Thread(target=work, daemon=True).start()
        ttk.Button(trow4, text=T("ai_pick_srt"), command=pick_srt).pack(side="left")
        ttk.Label(frm2, textvariable=status2, wraplength=700).pack(anchor="w", pady=(10, 0))

    def show_history():
        win = tk.Toplevel(root); win.title(T("history")); win.geometry("680x420")
        hist = load_history()
        if not hist:
            ttk.Label(win, text=T("history_empty"), font=("", 13)).pack(padx=16, pady=16)
            return
        lb = tk.Listbox(win, font=("", 11), height=14)
        lb.pack(fill="both", expand=True, padx=12, pady=12)
        for h in hist:
            lb.insert("end", f"{h.get('time','')}  {'✓' if h.get('ok') else '✗'}  "
                             f"{h.get('label','')}  [{h.get('preset','')}]")
        def chosen():
            sel = lb.curselection()
            return hist[sel[0]] if sel else None
        def open_out():
            h = chosen()
            if h and h.get("output"):
                open_folder_path(Path(h["output"]).parent)
        def rerun():
            h = chosen()
            if h and h.get("source"):
                source_var.set(h["source"])
                if h.get("preset") in PRESETS:
                    preset_var.set(h["preset"])
                win.destroy(); scan()
        brow = ttk.Frame(win); brow.pack(fill="x", padx=12, pady=(0, 12))
        reg(ttk.Button(brow, text=T("open_out"), command=open_out),
            "open_out").pack(side="left")
        reg(ttk.Button(brow, text=T("rerun"), command=rerun),
            "rerun").pack(side="left", padx=6)

    def about():
        engine = FFMPEG or "未安裝（首次使用會自動下載）"
        if messagebox.askyesno(
                APP_NAME,
                f"{APP_NAME} v{VERSION}\n\n"
                "將 DVD／VCD／Blu-ray（未加密）轉成流暢影片檔，"
                "音軌字幕可揀，編碼全自動。\n\n"
                f"轉換引擎：{engine}\n"
                f"系統：{platform.system()} {platform.machine()}\n\n"
                "遇到問題？撳「是」匯出診斷報告，傳畀支援人員檢查"
                "（報告不含你嘅影片內容）。"):
            path = filedialog.asksaveasfilename(
                defaultextension=".txt", initialfile="DiscToVideo診斷報告.txt")
            if path:
                Path(path).write_text(
                    f"{APP_NAME} v{VERSION}\n系統: {platform.platform()}\n"
                    f"Python: {platform.python_version()}\n引擎: {engine}\n"
                    f"可用編碼器: {', '.join(sorted(available_encoders()))}\n",
                    encoding="utf-8")
                messagebox.showinfo(APP_NAME, "診斷報告已儲存。")

    # 專業設定變數（預設值 = 一鍵模式，唔開都得）
    pro_vars = {
        "quality": tk.StringVar(value=""), "speed": tk.StringVar(value="medium"),
        "target_size": tk.StringVar(value=""), "crop": tk.StringVar(value="none"),
        "denoise": tk.StringVar(value="none"), "sharpen": tk.BooleanVar(value=False),
        "max_height": tk.StringVar(value=""), "rotate": tk.StringVar(value="0"),
        "loudnorm": tk.BooleanVar(value=False), "downmix": tk.StringVar(value="original"),
        "audio_delay": tk.StringVar(value="0"), "split_chapters": tk.BooleanVar(value=False),
        "preview": tk.StringVar(value=""), "verify": tk.BooleanVar(value=False),
        "thumbnail": tk.BooleanVar(value=False), "main_only": tk.BooleanVar(value=False),
        "meta_title": tk.StringVar(value=""), "meta_year": tk.StringVar(value=""),
        "filename_template": tk.StringVar(value="{title}_{date}_{preset}"),
        "eject": tk.BooleanVar(value=False),
        "export_subtitles": tk.StringVar(value=""),
        "auto_cover": tk.BooleanVar(value=False),
        "embed_cover": tk.BooleanVar(value=False),
        "open_when_done": tk.BooleanVar(value=False),
        "notify_when_done": tk.BooleanVar(value=True),
        "sound_when_done": tk.BooleanVar(value=False),
        "remove_silence": tk.BooleanVar(value=False),
        "sub_style": tk.StringVar(value="large"),
        "sub_font_size": tk.StringVar(value=""),
        "sub_color": tk.StringVar(value=""),
        "sub_bg": tk.StringVar(value=""),
        "sub_position": tk.StringVar(value=""),
        "sub_offset": tk.StringVar(value="0"),
    }

    def open_pro():
        win = tk.Toplevel(root)
        win.title("專業設定（唔改都得，預設已調好）")
        win.geometry("560x640")
        canvas = tk.Canvas(win)
        scroll = ttk.Scrollbar(win, orient="vertical", command=canvas.yview)
        body = ttk.Frame(canvas, padding=16)
        body.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=body, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        r = 0
        def section(text):
            nonlocal r
            ttk.Label(body, text=text, font=("", 13, "bold")).grid(
                row=r, column=0, columnspan=2, sticky="w", pady=(14, 4)); r += 1
        def entry(label, key, hint=""):
            nonlocal r
            ttk.Label(body, text=label).grid(row=r, column=0, sticky="w", pady=2)
            ttk.Entry(body, textvariable=pro_vars[key], width=24).grid(row=r, column=1, sticky="w")
            if hint:
                ttk.Label(body, text=hint, foreground="#555").grid(row=r+1, column=1, sticky="w")
                r += 1
            r += 1
        def combo(label, key, values):
            nonlocal r
            ttk.Label(body, text=label).grid(row=r, column=0, sticky="w", pady=2)
            ttk.Combobox(body, textvariable=pro_vars[key], state="readonly",
                         values=values, width=22).grid(row=r, column=1, sticky="w")
            r += 1
        def check(label, key):
            nonlocal r
            ttk.Checkbutton(body, text=label, variable=pro_vars[key]).grid(
                row=r, column=0, columnspan=2, sticky="w", pady=2); r += 1
        section("畫質同檔案大小")
        entry("品質 CRF（留空=預設18）", "quality", "細=畫質高檔案大；16 近無損，23 較細")
        combo("編碼速度", "speed", ["ultrafast", "veryfast", "fast", "medium", "slow", "veryslow"])
        entry("目標檔案大小 MB（留空=唔限）", "target_size", "填咗會兩遍編碼瞄準大小")
        entry("最高解析度高度（留空=原大小）", "max_height", "例如 720 / 1080")
        section("畫面處理")
        combo("去黑邊", "crop", ["none", "auto"])
        combo("降噪", "denoise", ["none", "light", "strong"])
        check("銳化", "sharpen")
        combo("旋轉", "rotate", ["0", "90", "180", "270"])
        section("聲音")
        check("音量正規化（EBU R128，唔會忽大忽細）", "loudnorm")
        combo("聲道", "downmix", ["original", "stereo", "mono"])
        entry("音畫同步微調 ms", "audio_delay", "正數=聲音延後，負數=提早")
        section("標題同章節")
        check("只轉主片（跳過選單/預告/花絮）", "main_only")
        check("按章節分割成多個檔案", "split_chapters")
        entry("只轉預覽片段秒數（留空=全片）", "preview")
        section("靜音同字幕樣式")
        check("自動剪走長靜音段", "remove_silence")
        combo("燒入字幕樣式", "sub_style", list(SUBTITLE_STYLES))
        entry("字幕字體大小（留空=樣式預設）", "sub_font_size")
        entry("字幕顏色（white/yellow/#RRGGBB）", "sub_color")
        entry("字幕底色", "sub_bg")
        combo("字幕位置", "sub_position", ["", "bottom", "top", "middle"])
        entry("字幕時間偏移秒（正=延後）", "sub_offset")
        section("檔案同驗證")
        entry("影片標題（元資料）", "meta_title")
        entry("年份", "meta_year")
        entry("檔名範本", "filename_template", "可用 {title} {preset} {date}")
        check("完成後抽封面圖", "thumbnail")
        combo("字幕另存", "export_subtitles", ["", "srt", "vtt", "both"])
        check("自動封面（避黑幀）", "auto_cover")
        check("封面嵌入影片檔", "embed_cover")
        check("完成後自動開資料夾", "open_when_done")
        check("完成通知", "notify_when_done")
        check("完成音效", "sound_when_done")
        check("全片解碼驗證 + SHA-256 報告", "verify")
        check("完成後彈出光碟", "eject")
        ttk.Checkbutton(body, text=T("disc_watch"),
                        variable=disc_watch_var).grid(
            row=r, column=0, columnspan=2, sticky="w", pady=2); r += 1
        ttk.Button(body, text="完成", command=win.destroy).grid(
            row=r+1, column=0, columnspan=2, pady=16)

    def build_pro() -> ProOptions:
        def num(key, cast, default):
            try:
                v = pro_vars[key].get().strip()
                return cast(v) if v else default
            except Exception:
                return default
        return ProOptions(
            quality=num("quality", int, None), speed=pro_vars["speed"].get(),
            target_size_mb=num("target_size", float, 0.0),
            crop=pro_vars["crop"].get(), denoise=pro_vars["denoise"].get(),
            sharpen=pro_vars["sharpen"].get(),
            max_height=num("max_height", int, 0),
            rotate=int(pro_vars["rotate"].get()),
            loudnorm=pro_vars["loudnorm"].get(),
            downmix=pro_vars["downmix"].get(),
            audio_delay_ms=num("audio_delay", int, 0),
            split_chapters=pro_vars["split_chapters"].get(),
            preview_seconds=num("preview", float, 0.0),
            verify=pro_vars["verify"].get(),
            thumbnail=pro_vars["thumbnail"].get(),
            meta_title=pro_vars["meta_title"].get(),
            meta_year=pro_vars["meta_year"].get(),
            filename_template=pro_vars["filename_template"].get() or "{title}_{date}_{preset}",
            export_subtitles=pro_vars["export_subtitles"].get(),
            auto_cover=pro_vars["auto_cover"].get(),
            embed_cover=pro_vars["embed_cover"].get(),
            open_when_done=pro_vars["open_when_done"].get(),
            notify_when_done=pro_vars["notify_when_done"].get(),
            sound_when_done=pro_vars["sound_when_done"].get(),
            remove_silence=pro_vars["remove_silence"].get(),
            sub_style=pro_vars["sub_style"].get(),
            sub_font_size=num("sub_font_size", int, 0),
            sub_color=pro_vars["sub_color"].get().strip(),
            sub_bg=pro_vars["sub_bg"].get().strip(),
            sub_position=pro_vars["sub_position"].get(),
            sub_offset=num("sub_offset", float, 0.0))

    log = tk.Text(adv_frame, height=6, font=("", 10))
    log.pack(fill="both", expand=True, pady=(8, 0))

    def say(msg: str):
        log.insert("end", msg + "\n"); log.see("end")

    def pick(fn):
        p = fn()
        if p:
            source_var.set(p)
            scan()

    def scan():
        if not source_var.get().strip():
            return
        status_var.set("偵測緊光碟內容…")
        def work():
            try:
                jobs = discover(Path(source_var.get().strip()))
                state["jobs"] = jobs
                root.after(0, show_jobs, jobs)
            except Exception as e:
                root.after(0, lambda: (status_var.set(str(e)),
                                       messagebox.showerror(APP_NAME, str(e))))
        threading.Thread(target=work, daemon=True).start()

    def show_tracks(job):
        for col in (audio_col, sub_col):
            for w in col.winfo_children()[1:]:
                w.destroy()
        key = id(job)
        if key not in state["track_vars"]:
            state["track_vars"][key] = {
                "audio": [(t["index"], tk.BooleanVar(value=True))
                          for t in job.audio_tracks()],
                "subs": [(t["index"], tk.BooleanVar(value=True))
                         for t in job.subtitle_tracks()],
            }
        tv = state["track_vars"][key]
        if not job.audio_tracks():
            ttk.Label(audio_col, text="（冇音軌）").pack(anchor="w")
        for n, (t, (_i, var)) in enumerate(zip(job.audio_tracks(), tv["audio"]), 1):
            ttk.Checkbutton(audio_col, text=track_label(t, n),
                            variable=var).pack(anchor="w")
        if not job.subtitle_tracks():
            ttk.Label(sub_col, text="（冇字幕）").pack(anchor="w")
        for n, (t, (_i, var)) in enumerate(zip(job.subtitle_tracks(), tv["subs"]), 1):
            ttk.Checkbutton(sub_col, text=track_label(t, n),
                            variable=var).pack(anchor="w")

    def show_jobs(jobs):
        listbox.delete(0, "end")
        for j in jobs:
            listbox.insert("end", f"{j.label}   [{j.summary}]")
        status_var.set(f"偵測到 {len(jobs)} 個標題。第 2 步：揀音軌字幕同用途，撳「一鍵轉換」。")
        if jobs:
            listbox.selection_set(0)
            show_tracks(jobs[0])
            update_summary()

    def on_select(_event=None):
        sel = listbox.curselection()
        if sel and state["jobs"]:
            show_tracks(state["jobs"][sel[0]])
    listbox.bind("<<ListboxSelect>>", on_select)

    def open_folder():
        p = Path(output_var.get()); p.mkdir(parents=True, exist_ok=True)
        if platform.system() == "Windows":
            os.startfile(p)  # noqa: S606
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])

    def start():
        if state["busy"]:
            return
        simple = mode_var.get() == "normal"
        if not simple and any(i.status != "done" for i in state["queue"]):
            state["cancel"] = threading.Event()
            state["busy"] = True
            start_btn.state(["disabled"]); start_btn_normal.state(["disabled"])
            def qwork():
                run_queue(state["queue"], QUEUE_FILE,
                          lambda f, m: root.after(0, lambda: (
                              set_progress(f), status_var.set(m))),
                          state["cancel"], build_pro())
                done = sum(1 for i in state["queue"] if i.status == "done")
                def qfinish():
                    state["busy"] = False
                    start_btn.state(["!disabled"]); start_btn_normal.state(["!disabled"])
                    refresh_queue_label()
                    status_var.set(f"佇列完成 {done}/{len(state['queue'])}。")
                    notify_done(APP_NAME, f"批量佇列完成 {done}/{len(state['queue'])}")
                    if done:
                        open_folder()
                root.after(0, qfinish)
            threading.Thread(target=qwork, daemon=True).start()
            return
        if not state["jobs"]:
            scan()
            status_var.set("先偵測光碟，偵測完再撳一次「一鍵轉換」。")
            return
        sel = [] if simple else listbox.curselection()
        jobs = [state["jobs"][i] for i in sel] or state["jobs"]
        if simple and jobs:      # 普通模式只轉主片，唔使揀標題
            jobs = [max(jobs, key=lambda j: j.duration)]
        if not simple and pro_vars["main_only"].get() and jobs:
            jobs = [max(jobs, key=lambda j: j.duration)]
        if clip_start_var.get().strip() or clip_end_var.get().strip():
            try:
                for job in jobs:
                    apply_clip(job, clip_start_var.get(), clip_end_var.get())
            except ValueError as e:
                status_var.set(str(e))
                return
        state["cancel"] = threading.Event()
        state["busy"] = True
        start_btn.state(["disabled"]); start_btn_normal.state(["disabled"])
        mode_map = {"自動（推薦）": "auto", "保留可開關字幕": "keep",
                    "燒入畫面": "burn", "OCR 轉文字字幕": "ocr", "唔要字幕": "none"}
        if simple:
            apply_simple_defaults(jobs)
        for job in ([] if simple else jobs):
            tv = state["track_vars"].get(id(job))
            if tv:
                job.selected_audio = {i for i, v in tv["audio"] if v.get()}
                job.selected_subs = {i for i, v in tv["subs"] if v.get()}
            job.subtitle_mode = mode_map[sub_mode_var.get()]
        preset, out_dir = preset_var.get(), Path(output_var.get())
        hw = "auto" if simple else hw_var.get()
        smooth = True if simple else smooth_var.get()
        pro = ProOptions() if simple else build_pro()
        cfg2 = load_config()
        cfg2.update({"output": output_var.get(), "preset": preset,
                     "hw": hw, "smooth": smooth, "lang": lang,
                     "mode": mode_var.get()})
        save_config(cfg2)

        def work():
            done = 0
            for job in jobs:
                def prog(frac, msg):
                    root.after(0, lambda f=frac, m=msg: (set_progress(f),
                                                         status_var.set(m)))
                r = convert(job, preset, out_dir, hw, prog, state["cancel"], smooth, pro)
                done += r.ok
                if r.ok and r.output:
                    state["last_output"] = str(r.output)
                root.after(0, say, ("✓ " if r.ok else "✗ ") + r.message)
                for w in r.warnings:
                    root.after(0, say, "注意：" + w)
            root.after(0, finish, done, len(jobs))

        def finish(done, total):
            state["busy"] = False
            start_btn.state(["!disabled"]); start_btn_normal.state(["!disabled"])
            set_progress(1.0 if done == total else 0)
            if simple:
                status_var.set(T("simple_done") if done == total else T("simple_fail"))
            else:
                status_var.set(f"完成 {done}/{total}。檔案喺：{output_var.get()}")
            completion_actions(Path(output_var.get()), pro,
                               f"轉換完成 {done}/{total}")
            if done and not pro.open_when_done:
                open_folder()
                if pro_vars["eject"].get():
                    eject_disc()

        threading.Thread(target=work, daemon=True).start()

    def _first_job():
        if not state["jobs"]:
            status_var.set(T("step1"))
            return None
        job = state["jobs"][0]
        if clip_start_var.get().strip() or clip_end_var.get().strip():
            apply_clip(job, clip_start_var.get(), clip_end_var.get())
        return job

    def merge_selected():
        sel = list(listbox.curselection())
        jobs = [state["jobs"][i] for i in sel] or state["jobs"]
        if len(jobs) < 2:
            messagebox.showinfo(APP_NAME, "合併至少要揀兩個標題。")
            return
        def work():
            r = merge_jobs(jobs, Path(output_var.get()), preset_var.get(),
                           pro=build_pro())
            root.after(0, lambda: (status_var.set(r.message), say(r.message)))
        threading.Thread(target=work, daemon=True).start()

    def silence_report():
        job = _first_job()
        if not job:
            return
        def work():
            found = detect_silences(job)
            text = (tr("silence_found", lang).format(count=len(found)) + "\n"
                    + "\n".join(f"{fmt_duration(a)} → {fmt_duration(b)}"
                                 for a, b in found)) if found else tr("silence_none", lang)
            root.after(0, lambda: messagebox.showinfo(APP_NAME, text))
        threading.Thread(target=work, daemon=True).start()

    def anim_export(fmt):
        job = _first_job()
        if not job:
            return
        def work():
            r = export_animated(job, Path(output_var.get()), fmt)
            root.after(0, lambda: (status_var.set(r.message), say(r.message)))
        threading.Thread(target=work, daemon=True).start()

    def audio_export():
        job = _first_job()
        if not job:
            return
        def work():
            made = export_audio_tracks(job, Path(output_var.get()))
            root.after(0, lambda: status_var.set(
                f"音軌分軌完成 {len(made)} 個檔案。"))
        threading.Thread(target=work, daemon=True).start()

    def waveform_export():
        job = _first_job()
        if not job:
            return
        out_png = waveform_png(job, Path(output_var.get())
                               / f"{sanitize(job.label)}_波形.png")
        status_var.set(f"波形圖：{out_png}" if out_png else "波形圖匯出失敗。")

    # 光碟插入偵測：定時檢查，偵測到先問，唔自動轉換
    watcher = DiscWatcher()
    def watch_disc():
        if disc_watch_var.get() and not state["busy"]:
            new = watcher.poll()
            if new:
                if messagebox.askyesno(APP_NAME, T("disc_detected")):
                    source_var.set(str(new[0]))
                    scan()
                    status_var.set(T("disc_detected"))
        root.after(5000, watch_disc)
    root.after(5000, watch_disc)

    set_mode(mode_var.get())
    if not FFMPEG or not FFPROBE:
        if messagebox.askyesno(
                APP_NAME,
                "首次使用需要下載轉換引擎（約 30–80 MB，只需一次）。\n"
                "而家自動下載安裝嗎？"):
            status_var.set("下載緊轉換引擎，請稍候…")
            def install():
                try:
                    setup_ffmpeg(lambda m: root.after(0, status_var.set, m))
                    root.after(0, status_var.set,
                               "引擎安裝完成。第 1 步：放入光碟，揀光碟機。")
                except Exception as e:
                    root.after(0, lambda: messagebox.showerror(
                        APP_NAME, f"自動安裝失敗：{e}\n請跟 README 手動安裝。"))
            threading.Thread(target=install, daemon=True).start()
    apply_a11y()
    root.bind_all(SHORTCUTS["start"], lambda _e: start())
    root.bind_all(SHORTCUTS["cancel"], lambda _e: state["cancel"].set())
    root.bind_all(SHORTCUTS["toggle_mode"],
                  lambda _e: set_mode("advanced" if mode_var.get() == "normal" else "normal"))
    root.bind_all(SHORTCUTS["mode_normal"], lambda _e: set_mode("normal"))
    root.bind_all(SHORTCUTS["mode_advanced"], lambda _e: set_mode("advanced"))
    root.bind_all(SHORTCUTS["open_source"], lambda _e: pick(lambda: filedialog.askdirectory()))
    _open = os.environ.get("DISC2VIDEO_OPEN", "")
    if _open == "collection":
        root.after(600, show_collection)
    elif _open == "ai_translate":
        set_mode("advanced"); root.after(600, show_ai_translate)
    elif _open == "wizard":
        root.after(600, show_wizard)
    elif _open == "quality":
        root.after(600, lambda: show_quality(os.environ.get("DISC2VIDEO_QUALITY_FILE", "")))
    elif wizard_needed(load_config()) and not os.environ.get("DISC2VIDEO_NO_WIZARD"):
        root.after(800, show_wizard)
    root.mainloop()
    return 0

def main() -> int:
    # Windows 主控台預設 cp1252，印中文標題會 UnicodeEncodeError；
    # 打包版（無主控台）出錯仲會彈對話框卡死。強制 UTF-8＋容錯。
    for _stream in (sys.stdout, sys.stderr):
        try:
            if _stream is not None:
                _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description=APP_NAME)
    ap.add_argument("source", nargs="*", help="光碟機 / VIDEO_TS / MPEGAV / BDMV / ISO / 影片檔（可多個=批量佇列）；唔填就開圖形介面")
    ap.add_argument("--preset", choices=list(PRESETS), default="universal",
                    help="輸出用途（預設 universal 一鍵通用 MP4）")
    ap.add_argument("--output", help="輸出資料夾")
    ap.add_argument("--hw", choices=["auto", "cpu", "nvenc", "qsv", "amf", "videotoolbox"],
                    default="auto", help="硬件加速（預設 auto，失敗自動改 CPU）")
    ap.add_argument("--list", action="store_true", help="只偵測同列出標題，唔轉換")
    ap.add_argument("--audio", metavar="1,2|all|none", default="all",
                    help="揀音軌（預設 all 全部保留；例如 --audio 1 只留第一條）")
    ap.add_argument("--subtitle", metavar="1,2|all|none", default="all",
                    help="揀字幕（預設 all 全部保留）")
    ap.add_argument("--subtitle-mode", choices=["auto", "keep", "burn", "none", "ocr"],
                    default="auto",
                    help="auto=MP4燒入DVD圖像字幕、MKV保留可選（預設）；keep=只保留可選軌；burn=燒入畫面；none=唔要字幕")
    ap.add_argument("--no-smooth", action="store_true",
                    help="關閉流暢優先（預設開：交錯畫面還原成雙倍幀率逐行）")
    ap.add_argument("--yes", action="store_true", help="唔使確認直接轉換")
    pro = ap.add_argument_group("專業設定（唔填用預設）")
    pro.add_argument("--main-only", action="store_true", help="只轉主片（跳過選單/預告/花絮）")
    pro.add_argument("--min-minutes", type=float, default=0, help="只轉長過指定分鐘嘅標題")
    pro.add_argument("--quality", type=int, default=None, help="CRF 品質（細=高畫質大檔案，預設18）")
    pro.add_argument("--speed", default="medium", help="編碼速度 ultrafast..veryslow")
    pro.add_argument("--target-size", type=float, default=0, metavar="MB", help="目標檔案大小，兩遍編碼")
    pro.add_argument("--crop", default="none", help="去黑邊：auto 或 W:H:X:Y")
    pro.add_argument("--denoise", choices=["none", "light", "strong"], default="none", help="降噪")
    pro.add_argument("--sharpen", action="store_true", help="銳化")
    pro.add_argument("--brightness", type=float, default=0.0)
    pro.add_argument("--contrast", type=float, default=1.0)
    pro.add_argument("--saturation", type=float, default=1.0)
    pro.add_argument("--rotate", type=int, choices=[0, 90, 180, 270], default=0)
    pro.add_argument("--max-height", type=int, default=0, help="最高解析度高度，如 720")
    pro.add_argument("--fps", type=float, default=0, help="指定幀率（預設保留原幀率最流暢）")
    pro.add_argument("--loudnorm", action="store_true", help="EBU R128 音量正規化")
    pro.add_argument("--audio-gain", type=float, default=0.0, metavar="dB")
    pro.add_argument("--downmix", choices=["original", "stereo", "mono"], default="original")
    pro.add_argument("--audio-delay", type=int, default=0, metavar="ms", help="音畫同步微調")
    pro.add_argument("--split-chapters", action="store_true", help="按章節分割")
    pro.add_argument("--preview", type=float, default=0, metavar="秒", help="只轉中段預覽")
    pro.add_argument("--verify", action="store_true", help="全片解碼驗證+SHA-256報告")
    pro.add_argument("--thumbnail", action="store_true", help="抽封面圖")
    pro.add_argument("--meta-title", default="")
    pro.add_argument("--meta-year", default="")
    pro.add_argument("--meta-genre", default="")
    pro.add_argument("--filename-template", default="{title}_{date}_{preset}", help="可用 {title} {preset} {date}")
    pro.add_argument("--eject", action="store_true", help="完成後彈出光碟")
    ap.add_argument("--preflight", action="store_true", help="轉換前預檢報告（加 --yes 先會繼續轉）")
    ap.add_argument("--export-subtitles", choices=["", "srt", "vtt", "both"], default="",
                    help="文字字幕另存 SRT/VTT")
    ap.add_argument("--auto-cover", action="store_true", help="自動抽代表幀封面（避黑幀）")
    ap.add_argument("--embed-cover", action="store_true", help="封面嵌入 MP4/MKV")
    ap.add_argument("--open-when-done", action="store_true", help="完成後自動開輸出資料夾")
    ap.add_argument("--no-notify", action="store_true", help="關閉完成通知")
    ap.add_argument("--done-sound", action="store_true", help="完成音效")
    ap.add_argument("--history", action="store_true", help="列出最近轉換紀錄")
    ap.add_argument("--export-settings", default="", metavar="檔案", help="匯出設定 JSON（唔含個人路徑）")
    ap.add_argument("--import-settings", default="", metavar="檔案", help="匯入設定 JSON")
    ap.add_argument("--queue-file", default="", help="批量佇列狀態檔（預設 ~/.disc2video/queue.json）")
    ap.add_argument("--resume", default="", metavar="佇列檔", help="續跑未完成嘅批量佇列")
    ap.add_argument("--thumbnails", default="", metavar="資料夾", help="偵測時抽標題縮圖去指定資料夾")
    ap.add_argument("--lang", choices=list(LANGS), default="zh-Hant", help="介面語言")
    ap.add_argument("--preview-clip", type=float, default=0, metavar="秒",
                    help="抽取預覽片段（預設15秒）去輸出資料夾，唔做正式轉換")
    ap.add_argument("--preview-frames", type=int, default=0, metavar="幀數",
                    help="抽幀序列預覽圖去輸出資料夾")
    ap.add_argument("--upload-guide", default="", metavar="平台",
                    help="顯示上載平台引導（youtube_unlisted/google_drive/whatsapp/telegram/vimeo/internal 等）")
    ap.add_argument("--check-i18n", action="store_true",
                    help="檢查三語介面字串齊全（缺漏回傳非零）")
    ap.add_argument("--clip-start", default="", metavar="分:秒|f幀", help="片段開始（如 1:30 或 f250）")
    ap.add_argument("--clip-end", default="", metavar="分:秒|f幀", help="片段結束")
    ap.add_argument("--merge", action="store_true", help="多來源/多標題合併成一條影片（章節保留）")
    ap.add_argument("--merge-label", default="合併影片", help="合併輸出名")
    ap.add_argument("--remove-silence", action="store_true", help="自動剪走長靜音段")
    ap.add_argument("--silence-min", type=float, default=1.0, metavar="秒", help="靜音段最短秒數")
    ap.add_argument("--silence-report", action="store_true", help="只列出靜音段唔轉換")
    ap.add_argument("--sub-style", choices=list(SUBTITLE_STYLES), default="large", help="燒入字幕樣式")
    ap.add_argument("--sub-font-size", type=int, default=0, help="燒入字幕字體大小（0=樣式預設）")
    ap.add_argument("--sub-color", default="", help="字幕顏色 white/yellow/#RRGGBB")
    ap.add_argument("--sub-bg", default="", help="字幕底色")
    ap.add_argument("--sub-position", choices=["", "bottom", "top", "middle"], default="", help="字幕位置")
    ap.add_argument("--sub-offset", type=float, default=0.0, metavar="秒", help="字幕時間偏移（正=延後）")
    ap.add_argument("--gif", action="store_true", help="匯出 GIF 動圖（用 --clip-start/end 揀片段）")
    ap.add_argument("--webp", action="store_true", help="匯出 WebP 動圖")
    ap.add_argument("--anim-width", type=int, default=480, help="動圖寬度")
    ap.add_argument("--anim-fps", type=int, default=12, help="動圖幀率")
    ap.add_argument("--audio-tracks", action="store_true", help="每條音軌分軌匯出 MP3")
    ap.add_argument("--waveform", action="store_true", help="匯出音訊波形圖 PNG")
    ap.add_argument("--setup-ffmpeg", action="store_true",
                    help="自動下載安裝 FFmpeg 引擎（首次使用）")
    ap.add_argument("--list-presets", action="store_true", help="列出自訂預設")
    ap.add_argument("--save-preset", default="", metavar="名", help="將目前專業參數儲存做自訂預設")
    ap.add_argument("--custom-preset", default="", metavar="名", help="套用自訂預設轉換")
    ap.add_argument("--export-presets", default="", metavar="檔案", help="匯出預設分享檔")
    ap.add_argument("--import-presets", default="", metavar="檔案", help="匯入預設分享檔")
    ap.add_argument("--batch-rename", default="", metavar="範本",
                    help="批次改名來源檔案：{n} {n:03d} {name}")
    ap.add_argument("--no-verify", action="store_true", help="關閉完成後自動驗證（預設開）")
    ap.add_argument("--ai-guide", action="store_true",
                    help="字幕翻譯 AI 引導：推薦供應商同申請步驟（進階）")
    ap.add_argument("--ai-budget", choices=["free", "low", "quality"], default="low")
    ap.add_argument("--ai-privacy", choices=["normal", "high"], default="normal")
    ap.add_argument("--ai-slots", action="store_true", help="列出 AI Key 槽位（遮罩）")
    ap.add_argument("--ai-slot", type=int, default=1, help="AI 槽位 1-5（含本地免 Key）")
    ap.add_argument("--ai-provider", default="", help="儲存 Key 用嘅供應商")
    ap.add_argument("--ai-save-key-env", action="store_true",
                    help="由環境變數 DISC2VIDEO_AI_KEY 儲存 Key（唔好用指令參數傳 Key）")
    ap.add_argument("--ai-delete-key", action="store_true", help="刪除指定槽位 Key")
    ap.add_argument("--ai-test", action="store_true", help="測試 AI 連線（自帶 Key）")
    ap.add_argument("--translate-srt", default="", metavar="SRT檔",
                    help="用自帶 AI Key 翻譯 SRT（無 Key 匯出原文）")
    ap.add_argument("--translate-to", choices=list(AI_LANG_NAMES), default="en")
    ap.add_argument("--collection", action="store_true", help="列出光碟收藏目錄")
    ap.add_argument("--collection-search", default="", metavar="關鍵字")
    ap.add_argument("--collection-export", default="", metavar="檔案",
                    help="匯出收藏清單（.md/.csv/.json）")
    ap.add_argument("--chapter-menu", action="store_true",
                    help="匯出章節選單 HTML 去輸出資料夾")
    ap.add_argument("--wizard", action="store_true",
                    help="顯示首次引導精靈步驟同目前設定（圖形介面首次開啟自動彈出）")
    ap.add_argument("--reset-wizard", action="store_true",
                    help="重置引導精靈，下次開圖形介面再問一次")
    ap.add_argument("--collection-year", default="", metavar="年份",
                    help="收藏目錄按年份篩選")
    ap.add_argument("--collection-tag", default="", metavar="標籤",
                    help="收藏目錄按標籤篩選")
    ap.add_argument("--collection-duplicates", action="store_true",
                    help="偵測可能重複收藏")
    ap.add_argument("--collection-backup", default="", metavar="檔案",
                    help="備份收藏目錄 JSON")
    ap.add_argument("--collection-restore", default="", metavar="檔案",
                    help="還原收藏目錄（合併去重）")
    ap.add_argument("--quality-report", default="", metavar="影片檔",
                    help="轉換品質報告：流暢/音畫同步/字幕軌/大小/驗證")
    ap.add_argument("--quality-export", default="", metavar="檔案",
                    help="匯出品質報告（.html/.md/.json，配合 --quality-report）")
    ap.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    ap.add_argument("--check-update", action="store_true", help="即時檢查有冇新版本（溫和提示，唔強制更新）")
    args = ap.parse_args()
    if args.check_update:
        return _check_update_cli(args.lang)
    if getattr(args, "check_i18n", False):
        report = check_i18n()
        print(f"三語檢查：{report['strings']} 個介面字串、{report['presets']} 個預設名 × "
              f"{len(report['langs'])} 語言；缺漏 {len(report['missing'])}")
        for m in report["missing"]:
            print(f"  缺漏：{m}")
        return 0 if report["ok"] else 1
    if args.setup_ffmpeg:
        try:
            f, p = setup_ffmpeg(print)
            print(f"引擎安裝完成：{f}")
            return 0
        except Exception as e:
            print(f"安裝失敗：{e}", file=sys.stderr)
            return 2
    if args.list_presets:
        for name, entry in list_custom_presets().items():
            print(f"{name}  [{entry.get('base','')}]  {entry.get('options',{})}")
        return 0
    if args.export_presets:
        print(f"預設已匯出：{export_presets(Path(args.export_presets))}")
        return 0
    if args.import_presets:
        print("已匯入預設：" + ", ".join(import_presets(Path(args.import_presets))))
        return 0
    if args.save_preset:
        opts = {"quality": args.quality, "speed": args.speed,
                "target_size_mb": args.target_size, "max_height": args.max_height,
                "loudnorm": args.loudnorm, "downmix": args.downmix,
                "filename_template": args.filename_template}
        save_custom_preset(args.save_preset, args.preset, opts)
        print(f"自訂預設已儲存：{args.save_preset}")
        return 0
    if args.batch_rename and args.source:
        for src, dest in batch_rename([Path(x) for x in args.source], args.batch_rename):
            print(f"{src.name} -> {dest.name}")
        return 0
    if args.history:
        hist = load_history()
        if not hist:
            print(tr("history_empty", args.lang))
        for h in hist:
            print(f"{h.get('time','')}  {'✓' if h.get('ok') else '✗'}  "
                  f"{h.get('label','')}  [{h.get('preset','')}]  {h.get('output') or h.get('message','')}")
        return 0
    if args.export_settings:
        print(f"設定已匯出：{export_settings(load_config(), Path(args.export_settings))}")
        return 0
    if args.import_settings:
        cfg = load_config(); cfg.update(import_settings(Path(args.import_settings)))
        save_config(cfg); print("設定已匯入。"); return 0
    if args.custom_preset:
        try:
            args.preset, _ = apply_custom_preset(args.custom_preset)
        except Exception as e:
            print(str(e), file=sys.stderr); return 2
    if args.ai_guide:
        rec = recommend_ai_providers(budget=args.ai_budget, privacy=args.ai_privacy)
        print(tr("ai_hint", args.lang))
        print(tr("ai_free_first", args.lang))
        for k in rec:
            info = AI_PROVIDERS[k]
            print(f"\n【{info['name']}】{info['best_for']}｜{info['cost']}｜{info['privacy']}"
                  + (f"｜硬件：{info['hardware']}｜模型：{info['model_size']}"
                     if info.get("hardware") else ""))
            print("\n".join(ai_signup_steps(k, args.lang)))
        return 0
    if args.ai_save_key_env:
        key = os.environ.get("DISC2VIDEO_AI_KEY", "")
        provider = args.ai_provider or guess_ai_provider(key) or "openai"
        try:
            st = save_ai_slot(args.ai_slot, provider, key)
        except Exception as e:
            print(str(e), file=sys.stderr); return 2
        print(f"已儲存槽位 {st['slot']}：{st['provider']} {st['key_masked']}（只存本機）")
        return 0
    if args.ai_delete_key:
        print("已刪除。" if delete_ai_slot(args.ai_slot) else "該槽位冇 Key。")
        return 0
    if args.ai_slots:
        for v in ai_slot_status().values():
            print(f"槽位{v['slot']}：{v['provider'] or '未設定'} {v['key_masked']} {v['model']}")
        return 0
    if args.ai_test:
        r = ai_test_connection(args.ai_slot)
        print(r["message"]); return 0 if r["ok"] else 1
    if args.translate_srt:
        src = Path(args.translate_srt)
        out_dir = Path(args.output).expanduser() if args.output else src.parent
        dest = out_dir / f"{src.stem}_{args.translate_to}.srt"
        r = translate_srt_file(src, dest, args.translate_to, args.ai_slot)
        print(r["message"]); print(dest)
        return 0 if r["ok"] else 1
    if args.collection_export:
        fmt = Path(args.collection_export).suffix.lstrip(".").lower() or "md"
        print(export_collection(Path(args.collection_export),
                                fmt if fmt in ("md", "csv", "json") else "md"))
        return 0
    if args.wizard:
        cfg = load_config()
        print(tr("wizard_welcome", args.lang))
        for i, step_name in enumerate(WIZARD_STEPS, 1):
            print(tr("wizard_progress", args.lang).format(n=i, total=len(WIZARD_STEPS))
                  + f"：{step_name}")
        print(wizard_defaults(cfg))
        print("已完成引導" if not wizard_needed(cfg) else "未完成引導：開圖形介面會自動彈出，可跳過。")
        return 0
    if args.reset_wizard:
        save_config(reset_wizard(load_config()))
        print("引導精靈已重置，下次開圖形介面會再問一次。")
        return 0
    if args.collection_backup:
        print(backup_collection(Path(args.collection_backup))); return 0
    if args.collection_restore:
        try:
            total = restore_collection(Path(args.collection_restore), merge=True)
        except Exception as e:
            print(str(e), file=sys.stderr); return 2
        print(tr("collection_count", args.lang).format(count=total)); return 0
    if args.collection_duplicates:
        dups = find_duplicate_collection()
        print(tr("collection_duplicates", args.lang).format(count=len(dups))
              if dups else tr("collection_no_duplicates", args.lang))
        for group in dups:
            for x in group:
                print(f"  {x.get('date','')}  {x.get('title','')}  {x.get('output','')}")
        return 0
    if args.quality_report:
        target = Path(args.quality_report)
        if args.quality_export:
            print(export_quality_report(target, Path(args.quality_export),
                                        verify=True, lang=args.lang))
        report = quality_report(target, verify=True)
        print(quality_report_text(report, args.lang, simple=True))
        print(quality_report_text(report, args.lang))
        return 0 if report["ok"] else 1
    if args.collection or args.collection_search or args.collection_year or args.collection_tag:
        items = filter_collection(args.collection_search, args.collection_year,
                                  args.collection_tag)
        if not items:
            print(tr("collection_empty", args.lang))
        for x in items:
            print(f"{x.get('date','')}  {x.get('title','')}  "
                  f"{fmt_duration(float(x.get('duration') or 0))}  "
                  f"{', '.join(x.get('tags') or [])}  {x.get('output','')}")
        return 0
    if args.source or args.resume:
        _q = _cli_update_notice_start()
        _rc = run_cli(args)
        _cli_update_notice_finish(_q, args.lang)
        return _rc
    return run_gui()

if __name__ == "__main__":
    raise SystemExit(main())
