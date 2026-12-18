#!/usr/bin/env python3
"""
碟影轉檔 Disc2Video — DVD / VIDEO_TS / ISO 轉 MP4・MKV・WebM

設計重點（針對「HandBrake 輸出唔流暢」）：
  * 唔亂改幀率：預設保留來源幀率（VFR），唔會夾硬轉 24/25/30fps 造成頓挫。
  * 隔行掃描正確處理：Decomb 智能去隔行；「流暢優先 Bob」將 25i→50p、
    29.97i→59.94p，體育／電視節目明顯順滑。
  * 先出 30 秒預覽試片，確認流暢、字幕、聲道啱先轉全片，唔使等幾個鐘先發現錯。
  * 字幕／聲道逐條揀：軟字幕（可開關，MKV 最佳）或燒錄字幕（MP4 最兼容）。
  * 雙引擎：HandBrakeCLI（DVD 結構、章節、角度最完整）＋ FFmpeg（後備）。
  * 介面繁體中文／简体中文／English 即時切換，並記住選擇。

本程式不包含任何解密功能，只處理你有權轉換、且無複製保護的影碟／檔案。
只用 Python 標準庫；轉檔引擎需另行安裝 HandBrakeCLI 及／或 FFmpeg。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "碟影轉檔 Disc2Video"
VERSION = "1.2.0"
CONFIG_PATH = Path.home() / ".dvd2video.json"
APP_DIR = Path(__file__).resolve().parent


def _tools_dir() -> Path:
    """Where one-click-installed codecs live.

    Source run: ./tools beside the script. Packaged App (PyInstaller):
    a per-user data folder, because the .app/.exe bundle itself may be
    read-only and its temp extraction dir disappears on exit.
    """
    if getattr(sys, "frozen", False):
        if sys.platform == "darwin":
            base = Path.home() / "Library" / "Application Support" / "Disc2Video"
        elif sys.platform.startswith("win"):
            base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Disc2Video"
        else:
            base = Path.home() / ".local" / "share" / "Disc2Video"
        return base / "tools"
    return APP_DIR / "tools"


TOOLS_DIR = _tools_dir()

# ---------------------------------------------------------------- i18n
LANGS = ("zh_hant", "zh_hans", "en")
LANG_LABELS = {"zh_hant": "繁體中文", "zh_hans": "简体中文", "en": "English"}

STRINGS = {
    "subtitle": {
        "zh_hant": "DVD／VIDEO_TS／ISO → MP4・MKV・WebM｜可選字幕與聲道｜流暢優先",
        "zh_hans": "DVD／VIDEO_TS／ISO → MP4・MKV・WebM｜可选字幕与音轨｜流畅优先",
        "en": "DVD / VIDEO_TS / ISO → MP4 · MKV · WebM | choose subtitles & audio | smoothness first",
    },
    "language": {"zh_hant": "介面語言", "zh_hans": "界面语言", "en": "Language"},
    "step1": {"zh_hant": "1. 選擇來源", "zh_hans": "1. 选择来源", "en": "1. Choose source"},
    "source_hint": {
        "zh_hant": "可選 DVD 光碟機／VIDEO_TS 資料夾／ISO 檔／VOB 或一般影片檔",
        "zh_hans": "可选 DVD 光驱／VIDEO_TS 文件夹／ISO 文件／VOB 或一般视频文件",
        "en": "DVD drive, VIDEO_TS folder, ISO, VOB or a regular video file",
    },
    "pick_folder": {"zh_hant": "選資料夾／光碟", "zh_hans": "选文件夹／光盘", "en": "Folder / disc"},
    "pick_file": {"zh_hant": "選檔案（ISO／VOB／影片）", "zh_hans": "选文件（ISO／VOB／视频）", "en": "File (ISO/VOB/video)"},
    "scan": {"zh_hant": "掃描標題、聲道與字幕", "zh_hans": "扫描标题、音轨与字幕", "en": "Scan titles, audio & subtitles"},
    "step2": {"zh_hant": "2. 選擇標題、聲道與字幕", "zh_hans": "2. 选择标题、音轨与字幕", "en": "2. Choose title, audio & subtitles"},
    "title": {"zh_hant": "標題（通常最長的是正片）", "zh_hans": "标题（通常最长的是正片）", "en": "Title (longest is usually the feature)"},
    "audio_tracks": {"zh_hant": "聲道（可多選）", "zh_hans": "音轨（可多选）", "en": "Audio tracks (multi-select)"},
    "subtitle_tracks": {"zh_hant": "字幕（可多選）", "zh_hans": "字幕（可多选）", "en": "Subtitles (multi-select)"},
    "scan_first": {"zh_hant": "請先掃描來源", "zh_hans": "请先扫描来源", "en": "Scan a source first"},
    "no_tracks": {"zh_hant": "（無）", "zh_hans": "（无）", "en": "(none)"},
    "step3": {"zh_hant": "3. 輸出設定", "zh_hans": "3. 输出设置", "en": "3. Output settings"},
    "format": {"zh_hant": "格式", "zh_hans": "格式", "en": "Format"},
    "preset": {"zh_hant": "畫質", "zh_hans": "画质", "en": "Quality"},
    "smooth": {"zh_hant": "流暢模式", "zh_hans": "流畅模式", "en": "Smoothness"},
    "audio_mode": {"zh_hant": "聲道處理", "zh_hans": "音轨处理", "en": "Audio handling"},
    "subtitle_mode": {"zh_hant": "字幕方式", "zh_hans": "字幕方式", "en": "Subtitle mode"},
    "output": {"zh_hant": "輸出檔案", "zh_hans": "输出文件", "en": "Output file"},
    "browse": {"zh_hant": "瀏覽…", "zh_hans": "浏览…", "en": "Browse…"},
    "preview": {"zh_hant": "先轉 30 秒預覽試片", "zh_hans": "先转 30 秒预览试片", "en": "Make 30s preview first"},
    "start": {"zh_hant": "開始轉全片", "zh_hans": "开始转全片", "en": "Convert full title"},
    "cancel": {"zh_hant": "取消", "zh_hans": "取消", "en": "Cancel"},
    "open_folder": {"zh_hant": "開啟輸出資料夾", "zh_hans": "打开输出文件夹", "en": "Open output folder"},
    "log": {"zh_hant": "記錄", "zh_hans": "记录", "en": "Log"},
    "ready": {"zh_hant": "就緒。先選來源，再掃描。", "zh_hans": "就绪。先选来源，再扫描。", "en": "Ready. Choose a source, then scan."},
    "scanning": {"zh_hant": "掃描中…", "zh_hans": "扫描中…", "en": "Scanning…"},
    "converting": {"zh_hant": "轉檔中…", "zh_hans": "转档中…", "en": "Converting…"},
    "done": {"zh_hant": "完成", "zh_hans": "完成", "en": "Done"},
    "failed": {"zh_hant": "失敗", "zh_hans": "失败", "en": "Failed"},
    "cancelled": {"zh_hant": "已取消", "zh_hans": "已取消", "en": "Cancelled"},
    "engine_missing": {
        "zh_hant": "未找到轉檔引擎。請先安裝 HandBrakeCLI 及 FFmpeg（見 README），再重新開啟。",
        "zh_hans": "未找到转档引擎。请先安装 HandBrakeCLI 及 FFmpeg（见 README），再重新打开。",
        "en": "No conversion engine found. Install HandBrakeCLI and FFmpeg (see README), then reopen.",
    },
    "pick_source_first": {"zh_hant": "請先選擇來源。", "zh_hans": "请先选择来源。", "en": "Choose a source first."},
    "scan_before_convert": {"zh_hant": "請先掃描並選擇標題。", "zh_hans": "请先扫描并选择标题。", "en": "Scan and choose a title first."},
    "overwrite_q": {"zh_hant": "輸出檔案已存在，要覆寫嗎？", "zh_hans": "输出文件已存在，要覆盖吗？", "en": "Output exists. Overwrite?"},
    "preview_done": {
        "zh_hant": "預覽試片完成，請播放檢查流暢度、字幕與聲道，啱先轉全片。",
        "zh_hans": "预览试片完成，请播放检查流畅度、字幕与音轨，对了再转全片。",
        "en": "Preview done. Play it to check smoothness, subtitles and audio before the full conversion.",
    },
    "full_done": {"zh_hant": "全片轉換完成。", "zh_hans": "全片转换完成。", "en": "Full conversion complete."},
    "codecs": {"zh_hant": "編碼器", "zh_hans": "编码器", "en": "Codecs"},
    "setup_codecs": {
        "zh_hant": "一鍵安裝／修復所需編碼器",
        "zh_hans": "一键安装／修复所需编码器",
        "en": "Install / repair required codecs",
    },
    "codecs_ok": {
        "zh_hant": "編碼器齊全：H.264／H.265／AAC／AC-3／VP9／Opus，唔使再裝任何嘢。",
        "zh_hans": "编码器齐全：H.264／H.265／AAC／AC-3／VP9／Opus，不用再装任何东西。",
        "en": "All codecs present: H.264 / H.265 / AAC / AC-3 / VP9 / Opus. Nothing else to install.",
    },
    "codecs_missing_q": {
        "zh_hant": "缺少所需編碼器。撳「是」即自動下載官方完整版到程式資料夾，唔使自己搵、唔使改設定。要而家安裝嗎？",
        "zh_hans": "缺少所需编码器。点「是」即自动下载官方完整版到程序文件夹，不用自己找、不用改设置。要现在安装吗？",
        "en": "Required codecs are missing. Click Yes to auto-download the official full builds into the app folder — no searching or settings needed. Install now?",
    },
    "setup_done": {"zh_hant": "編碼器安裝完成，可以開始轉檔。", "zh_hans": "编码器安装完成，可以开始转档。", "en": "Codecs installed. You can start converting."},
    "setup_failed": {
        "zh_hant": "自動安裝未成功（可能無網絡）。記錄有詳情；稍後再撳「一鍵安裝」即可。",
        "zh_hans": "自动安装未成功（可能无网络）。记录有详情；稍后再点「一键安装」即可。",
        "en": "Auto-install did not finish (maybe no network). See log; just press the install button again later.",
    },
    "options": {"zh_hant": "進階選項", "zh_hans": "进阶选项", "en": "Advanced options"},
    "opt_autocrop": {"zh_hant": "自動裁走黑邊", "zh_hans": "自动裁走黑边", "en": "Auto-crop black bars"},
    "opt_denoise": {"zh_hant": "輕度降噪（舊碟）", "zh_hans": "轻度降噪（旧碟）", "en": "Light denoise (old discs)"},
    "opt_normalize": {"zh_hant": "音量平衡（對白太細聲）", "zh_hans": "音量平衡（对白太小声）", "en": "Loudness balance (quiet dialogue)"},
    "opt_hardware": {"zh_hant": "硬件加速編碼（快，檔案稍大）", "zh_hans": "硬件加速编码（快，文件稍大）", "en": "Hardware encoding (faster, larger file)"},
    "opt_lossless": {"zh_hant": "無損封裝 MKV（原畫質，檔案最大）", "zh_hans": "无损封装 MKV（原画质，文件最大）", "en": "Lossless MKV remux (original quality, largest)"},
    "opt_all_titles": {"zh_hant": "全部標題逐個轉（劇集碟）", "zh_hans": "全部标题逐个转（剧集碟）", "en": "Convert every title (TV discs)"},
    "opt_eject": {"zh_hant": "完成後彈出光碟", "zh_hans": "完成后弹出光盘", "en": "Eject disc when done"},
    "add_srt": {"zh_hant": "加外置 SRT 字幕…", "zh_hans": "加外置 SRT 字幕…", "en": "Add external SRT…"},
    "compare_preview": {
        "zh_hant": "三種流暢模式各轉 20 秒比較",
        "zh_hans": "三种流畅模式各转 20 秒比较",
        "en": "Compare 3 smoothness modes (20s each)",
    },
    "estimate": {"zh_hant": "預計檔案大小約", "zh_hans": "预计文件大小约", "en": "Estimated size ~"},
    "recommend": {"zh_hant": "建議", "zh_hans": "建议", "en": "Tip"},
    "opt_ocr": {"zh_hant": "字幕 OCR 做文字（MP4 可開關）", "zh_hans": "字幕 OCR 做文字（MP4 可开关）", "en": "OCR subtitles to text (switchable in MP4)"},
    "opt_audio_per_file": {"zh_hant": "每條聲道一個檔案（電視友善）", "zh_hans": "每条音轨一个文件（电视友善）", "en": "One file per audio track (TV-friendly)"},
    "opt_sharpen": {"zh_hant": "輕度銳化（代替放大）", "zh_hans": "轻度锐化（代替放大）", "en": "Mild sharpen (instead of upscaling)"},
    "backup_structure": {"zh_hant": "備份原碟結構（保留選單）", "zh_hans": "备份原碟结构（保留菜单）", "en": "Back up disc structure (keep menus)"},
    "pause": {"zh_hant": "暫停／繼續", "zh_hans": "暂停／继续", "en": "Pause / resume"},
    "legal": {
        "zh_hant": "只轉換你有權處理的影碟／檔案；本程式不含解密功能，受複製保護的影碟可能無法讀取。",
        "zh_hans": "只转换你有权处理的光盘／文件；本程序不含解密功能，受复制保护的光盘可能无法读取。",
        "en": "Convert only discs/files you have the right to process. No decryption is included; copy-protected discs may not read.",
    },
}

PRESETS = {
    "balanced": {"rf": 20, "encoder": "x264", "enc_preset": "medium",
                 "label": {"zh_hant": "均衡（推薦，RF20）", "zh_hans": "均衡（推荐，RF20）", "en": "Balanced (recommended, RF20)"}},
    "archive": {"rf": 18, "encoder": "x264", "enc_preset": "slow",
                "label": {"zh_hant": "收藏畫質（RF18，檔案較大）", "zh_hans": "收藏画质（RF18，文件较大）", "en": "Archive quality (RF18, larger file)"}},
    "small": {"rf": 24, "encoder": "x265", "enc_preset": "medium",
              "label": {"zh_hant": "細檔案（H.265，舊裝置可能唔暢順）", "zh_hans": "小文件（H.265，旧设备可能不流畅）", "en": "Small file (H.265; older devices may stutter)"}},
    "fast": {"rf": 22, "encoder": "x264", "enc_preset": "veryfast",
             "label": {"zh_hant": "快速（RF22）", "zh_hans": "快速（RF22）", "en": "Fast (RF22)"}},
}
SMOOTH_MODES = {
    "source": {"label": {"zh_hant": "保留原幀率＋智能去隔行（推薦）", "zh_hans": "保留原帧率＋智能去隔行（推荐）", "en": "Keep source fps + smart deinterlace (recommended)"}},
    "bob": {"label": {"zh_hant": "流暢優先 Bob（25i→50p／29.97i→59.94p）", "zh_hans": "流畅优先 Bob（25i→50p／29.97i→59.94p）", "en": "Smooth-first Bob (25i→50p / 29.97i→59.94p)"}},
    "cfr": {"label": {"zh_hant": "固定幀率 CFR（播放器頓挫時試）", "zh_hans": "固定帧率 CFR（播放器顿挫时试）", "en": "Constant fps CFR (try if player stutters)"}},
    "detelecine": {"label": {"zh_hant": "電影還原 Detelecine（NTSC 電影）", "zh_hans": "电影还原 Detelecine（NTSC 电影）", "en": "Detelecine (NTSC film)"}},
    "none": {"label": {"zh_hant": "不處理（來源已是逐行）", "zh_hans": "不处理（来源已是逐行）", "en": "None (source already progressive)"}},
}
AUDIO_MODES = {
    "aac_stereo": {"label": {"zh_hant": "AAC 立體聲（最兼容）", "zh_hans": "AAC 立体声（最兼容）", "en": "AAC stereo (most compatible)"}},
    "aac_surround": {"label": {"zh_hant": "AAC 保留環繞聲", "zh_hans": "AAC 保留环绕声", "en": "AAC keep surround"}},
    "copy": {"label": {"zh_hant": "原聲直通（MKV 推薦）", "zh_hans": "原声直通（MKV 推荐）", "en": "Passthrough original (best in MKV)"}},
    "ac3": {"label": {"zh_hant": "AC-3 環繞聲", "zh_hans": "AC-3 环绕声", "en": "AC-3 surround"}},
}
SUBTITLE_MODES = {
    "burn": {"label": {"zh_hant": "燒錄入畫面（MP4 推薦）", "zh_hans": "烧录入画面（MP4 推荐）", "en": "Burn in (best for MP4, cannot switch off)"}},
    "soft": {"label": {"zh_hant": "軟字幕可開關（MKV 推薦）", "zh_hans": "软字幕可开关（MKV 推荐）", "en": "Soft, switchable (best in MKV)"}},
    "none": {"label": {"zh_hant": "不要字幕", "zh_hans": "不要字幕", "en": "No subtitles"}},
}
FORMATS = ("mp4", "mkv", "webm")
AUDIO_FORMATS = ("mp3", "m4a", "flac", "wav", "opus")
ALL_FORMATS = FORMATS + AUDIO_FORMATS
FORMAT_LABELS = {
    "mp4": {"zh_hant": "MP4 影片（推薦）", "zh_hans": "MP4 视频（最兼容）", "en": "MP4 video (most compatible)"},
    "mkv": {"zh_hant": "MKV 影片（多聲道／軟字幕）", "zh_hans": "MKV 视频（多音轨／软字幕）", "en": "MKV video (best multi-audio/soft subs)"},
    "webm": {"zh_hant": "WebM 影片（網頁用）", "zh_hans": "WebM 视频（网页用）", "en": "WebM video (web)"},
    "mp3": {"zh_hant": "MP3 聲音檔", "zh_hans": "MP3 声音文件", "en": "MP3 audio only"},
    "m4a": {"zh_hant": "M4A／AAC 聲音檔", "zh_hans": "M4A／AAC 声音文件", "en": "M4A/AAC audio only"},
    "flac": {"zh_hant": "FLAC 無損聲音檔", "zh_hans": "FLAC 无损声音文件", "en": "FLAC lossless audio"},
    "wav": {"zh_hant": "WAV 無損聲音檔", "zh_hans": "WAV 无损声音文件", "en": "WAV lossless audio"},
    "opus": {"zh_hant": "Opus 聲音檔（細檔案）", "zh_hans": "Opus 声音文件（小文件）", "en": "Opus audio (small file)"},
}


def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg: dict) -> None:
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def tr(lang: str, key: str) -> str:
    return STRINGS.get(key, {}).get(lang) or STRINGS.get(key, {}).get("en") or key


# ---------------------------------------------------------------- models
@dataclass
class Track:
    number: int                      # 1-based within its kind (HandBrake style)
    kind: str                        # audio | subtitle
    language: str = ""
    description: str = ""
    codec: str = ""
    channels: int = 0
    stream_index: int | None = None  # absolute ffmpeg stream index
    default: bool = False
    forced: bool = False

    def label(self, lang: str = "zh_hant") -> str:
        kind = {"audio": {"zh_hant": "聲道", "zh_hans": "音轨", "en": "Audio"},
                "subtitle": {"zh_hant": "字幕", "zh_hans": "字幕", "en": "Subtitle"}}[self.kind][lang]
        bits = [b for b in (self.description or self.language, self.codec,
                            f"{self.channels}ch" if self.channels else "",
                            "forced" if self.forced else "") if b]
        return f"{kind} {self.number}：{' · '.join(bits)}" if bits else f"{kind} {self.number}"


@dataclass
class TitleInfo:
    index: int
    duration: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    interlaced: bool = False
    chapters: int = 0
    name: str = ""
    audio: list[Track] = field(default_factory=list)
    subtitles: list[Track] = field(default_factory=list)

    def label(self, lang: str = "zh_hant") -> str:
        word = {"zh_hant": "標題", "zh_hans": "标题", "en": "Title"}[lang]
        parts = [f"{word} {self.index}", fmt_duration(self.duration)]
        if self.width:
            parts.append(f"{self.width}×{self.height}")
        if self.fps:
            parts.append(f"{self.fps:g}fps" + ("i" if self.interlaced else ""))
        if self.chapters:
            parts.append(f"{self.chapters} ch")
        return " · ".join(parts)


@dataclass
class ScanResult:
    source: str
    engine: str
    titles: list[TitleInfo]
    warnings: list[str] = field(default_factory=list)

    def main_title(self) -> TitleInfo | None:
        return max(self.titles, key=lambda t: t.duration, default=None)


@dataclass
class ConvertOptions:
    source: str
    title: int = 1
    output: str = "output.mp4"
    fmt: str = "mp4"
    preset: str = "balanced"
    smooth: str = "source"
    audio_numbers: list[int] = field(default_factory=lambda: [1])
    subtitle_numbers: list[int] = field(default_factory=list)
    subtitle_mode: str = "burn"      # burn | soft | none
    audio_mode: str = "aac_stereo"
    engine: str = "auto"             # auto | handbrake | ffmpeg
    preview_start: float | None = None
    preview_seconds: float | None = None
    auto_crop: bool = True
    denoise: bool = False
    chapters: bool = True
    overwrite: bool = False
    angle: int = 1
    chapters_range: str = ""         # e.g. "3-6" (HandBrake)
    srt_file: str = ""               # external .srt to add as soft/burned subtitle
    srt_lang: str = "chi"
    normalize_audio: bool = False    # loudness balance (quiet dialogue)
    hardware: bool = False           # GPU encode: faster, slightly larger files
    lossless_remux: bool = False     # MKV, video copied bit-for-bit (FFmpeg)
    eject_when_done: bool = False
    audio_per_file: bool = False     # one video file per audio track (TV-friendly MP4)
    ocr_subtitles: bool = False      # bitmap DVD subs -> text SRT via OCR (switchable in MP4)
    ocr_lang: str = "chi_tra+eng"
    sharpen: bool = False            # mild sharpen instead of upscaling
    allow_crop_with_burn: bool = False  # default: protect burned subs from auto-crop


def fmt_duration(sec: float) -> str:
    sec = int(round(sec or 0))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_numbers(text: str | None, available: list[int]) -> list[int]:
    if text is None or text.strip() == "":
        return []
    text = text.strip().lower()
    if text in ("none", "no", "0"):
        return []
    if text == "all":
        return list(available)
    out = []
    for part in text.split(","):
        part = part.strip()
        if part.isdigit() and int(part) not in out:
            out.append(int(part))
    return out


# ---------------------------------------------------------------- engines
_COMMON_PATHS = [
    "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin",
    r"C:\Program Files\HandBrake", r"C:\Program Files\ffmpeg\bin",
    r"C:\Program Files\Tesseract-OCR",
]


def bundled_tool_dirs() -> list[Path]:
    """Folders where codecs bundled INSIDE the packaged App live.

    The shipped App includes HandBrakeCLI (macOS/Windows) and a full
    FFmpeg/ffprobe, so users install nothing. Search order: PyInstaller
    extraction dir, beside the executable, macOS .app Resources, then the
    source tree's tools/ and packaging/bundled-tools/ for development.
    """
    dirs: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass) / "tools")
    exe_dir = Path(sys.executable).resolve().parent
    dirs += [exe_dir / "tools", exe_dir.parent / "Resources" / "tools",
             APP_DIR / "tools", APP_DIR / "packaging" / "bundled-tools"]
    seen, out = set(), []
    for d in dirs:
        if str(d) not in seen:
            seen.add(str(d)); out.append(d)
    return out


def find_tool(name: str) -> str | None:
    env = os.environ.get(f"DVD2VIDEO_{name.upper()}")
    if env and Path(env).exists():
        return env
    # Bundled codecs first (zero-install), then one-click-installed copies.
    for base in bundled_tool_dirs() + [TOOLS_DIR]:
        if base.exists():
            for cand in sorted(base.rglob(name)) + sorted(base.rglob(f"{name}.exe")):
                if cand.is_file():
                    return str(cand)
    found = shutil.which(name)
    if found:
        return found
    for base in _COMMON_PATHS:
        for cand in (Path(base) / name, Path(base) / f"{name}.exe"):
            if cand.exists():
                return str(cand)
    return None


def doctor() -> dict:
    return {name: find_tool(name) for name in ("HandBrakeCLI", "ffmpeg", "ffprobe")}


def is_dvd_source(source: str) -> bool:
    p = Path(source)
    if p.suffix.lower() in (".iso", ".img"):
        return True
    if p.name.upper() == "VIDEO_TS":
        return True
    if p.is_dir():
        names = {c.name.upper() for c in p.iterdir()} if p.exists() else set()
        return "VIDEO_TS" in names or "VIDEO_TS.IFO" in names
    return source.startswith("/dev/") or bool(re.match(r"^[A-Za-z]:\\?$", source))


def _run_capture(cmd: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout)


# ---- HandBrake scan
def _hb_duration(d) -> float:
    if isinstance(d, (int, float)):
        return float(d)
    if isinstance(d, dict):
        return (d.get("Hours", 0) * 3600 + d.get("Minutes", 0) * 60 +
                d.get("Seconds", 0) + d.get("Ticks", 0) / 90000.0)
    return 0.0


def parse_handbrake_scan(text: str) -> list[TitleInfo]:
    """Parse HandBrakeCLI --json title set (tolerant of log noise around it)."""
    decoder = json.JSONDecoder()
    data = None
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = decoder.raw_decode(text[m.start():])
        except Exception:
            continue
        if isinstance(obj, dict) and "TitleList" in obj:
            data = obj
            break
    if not data:
        return []
    titles = []
    for raw in data.get("TitleList", []):
        geo = raw.get("Geometry", {}) or {}
        rate = raw.get("FrameRate", {}) or {}
        fps = (rate.get("Num", 0) / rate["Den"]) if rate.get("Den") else 0.0
        title = TitleInfo(
            index=int(raw.get("Index", len(titles) + 1)),
            duration=_hb_duration(raw.get("Duration")),
            width=int(geo.get("Width", 0) or 0),
            height=int(geo.get("Height", 0) or 0),
            fps=round(fps, 3),
            interlaced=bool(raw.get("Interlaced")),
            chapters=len(raw.get("ChapterList", []) or []),
            name=str(raw.get("Name", "") or ""),
        )
        for i, a in enumerate(raw.get("AudioList", []) or [], 1):
            title.audio.append(Track(
                number=i, kind="audio",
                language=str(a.get("Language", "") or a.get("LanguageCode", "") or ""),
                description=str(a.get("Description", "") or a.get("Name", "") or ""),
                codec=str(a.get("CodecName", "") or a.get("Codec", "") or ""),
                channels=int(a.get("ChannelCount", 0) or 0),
            ))
        for i, s in enumerate(raw.get("SubtitleList", []) or [], 1):
            title.subtitles.append(Track(
                number=i, kind="subtitle",
                language=str(s.get("Language", "") or s.get("LanguageCode", "") or ""),
                description=str(s.get("Name", "") or s.get("Description", "") or ""),
                codec=str(s.get("Format", "") or s.get("SourceName", "") or "VobSub"),
                forced=bool(s.get("Forced")),
                default=bool(s.get("Default")),
            ))
        titles.append(title)
    return titles


def scan_handbrake(source: str) -> ScanResult:
    exe = find_tool("HandBrakeCLI")
    if not exe:
        raise RuntimeError("HandBrakeCLI not found")
    proc = _run_capture([exe, "-i", source, "-t", "0", "--json", "--min-duration", "1"])
    titles = parse_handbrake_scan(proc.stdout + "\n" + proc.stderr)
    if not titles:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-6:]
        raise RuntimeError("HandBrake scan found no titles. " + " ".join(tail))
    return ScanResult(source=source, engine="handbrake", titles=titles)


# ---- FFmpeg scan
def _fps_of(stream: dict) -> float:
    for key in ("avg_frame_rate", "r_frame_rate"):
        val = str(stream.get(key, "0/0"))
        if "/" in val:
            num, den = val.split("/", 1)
            try:
                if float(den):
                    return round(float(num) / float(den), 3)
            except ValueError:
                pass
    return 0.0


def _ffprobe_title(source: str, title_no: int | None) -> TitleInfo | None:
    exe = find_tool("ffprobe")
    if not exe:
        raise RuntimeError("ffprobe not found")
    cmd = [exe, "-v", "error", "-show_streams", "-show_format", "-show_chapters", "-of", "json"]
    if title_no is not None:
        cmd += ["-f", "dvdvideo", "-title", str(title_no)]
    cmd += ["-i", source]
    proc = _run_capture(cmd, timeout=300)
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        data = json.loads(proc.stdout)
    except Exception:
        return None
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video:
        return None
    duration = float((data.get("format", {}) or {}).get("duration", 0) or
                     video.get("duration", 0) or 0)
    if title_no is not None and duration < 5:
        return None
    title = TitleInfo(
        index=title_no or 1, duration=duration,
        width=int(video.get("width", 0) or 0), height=int(video.get("height", 0) or 0),
        fps=_fps_of(video),
        interlaced=str(video.get("field_order", "progressive")) not in ("progressive", "unknown", ""),
        chapters=len(data.get("chapters", []) or []),
    )
    for s in streams:
        tags = s.get("tags", {}) or {}
        disp = s.get("disposition", {}) or {}
        if s.get("codec_type") == "audio":
            title.audio.append(Track(
                number=len(title.audio) + 1, kind="audio",
                language=str(tags.get("language", "") or ""),
                description=str(tags.get("title", "") or ""),
                codec=str(s.get("codec_name", "") or ""),
                channels=int(s.get("channels", 0) or 0),
                stream_index=int(s["index"]),
                default=bool(disp.get("default")),
            ))
        elif s.get("codec_type") == "subtitle":
            title.subtitles.append(Track(
                number=len(title.subtitles) + 1, kind="subtitle",
                language=str(tags.get("language", "") or ""),
                description=str(tags.get("title", "") or ""),
                codec=str(s.get("codec_name", "") or ""),
                stream_index=int(s["index"]),
                default=bool(disp.get("default")),
                forced=bool(disp.get("forced")),
            ))
    return title


def scan_ffmpeg(source: str, max_titles: int = 30) -> ScanResult:
    if not is_dvd_source(source):
        title = _ffprobe_title(source, None)
        if not title:
            raise RuntimeError("FFmpeg could not read this file.")
        return ScanResult(source=source, engine="ffmpeg", titles=[title])
    titles, misses = [], 0
    for n in range(1, max_titles + 1):
        title = _ffprobe_title(source, n)
        if title:
            titles.append(title)
            misses = 0
        else:
            misses += 1
            if titles and misses >= 5:
                break
            if not titles and misses >= 3:
                break
    if not titles:
        raise RuntimeError(
            "FFmpeg dvdvideo found no titles (its build may lack libdvdnav, "
            "or the disc is copy-protected / unreadable).")
    return ScanResult(source=source, engine="ffmpeg", titles=titles)


def scan(source: str, engine: str = "auto") -> ScanResult:
    tools = doctor()
    errors = []
    order = []
    if engine in ("auto", "handbrake") and tools["HandBrakeCLI"]:
        order.append("handbrake")
    if engine in ("auto", "ffmpeg") and tools["ffprobe"]:
        order.append("ffmpeg")
    if engine == "handbrake" and not tools["HandBrakeCLI"]:
        raise RuntimeError("HandBrakeCLI not found. Install it first (see README).")
    if engine == "ffmpeg" and not tools["ffprobe"]:
        raise RuntimeError("ffprobe/FFmpeg not found. Install it first (see README).")
    if not order:
        raise RuntimeError("No engine found. Install HandBrakeCLI and/or FFmpeg (see README).")
    for name in order:
        try:
            result = scan_handbrake(source) if name == "handbrake" else scan_ffmpeg(source)
            result.warnings.extend(errors)
            return result
        except Exception as exc:  # fall through to next engine in auto mode
            errors.append(f"{name}: {exc}")
            if engine != "auto":
                raise
    raise RuntimeError("Scan failed. " + " | ".join(errors) + "\n"
                       + diagnose(" ".join(errors)))


# ---------------------------------------------------------------- codec setup
REQUIRED_FFMPEG_ENCODERS = ("libx264", "libx265", "aac", "ac3", "libvpx-vp9", "libopus", "libmp3lame", "flac")
REQUIRED_FFMPEG_DECODERS = ("mpeg2video", "ac3", "dvd_subtitle")


def codec_report() -> dict:
    """Check engines AND the actual codecs inside them, so users never guess."""
    tools = doctor()
    report = {"tools": tools, "encoders": {}, "decoders": {}, "dvdvideo": False, "ok": False}
    ffmpeg = tools.get("ffmpeg")
    if ffmpeg:
        for kind, names in (("encoders", REQUIRED_FFMPEG_ENCODERS),
                            ("decoders", REQUIRED_FFMPEG_DECODERS)):
            try:
                out = _run_capture([ffmpeg, "-hide_banner", f"-{kind}"], timeout=60).stdout
            except Exception:
                out = ""
            for name in names:
                report[kind][name] = bool(re.search(rf"\b{re.escape(name)}\b", out))
        try:
            out = _run_capture([ffmpeg, "-hide_banner", "-demuxers"], timeout=60).stdout
            report["dvdvideo"] = "dvdvideo" in out
        except Exception:
            pass
    # The bundled FFmpeg carries every codec the app needs (x264/x265/AAC/
    # AC-3/MP3/FLAC/Opus/VP9 + MPEG-2/DVD-subtitle decoding). HandBrakeCLI
    # is a bundled bonus engine on macOS/Windows, not a requirement, so a
    # complete FFmpeg alone counts as "all codecs ready — install nothing".
    report["handbrake"] = bool(tools.get("HandBrakeCLI"))
    report["ok"] = bool(ffmpeg) and bool(tools.get("ffprobe")) \
        and all(report["encoders"].values()) and all(report["decoders"].values())
    report["usable"] = bool(ffmpeg and tools.get("ffprobe"))
    return report


def _download(url: str, dest: Path, log, sha256: str = "") -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    log(f"Downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "Disc2Video/1.0"})
    digest = hashlib.sha256()
    done = 0
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as fh:
        total = int(resp.headers.get("Content-Length") or 0)
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            fh.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if total:
                log(f"  {done * 100 // total}%  ({done // 1048576}/{total // 1048576} MB)")
    if sha256 and digest.hexdigest().lower() != sha256.lower():
        dest.unlink(missing_ok=True)
        raise RuntimeError(f"Checksum mismatch for {dest.name}; download discarded.")
    return dest


def _safe_extract_zip(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        for member in zf.namelist():
            target = (dest / member).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise RuntimeError(f"Unsafe path in archive: {member}")
        zf.extractall(dest)


def _github_latest_asset(repo: str, pattern: str) -> tuple[str, str, str]:
    """Return (name, download_url, sha256) for the first matching release asset."""
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"User-Agent": "Disc2Video/1.0", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    for asset in data.get("assets", []):
        if re.search(pattern, asset.get("name", ""), re.I):
            digest = str(asset.get("digest", "") or "")
            sha = digest.split(":", 1)[1] if digest.startswith("sha256:") else ""
            return asset["name"], asset["browser_download_url"], sha
    raise RuntimeError(f"No release asset matching {pattern} in {repo}")


def _install_handbrake_portable(log) -> None:
    system, machine = platform.system(), platform.machine().lower()
    tmp = TOOLS_DIR / "_downloads"
    if system == "Windows":
        arch = "aarch64" if machine in ("arm64", "aarch64") else "x86_64"
        name, url, sha = _github_latest_asset("HandBrake/HandBrake", rf"HandBrakeCLI-.*-win-{arch}\.zip$")
        archive = _download(url, tmp / name, log, sha)
        _safe_extract_zip(archive, TOOLS_DIR / "handbrake")
    elif system == "Darwin":
        name, url, sha = _github_latest_asset("HandBrake/HandBrake", r"HandBrakeCLI-.*\.dmg$")
        dmg = _download(url, tmp / name, log, sha)
        mount = TOOLS_DIR / "_mount"
        mount.mkdir(parents=True, exist_ok=True)
        subprocess.run(["hdiutil", "attach", str(dmg), "-mountpoint", str(mount),
                        "-nobrowse", "-quiet"], check=True)
        try:
            found = next(mount.rglob("HandBrakeCLI"), None)
            if not found:
                raise RuntimeError("HandBrakeCLI not found inside the downloaded dmg")
            dest = TOOLS_DIR / "handbrake" / "HandBrakeCLI"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(found, dest)
            dest.chmod(0o755)
        finally:
            subprocess.run(["hdiutil", "detach", str(mount), "-quiet"], check=False)
    else:
        raise RuntimeError("Use your package manager: sudo apt install handbrake-cli ffmpeg")


def _install_ffmpeg_portable(log) -> None:
    system, machine = platform.system(), platform.machine().lower()
    tmp = TOOLS_DIR / "_downloads"
    if system == "Windows":
        base = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
        sha = ""
        try:
            with urllib.request.urlopen(base + ".sha256", timeout=60) as resp:
                sha = resp.read().decode("utf-8", "replace").split()[0]
        except Exception:
            pass
        archive = _download(base, tmp / "ffmpeg-release-essentials.zip", log, sha)
        _safe_extract_zip(archive, TOOLS_DIR / "ffmpeg")
    elif system == "Darwin":
        # evermeet.cx static builds (linked from ffmpeg.org); Intel binary,
        # runs via Rosetta on Apple Silicon. Homebrew is preferred when present.
        for name in ("ffmpeg", "ffprobe"):
            archive = _download(f"https://evermeet.cx/ffmpeg/getrelease/{name}/zip",
                                tmp / f"{name}.zip", log)
            _safe_extract_zip(archive, TOOLS_DIR / "ffmpeg")
            exe = TOOLS_DIR / "ffmpeg" / name
            if exe.exists():
                exe.chmod(0o755)
    elif system == "Linux":
        arch = "arm64" if machine in ("arm64", "aarch64") else "amd64"
        url = f"https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-{arch}-static.tar.xz"
        archive = _download(url, tmp / f"ffmpeg-{arch}.tar.xz", log)
        dest = TOOLS_DIR / "ffmpeg"
        dest.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive) as tf:
            for member in tf.getmembers():
                base = Path(member.name).name
                if base in ("ffmpeg", "ffprobe") and member.isfile():
                    src = tf.extractfile(member)
                    if src:
                        out = dest / base
                        out.write_bytes(src.read())
                        out.chmod(0o755)
    else:
        raise RuntimeError(f"Unsupported system: {system}")


def setup_codecs(log=lambda msg: print(msg)) -> dict:
    """One-click install/repair of every codec the app needs.

    Preference order: system package manager (signed, maintained) when it is
    already present, otherwise official portable builds into ./tools so the
    user never edits PATH or hunts for codec packs. No admin rights needed
    for the portable route.
    """
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    before = codec_report()
    if before["ok"]:
        log("All required codecs already present.")
        return before
    system = platform.system()
    brew = shutil.which("brew") or ("/opt/homebrew/bin/brew" if Path("/opt/homebrew/bin/brew").exists() else None)
    if system == "Darwin" and brew:
        log("Installing via Homebrew: handbrake + ffmpeg (includes all codecs)…")
        subprocess.run([brew, "install", "handbrake", "ffmpeg"], check=False)
    elif system == "Linux" and shutil.which("apt-get") and shutil.which("pkexec"):
        log("Installing via apt: handbrake-cli + ffmpeg…")
        subprocess.run(["pkexec", "apt-get", "install", "-y", "handbrake-cli", "ffmpeg"], check=False)
    # Portable fill-in for anything still missing.
    tools = doctor()
    if not tools.get("HandBrakeCLI"):
        log("Installing HandBrakeCLI (H.264/H.265/AAC/AC-3/VP9/Opus built in)…")
        _install_handbrake_portable(log)
    tools = doctor()
    if not (tools.get("ffmpeg") and tools.get("ffprobe")) or not all(
            codec_report()["encoders"].values()):
        log("Installing FFmpeg full codec build (x264/x265/MP3/AAC/FLAC/Opus/VP9)…")
        _install_ffmpeg_portable(log)
    shutil.rmtree(TOOLS_DIR / "_downloads", ignore_errors=True)
    after = codec_report()
    log("Codec check: " + ("OK — everything present." if after["ok"]
                           else f"still missing something: {after}"))
    return after


# ---------------------------------------------------------------- validation
BITMAP_SUB_CODECS = ("dvd_subtitle", "vobsub", "hdmv_pgs_subtitle", "dvb_subtitle")


def validate(opts: ConvertOptions, title: TitleInfo | None) -> list[str]:
    warnings = []
    if opts.fmt in AUDIO_FORMATS:
        if opts.subtitle_numbers and opts.subtitle_mode != "none":
            warnings.append("Audio-only output: subtitles will be ignored.")
        if not opts.audio_numbers:
            raise ValueError("Choose at least one audio track for audio output.")
        if opts.lossless_remux:
            warnings.append("Lossless remux ignored for audio-only output (use FLAC/WAV).")
        return warnings
    if opts.fmt == "mp4" and opts.subtitle_mode == "soft" and title:
        chosen = [s for s in title.subtitles if s.number in opts.subtitle_numbers]
        if any((s.codec or "").lower() in BITMAP_SUB_CODECS or "vobsub" in (s.codec or "").lower()
               for s in chosen):
            warnings.append(
                "DVD subtitles are pictures (VobSub). Soft subtitles in MP4 often "
                "won't show in QuickTime/TVs — burn them in, or use MKV for switchable subs.")
    if opts.fmt == "webm" and opts.subtitle_mode == "soft":
        warnings.append("WebM soft subtitles are poorly supported; burn-in recommended.")
    if opts.fmt == "webm" and opts.audio_mode == "copy":
        warnings.append("WebM cannot passthrough AC-3/DTS; audio will be converted to Opus.")
    if opts.lossless_remux and opts.fmt != "mkv":
        warnings.append("Lossless remux only works as MKV; output will be MKV.")
    if opts.hardware:
        warnings.append("Hardware encoding is faster but files are larger at the same quality; "
                        "software encoding is recommended for archiving.")
    if not opts.audio_numbers:
        warnings.append("No audio track selected — output will be silent.")
    if opts.fmt == "mp4" and len(opts.audio_numbers) > 1 and not opts.audio_per_file:
        warnings.append("Some TVs only play the first MP4 audio track. Consider "
                        "'one file per audio track', or MKV to keep all tracks in one file.")
    if opts.subtitle_mode == "burn" and opts.auto_crop and not opts.allow_crop_with_burn:
        warnings.append("Auto-crop will be disabled to protect burned-in subtitles "
                        "from being cut off at the edge.")
    if title and title.interlaced and opts.smooth == "none":
        warnings.append("Source looks interlaced; 'none' may leave comb lines. "
                        "Use smart deinterlace or Bob.")
    if title and not title.interlaced and opts.smooth == "bob":
        warnings.append("Source looks progressive; Bob may double the frame rate unnecessarily.")
    return warnings


def estimate_size_mb(opts: ConvertOptions, title: TitleInfo | None) -> float:
    if not title or not title.duration:
        return 0.0
    if opts.fmt in AUDIO_FORMATS:
        kbps = {"mp3": 192, "m4a": 192, "opus": 128, "flac": 700, "wav": 1411}[opts.fmt]
        return title.duration * kbps * max(1, len(opts.audio_numbers)) / 8 / 1024
    if opts.lossless_remux:
        return title.duration * 6000 / 8 / 1024  # DVD MPEG-2 ~6 Mbps
    # Rough SD DVD figures at each RF; honest estimate, content-dependent.
    kbps = {"archive": 2600, "balanced": 1800, "small": 900, "fast": 1500}[opts.preset]
    if opts.smooth == "bob":
        kbps = int(kbps * 1.25)
    audio_kbps = 192 * max(1, len(opts.audio_numbers))
    return title.duration * (kbps + audio_kbps) / 8 / 1024


def recommend_smooth(title: TitleInfo | None, lang: str = "zh_hant") -> str:
    if not title:
        return ""
    tips = {
        "bob": {"zh_hant": "來源係隔行掃描（電視／體育常見）：「流暢優先 Bob」通常最順。",
                "zh_hans": "来源是隔行扫描（电视／体育常见）：「流畅优先 Bob」通常最顺。",
                "en": "Source is interlaced (TV/sport): Smooth-first Bob is usually smoothest."},
        "film": {"zh_hant": "NTSC 電影碟可試 Detelecine；唔肯定就用預設保留原幀率，先轉預覽比較。",
                 "zh_hans": "NTSC 电影碟可试 Detelecine；不肯定就用默认保留原帧率，先转预览比较。",
                 "en": "NTSC film discs may suit Detelecine; if unsure keep source fps and compare previews."},
        "pal": {"zh_hant": "PAL 25fps：保留原幀率最穩，唔好夾硬轉 30fps，否則會頓。",
                "zh_hans": "PAL 25fps：保留原帧率最稳，不要硬转 30fps，否则会顿。",
                "en": "PAL 25fps: keep source fps; forcing 30fps causes judder."},
    }
    if title.interlaced:
        return tips["bob"][lang]
    if title.fps and abs(title.fps - 29.97) < 0.1:
        return tips["film"][lang]
    if title.fps and abs(title.fps - 25) < 0.1:
        return tips["pal"][lang]
    return ""


# ---------------------------------------------------------------- command builders
def _audio_bitrate(track: Track | None) -> int:
    ch = track.channels if track else 2
    return 320 if ch >= 6 else 160 if ch == 2 else 96


def build_handbrake_cmd(opts: ConvertOptions, title: TitleInfo, exe: str,
                        output: str) -> list[str]:
    preset = PRESETS[opts.preset]
    fmt = {"mp4": "av_mp4", "mkv": "av_mkv", "webm": "av_webm"}[opts.fmt]
    encoder = preset["encoder"]
    if opts.fmt == "webm":
        encoder = "vp9"
    if opts.hardware and opts.fmt != "webm":
        encoder = {"Darwin": "vt_h264", "Windows": "nvenc_h264"}.get(platform.system(), "qsv_h264")
        if preset["encoder"] == "x265":
            encoder = encoder.replace("264", "265")
    cmd = [exe, "-i", opts.source, "-t", str(opts.title), "-o", output,
           "-f", fmt, "-e", encoder, "-q", str(preset["rf"]),
           "--encoder-preset", preset["enc_preset"],
           "--non-anamorphic", "--modulus", "2"]
    if encoder == "x264":
        cmd += ["--encoder-profile", "high", "--encoder-level", "4.1"]
    if opts.angle and opts.angle != 1:
        cmd += ["--angle", str(opts.angle)]
    if opts.chapters_range:
        cmd += ["-c", opts.chapters_range]
    # Smoothness: never force a foreign frame rate by default.
    if opts.smooth == "source":
        cmd += ["--vfr", "--comb-detect", "--decomb"]
    elif opts.smooth == "bob":
        cmd += ["--vfr", "--deinterlace=bob"]
    elif opts.smooth == "cfr":
        cmd += ["--cfr", "--comb-detect", "--decomb"]
        if title.fps:
            cmd += ["--rate", f"{title.fps:g}"]
    elif opts.smooth == "detelecine":
        cmd += ["--vfr", "--detelecine", "--comb-detect", "--decomb"]
    if opts.denoise:
        cmd += ["--denoise=light"]
    if opts.sharpen:
        cmd += ["--sharpen=light"]
    if not opts.auto_crop:
        cmd += ["--crop", "0:0:0:0"]
    cmd += ["--markers"] if opts.chapters else ["--no-markers"]
    if opts.fmt == "mp4":
        cmd += ["--optimize"]
    # Audio
    if not opts.audio_numbers:
        cmd += ["-a", "none"]
    else:
        cmd += ["-a", ",".join(str(n) for n in opts.audio_numbers)]
        encoders, bitrates, mixdowns = [], [], []
        for n in opts.audio_numbers:
            track = next((a for a in title.audio if a.number == n), None)
            if opts.fmt == "webm":
                encoders.append("opus")
            elif opts.audio_mode == "copy":
                encoders.append("copy")
            elif opts.audio_mode == "ac3":
                encoders.append("ac3")
            else:
                encoders.append("av_aac")
            bitrates.append(str(_audio_bitrate(track)))
            if opts.audio_mode == "aac_surround" and track and track.channels >= 6:
                mixdowns.append("5point1")
            elif opts.audio_mode == "ac3" and track and track.channels >= 6:
                mixdowns.append("5point1")
            else:
                mixdowns.append("stereo")
        cmd += ["-E", ",".join(encoders), "-B", ",".join(bitrates),
                "--mixdown", ",".join(mixdowns)]
        if opts.audio_mode == "copy" and opts.fmt != "webm":
            cmd += ["--audio-copy-mask", "ac3,eac3,dts,dtshd,truehd,aac,mp3,mp2,flac,opus",
                    "--audio-fallback", "av_aac"]
        if opts.normalize_audio:
            cmd += ["--normalize", "--drc", "1.5"]
    # Subtitles
    subs = list(opts.subtitle_numbers) if opts.subtitle_mode != "none" else []
    if subs:
        cmd += ["-s", ",".join(str(n) for n in subs)]
        if opts.subtitle_mode == "burn":
            cmd += [f"--subtitle-burned={subs[0]}"]
        else:
            cmd += [f"--subtitle-default={subs[0]}"]
    else:
        cmd += ["-s", "none"]
    if opts.srt_file:
        cmd += ["--srt-file", opts.srt_file, "--srt-lang", opts.srt_lang,
                "--srt-codeset", "UTF-8"]
        if opts.subtitle_mode == "burn" and not subs:
            cmd += ["--subtitle-burned=1"]
    if opts.preview_seconds:
        start = opts.preview_start or 0
        cmd += ["--start-at", f"duration:{int(start)}",
                "--stop-at", f"duration:{int(opts.preview_seconds)}"]
    return cmd


def _ffmpeg_deinterlace(opts: ConvertOptions) -> str:
    return {
        "source": "bwdif=mode=send_frame:parity=auto:deint=interlaced",
        "bob": "bwdif=mode=send_field:parity=auto:deint=all",
        "cfr": "bwdif=mode=send_frame:parity=auto:deint=interlaced",
        "detelecine": "bwdif=mode=send_frame:parity=auto:deint=interlaced",
        "none": "",
    }[opts.smooth]


def build_ffmpeg_cmd(opts: ConvertOptions, title: TitleInfo, exe: str,
                     output: str, audio_only_track: int | None = None) -> list[str]:
    """FFmpeg route: video, lossless remux, or audio-only extraction."""
    preset = PRESETS[opts.preset]
    cmd = [exe, "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1"]
    if is_dvd_source(opts.source):
        cmd += ["-f", "dvdvideo", "-title", str(opts.title)]
    cmd += ["-i", opts.source]
    srt_input = None
    if opts.srt_file and opts.fmt not in AUDIO_FORMATS:
        srt_input = 1
        cmd += ["-i", opts.srt_file]
    if opts.preview_seconds:
        if opts.preview_start:
            cmd += ["-ss", str(opts.preview_start)]
        cmd += ["-t", str(opts.preview_seconds)]

    def track_of(kind_list, number):
        track = next((t for t in kind_list if t.number == number), None)
        if track is None or track.stream_index is None:
            raise ValueError(
                f"{kind_list[0].kind if kind_list else 'track'} {number} has no FFmpeg "
                "stream index — rescan with the FFmpeg engine.")
        return track

    # ---- audio-only
    if opts.fmt in AUDIO_FORMATS:
        numbers = [audio_only_track] if audio_only_track else list(opts.audio_numbers)
        if len(numbers) != 1:
            raise ValueError("Audio-only conversion writes one file per audio track.")
        track = track_of(title.audio, numbers[0])
        cmd += ["-map", f"0:{track.stream_index}", "-vn"]
        if opts.normalize_audio:
            cmd += ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"]
        codec = {"mp3": ["-c:a", "libmp3lame", "-b:a", "192k"],
                 "m4a": ["-c:a", "aac", "-b:a", "192k"],
                 "opus": ["-c:a", "libopus", "-b:a", "128k"],
                 "flac": ["-c:a", "flac"],
                 "wav": ["-c:a", "pcm_s16le"]}[opts.fmt]
        cmd += codec + ["-map_chapters", "0", output]
        return cmd

    # ---- lossless remux
    if opts.lossless_remux:
        cmd += ["-map", "0:v:0"]
        for n in opts.audio_numbers:
            cmd += ["-map", f"0:{track_of(title.audio, n).stream_index}"]
        if opts.subtitle_mode != "none":
            for n in opts.subtitle_numbers:
                cmd += ["-map", f"0:{track_of(title.subtitles, n).stream_index}"]
        cmd += ["-c", "copy", "-map_chapters", "0", output]
        return cmd

    # ---- normal video
    vf_parts = []
    deint = _ffmpeg_deinterlace(opts)
    if deint:
        vf_parts.append(deint)
    if opts.denoise:
        vf_parts.append("hqdn3d=1.5:1.5:6:6")
    if opts.sharpen:
        vf_parts.append("unsharp=5:5:0.6:5:5:0.0")
    vf_parts.append("scale='trunc(iw*sar/2)*2':ih,setsar=1")  # square pixels
    burn_track = None
    if opts.subtitle_mode == "burn" and opts.subtitle_numbers:
        burn_track = track_of(title.subtitles, opts.subtitle_numbers[0])
    text_sub_codecs = ("subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text")

    def _escape_filter_path(path: str) -> str:
        return path.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")

    if burn_track is not None and (burn_track.codec or "").lower() in text_sub_codecs \
            and not is_dvd_source(opts.source):
        vf_parts.append(
            f"subtitles='{_escape_filter_path(opts.source)}':si={burn_track.number - 1}")
        cmd += ["-map", "0:v:0", "-vf", ",".join(vf_parts)]
    elif burn_track is not None:
        chain = ",".join(vf_parts)
        cmd += ["-filter_complex",
                f"[0:v]{chain}[v0];[v0][0:{burn_track.stream_index}]overlay[vout]",
                "-map", "[vout]"]
    elif opts.srt_file and opts.subtitle_mode == "burn":
        vf_parts.append(f"subtitles='{_escape_filter_path(opts.srt_file)}'")
        cmd += ["-map", "0:v:0", "-vf", ",".join(vf_parts)]
    else:
        cmd += ["-map", "0:v:0", "-vf", ",".join(vf_parts)]
    for n in opts.audio_numbers:
        cmd += ["-map", f"0:{track_of(title.audio, n).stream_index}"]
    soft_subs = []
    if opts.subtitle_mode == "soft":
        for n in opts.subtitle_numbers:
            track = track_of(title.subtitles, n)
            if opts.fmt == "mp4" and (track.codec or "").lower() in BITMAP_SUB_CODECS:
                raise ValueError(
                    "FFmpeg cannot put picture subtitles (VobSub) into MP4 as soft subs. "
                    "Burn them in, or choose MKV.")
            soft_subs.append(track)
            cmd += ["-map", f"0:{track.stream_index}"]
    if srt_input is not None and opts.subtitle_mode == "soft":
        cmd += ["-map", f"{srt_input}:0"]

    if opts.fmt == "webm":
        cmd += ["-c:v", "libvpx-vp9", "-crf", str(preset["rf"] + 8), "-b:v", "0",
                "-row-mt", "1"]
    elif opts.hardware:
        hw = {"Darwin": "h264_videotoolbox", "Windows": "h264_nvenc"}.get(
            platform.system(), "h264_qsv")
        if preset["encoder"] == "x265":
            hw = hw.replace("h264", "hevc")
        cmd += ["-c:v", hw, "-b:v", "2500k"]
    elif preset["encoder"] == "x265":
        cmd += ["-c:v", "libx265", "-crf", str(preset["rf"]),
                "-preset", preset["enc_preset"], "-tag:v", "hvc1"]
    else:
        cmd += ["-c:v", "libx264", "-crf", str(preset["rf"]),
                "-preset", preset["enc_preset"], "-profile:v", "high",
                "-level", "4.1"]
    cmd += ["-pix_fmt", "yuv420p",
            "-fps_mode", "cfr" if opts.smooth == "cfr" else "vfr"]
    if opts.smooth == "cfr" and title.fps:
        cmd += ["-r", f"{title.fps:g}"]
    # audio codec (applies to every mapped audio stream)
    if opts.audio_numbers:
        if opts.fmt == "webm":
            cmd += ["-c:a", "libopus", "-b:a", "160k"]
        elif opts.audio_mode == "copy":
            cmd += ["-c:a", "copy"]
        elif opts.audio_mode == "ac3":
            cmd += ["-c:a", "ac3", "-b:a", "384k"]
        else:
            cmd += ["-c:a", "aac", "-b:a", "192k"]
            if opts.audio_mode == "aac_stereo":
                cmd += ["-ac", "2"]
        if opts.normalize_audio and opts.audio_mode != "copy":
            cmd += ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"]
    if soft_subs or (srt_input is not None and opts.subtitle_mode == "soft"):
        cmd += ["-c:s", "mov_text" if opts.fmt == "mp4" else "copy"]
    if opts.chapters:
        cmd += ["-map_chapters", "0"]
    if opts.fmt == "mp4":
        cmd += ["-movflags", "+faststart"]
    cmd += [output]
    return cmd


# ---------------------------------------------------------------- runner
def resolve_engine(opts: ConvertOptions) -> str:
    tools = doctor()
    if opts.fmt in AUDIO_FORMATS or opts.lossless_remux:
        if not tools.get("ffmpeg"):
            raise RuntimeError("Audio extraction / lossless remux needs FFmpeg. "
                               "Press the one-click codec install button.")
        return "ffmpeg"
    if opts.engine == "handbrake":
        if not tools.get("HandBrakeCLI"):
            raise RuntimeError("HandBrakeCLI not found. Press the one-click codec install button.")
        return "handbrake"
    if opts.engine == "ffmpeg":
        if not tools.get("ffmpeg"):
            raise RuntimeError("FFmpeg not found. Press the one-click codec install button.")
        return "ffmpeg"
    return "handbrake" if tools.get("HandBrakeCLI") else "ffmpeg"


def ensure_title(opts: ConvertOptions, title: TitleInfo, engine: str) -> TitleInfo:
    """FFmpeg needs absolute stream indexes; rescan if the scan came from HandBrake."""
    needs_index = engine == "ffmpeg" and (
        any(a.stream_index is None for a in title.audio if a.number in opts.audio_numbers)
        or any(s.stream_index is None for s in title.subtitles
               if s.number in opts.subtitle_numbers and opts.subtitle_mode != "none"))
    if not needs_index:
        return title
    result = scan_ffmpeg(opts.source)
    match = next((t for t in result.titles if t.index == opts.title), None)
    if not match:
        raise RuntimeError("FFmpeg rescan did not find this title.")
    return match


def _partial_path(output: Path) -> Path:
    return output.with_name(output.stem + ".partial" + output.suffix)


def verify_output(path: Path, expected_duration: float = 0) -> dict:
    info = {"path": str(path), "size_mb": round(path.stat().st_size / 1048576, 2),
            "duration": 0.0, "streams": []}
    exe = find_tool("ffprobe")
    if exe:
        proc = _run_capture([exe, "-v", "error", "-show_streams", "-show_format",
                             "-of", "json", str(path)], timeout=120)
        try:
            data = json.loads(proc.stdout)
            info["duration"] = float((data.get("format", {}) or {}).get("duration", 0) or 0)
            for s in data.get("streams", []):
                tags = s.get("tags", {}) or {}
                info["streams"].append(
                    f"{s.get('codec_type')}:{s.get('codec_name')}"
                    + (f"({tags['language']})" if tags.get("language") else ""))
        except Exception:
            pass
    if expected_duration and info["duration"]:
        info["duration_diff_sec"] = round(abs(info["duration"] - expected_duration), 1)
    return info


def _run_encode(cmd: list[str], total_duration: float, log, progress,
                cancel: threading.Event | None) -> None:
    log(" ".join(f'"{c}"' if " " in c else c for c in cmd))
    global _current_proc, _paused
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors="replace", bufsize=1)
    _current_proc, _paused = proc, False
    tail: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip()
        if cancel is not None and cancel.is_set():
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            raise InterruptedError("Cancelled by user")
        m = re.search(r"(\d+(?:\.\d+)?)\s*%", line)          # HandBrake
        if m and progress:
            progress(min(100.0, float(m.group(1))))
            continue
        m = re.match(r"out_time=(\d+):(\d+):(\d+(?:\.\d+)?)", line)  # FFmpeg
        if m and progress and total_duration:
            done = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
            progress(min(100.0, done * 100.0 / total_duration))
            continue
        if line and not line.startswith(("frame=", "fps=", "stream_", "bitrate=",
                                         "total_size=", "out_time", "dup_frames",
                                         "drop_frames", "speed=", "progress=")):
            tail.append(line)
            log(line)
    proc.wait()
    _current_proc = None
    if proc.returncode != 0:
        raise RuntimeError("Encoder failed (exit "
                           f"{proc.returncode}). " + " ".join(tail[-5:]))


def eject_disc(source: str) -> None:
    try:
        if platform.system() == "Darwin":
            subprocess.run(["drutil", "eject"], check=False, timeout=30)
        elif platform.system() == "Linux":
            subprocess.run(["eject", source], check=False, timeout=30)
    except Exception:
        pass


def _convert_once(opts: ConvertOptions, title: TitleInfo, log=lambda m: print(m),
                  progress=None, cancel: threading.Event | None = None,
                  engine_override: str | None = None) -> list[dict]:
    engine = engine_override or resolve_engine(opts)
    try:
        title = ensure_title(opts, title, engine)
    except Exception:
        # FFmpeg cannot read this DVD structure but HandBrake can: go via a
        # temporary MKV so audio extraction still works without user effort.
        if opts.fmt in AUDIO_FORMATS and find_tool("HandBrakeCLI"):
            return _convert_audio_via_handbrake(opts, title, log, progress, cancel)
        raise
    jobs = plan_jobs(opts)
    jobs[0][0].parent.mkdir(parents=True, exist_ok=True)

    results = []
    total = opts.preview_seconds or title.duration
    for out_path, audio_track in jobs:
        if out_path.exists() and not opts.overwrite:
            raise FileExistsError(f"Output already exists: {out_path}")
        partial = _partial_path(out_path)
        partial.unlink(missing_ok=True)
        job_opts = opts
        if opts.audio_per_file and opts.fmt not in AUDIO_FORMATS and audio_track:
            job_opts = ConvertOptions(**{**opts.__dict__,
                                         "audio_numbers": [audio_track]})
        if engine == "handbrake":
            cmd = build_handbrake_cmd(job_opts, title, find_tool("HandBrakeCLI"),
                                      str(partial))
        else:
            cmd = build_ffmpeg_cmd(job_opts, title, find_tool("ffmpeg"), str(partial),
                                   audio_only_track=audio_track)
        try:
            _run_encode(cmd, total, log, progress, cancel)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        if not partial.exists() or partial.stat().st_size == 0:
            partial.unlink(missing_ok=True)
            raise RuntimeError("Encoder produced no output file.")
        partial.replace(out_path)
        info = verify_deep(out_path, log=log) if not opts.preview_seconds \
            else verify_output(out_path)
        log(f"✓ {out_path}  ({info['size_mb']} MB, {fmt_duration(info['duration'])}, "
            f"{', '.join(info['streams'])})")
        results.append(info)
    if opts.eject_when_done and not opts.preview_seconds:
        eject_disc(opts.source)
    return results



def convert(opts: ConvertOptions, title: TitleInfo, log=lambda m: print(m),
            progress=None, cancel: threading.Event | None = None) -> list[dict]:
    """Convert one title with all safeguards: subtitle-safe crop, OCR text subs,
    preflight checks, keep-awake, and one automatic engine fallback on failure."""
    for warning in validate(opts, title):
        log("⚠ " + warning)
    opts = ConvertOptions(**{**opts.__dict__})
    if opts.subtitle_mode == "burn" and opts.auto_crop and not opts.allow_crop_with_burn:
        opts.auto_crop = False
        log("✓ Auto-crop off to protect burned-in subtitles")
    if opts.ocr_subtitles and opts.subtitle_numbers and opts.fmt not in AUDIO_FORMATS:
        try:
            srt_path = ocr_subtitle_to_srt(opts, title, log=log, cancel=cancel)
            opts.srt_file = str(srt_path)
            opts.subtitle_numbers = []
            opts.subtitle_mode = "soft"
            log("✓ Using OCR text subtitles (switchable in MP4/MKV)")
        except InterruptedError:
            raise
        except Exception as exc:
            log(f"⚠ OCR failed ({exc}); falling back to burned-in subtitles")
            opts.subtitle_mode = "burn"
    if not opts.preview_seconds:
        preflight(opts, title, log=log)
    with keep_awake():
        try:
            return _convert_once(opts, title, log, progress, cancel)
        except InterruptedError:
            raise
        except Exception as exc:
            tools = doctor()
            first = resolve_engine(opts)
            other = "ffmpeg" if first == "handbrake" else "handbrake"
            can_retry = (opts.engine == "auto" and opts.fmt not in AUDIO_FORMATS
                         and not opts.lossless_remux
                         and ((other == "ffmpeg" and tools.get("ffmpeg")) or
                              (other == "handbrake" and tools.get("HandBrakeCLI"))))
            if not can_retry:
                raise RuntimeError(f"{exc}\n{diagnose(str(exc))}") from exc
            log(f"⚠ {first} failed ({exc}); retrying once with {other}…")
            return _convert_once(opts, title, log, progress, cancel,
                                 engine_override=other)


def _convert_audio_via_handbrake(opts, title, log, progress, cancel) -> list[dict]:
    log("FFmpeg cannot read this disc structure directly; using HandBrake as a bridge…")
    import tempfile
    with tempfile.TemporaryDirectory(prefix="disc2video-") as tmp:
        bridge = ConvertOptions(
            source=opts.source, title=opts.title, output=str(Path(tmp) / "bridge.mkv"),
            fmt="mkv", preset="fast", smooth="none",
            audio_numbers=list(opts.audio_numbers), subtitle_numbers=[],
            subtitle_mode="none", audio_mode="copy", engine="handbrake",
            preview_start=opts.preview_start, preview_seconds=opts.preview_seconds,
            overwrite=True)
        convert(bridge, title, log=log, progress=progress, cancel=cancel)
        scanned = scan_ffmpeg(bridge.output)
        inner = ConvertOptions(**{**opts.__dict__, "source": bridge.output, "title": 1})
        return convert(inner, scanned.titles[0], log=log, progress=progress, cancel=cancel)


def preview_compare(opts: ConvertOptions, title: TitleInfo, log=lambda m: print(m),
                    progress=None, cancel=None) -> list[dict]:
    """20s previews in the three smoothness modes so the user can pick by eye."""
    results = []
    base = Path(opts.output)
    start = opts.preview_start
    if start is None:
        start = min(600.0, max(0.0, title.duration / 3)) if title.duration else 0
    for mode in ("source", "bob", "cfr"):
        clone = ConvertOptions(**{**opts.__dict__})
        clone.smooth = mode
        clone.preview_start = start
        clone.preview_seconds = 20
        clone.output = str(base.with_name(f"{base.stem}_preview-{mode}{base.suffix}"))
        clone.overwrite = True
        log(f"— Preview: {mode} —")
        results.extend(convert(clone, title, log=log, progress=progress, cancel=cancel))
    return results


# ---------------------------------------------------------------- v1.1: solving the six cautions
# 1) Copy protection: cannot (and must not) decrypt — but diagnose clearly.
# 2) Main-title detection with reasons + duplicate/TV detection + menu backup.
# 3) Bitmap subtitles -> OCR text SRT (switchable in MP4); crop protects subs.
# 4) One MP4 per audio track for TVs that only play the first track.
# 5) Preflight (disk/power/disc health), keep-awake, ETA, engine fallback, pause.
# 6) Never upscale; mild sharpen instead; deep end-of-file/sync verification.

def classify_read_error(text: str) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("css", "copy protect", "encrypted", "aacs", "bd+")):
        return "protected"
    if any(k in low for k in ("region", "rpc")):
        return "region"
    if any(k in low for k in ("input/output error", "i/o error", "read error",
                              "unreadable", "permission denied", "no such file")):
        return "damaged"
    return "unknown"


DIAGNOSIS = {
    "protected": {
        "zh_hant": "呢隻碟好可能有複製保護（CSS）。本程式唔會解密，所以讀唔到——呢點無得繞過。可用做法：轉你自己錄影／無保護嘅碟，或者用影碟附帶嘅合法數碼版。",
        "zh_hans": "这张碟很可能有复制保护（CSS）。本程序不会解密，所以读不到——这点无法绕过。可用做法：转你自己录影／无保护的碟，或用光盘附带的合法数字版。",
        "en": "This disc is likely copy-protected (CSS). This app does not decrypt, so it cannot read it — there is no workaround here. Convert home-recorded/unprotected discs, or use a licensed digital copy."},
    "region": {
        "zh_hant": "可能係 DVD 區碼同光碟機唔夾。試下用支援該區碼嘅光碟機播放確認。",
        "zh_hans": "可能是 DVD 区码与光驱不匹配。试用支持该区码的光驱播放确认。",
        "en": "Possible DVD region mismatch with the drive. Confirm by playing it in a drive that supports its region."},
    "damaged": {
        "zh_hant": "讀取錯誤：可能碟花、污糟或光碟機供電唔穩。抹乾淨隻碟、換 USB 線／供電、試另一部機，程式會自動用另一引擎重試一次。",
        "zh_hans": "读取错误：可能碟花、脏或光驱供电不稳。擦干净碟、换 USB 线／供电、试另一台机，程序会自动用另一引擎重试一次。",
        "en": "Read error: scratched/dirty disc or unstable drive power. Clean the disc, try another cable/port/drive; the app retries once with the other engine."},
    "unknown": {
        "zh_hant": "未能讀取。先用播放器確認隻碟播到，再試掃描；記錄入面有原始錯誤。",
        "zh_hans": "未能读取。先用播放器确认碟能播，再试扫描；记录里有原始错误。",
        "en": "Could not read the source. Confirm it plays in a player, then scan again; the log has the raw error."},
}


def diagnose(text: str, lang: str = "zh_hant") -> str:
    return DIAGNOSIS[classify_read_error(text)][lang]


def disc_health(source: str) -> list[str]:
    """Spot-read VOB files (start/middle/end) to catch damage before encoding."""
    notes = []
    p = Path(source)
    vobs: list[Path] = []
    if p.is_dir():
        vobs = sorted(p.rglob("*.VOB")) + sorted(p.rglob("*.vob"))
    elif p.suffix.lower() in (".vob", ".iso", ".img"):
        vobs = [p]
    for vob in vobs[:12]:
        try:
            size = vob.stat().st_size
            with open(vob, "rb") as fh:
                for pos in (0, max(0, size // 2), max(0, size - 1048576)):
                    fh.seek(pos)
                    if not fh.read(65536):
                        raise OSError("short read")
        except OSError as exc:
            notes.append(f"⚠ {vob.name}: {exc} — {diagnose(str(exc))}")
    if vobs and not notes:
        notes.append(f"✓ Disc spot-read OK ({len(vobs)} VOB file(s))")
    return notes


def score_title(title: TitleInfo, titles: list[TitleInfo]) -> float:
    if not titles:
        return 0.0
    longest = max(t.duration for t in titles) or 1
    score = 60.0 * (title.duration / longest)
    score += min(15.0, title.chapters * 1.5)
    score += min(10.0, len(title.audio) * 4)
    score += min(10.0, len(title.subtitles) * 3)
    if title.width >= 700:
        score += 5
    if title.duration < 300:      # menus, logos, trailers
        score -= 40
    return score


def recommended_title(titles: list[TitleInfo]) -> TitleInfo | None:
    return max(titles, key=lambda t: score_title(t, titles), default=None)


def duplicate_groups(titles: list[TitleInfo]) -> list[list[TitleInfo]]:
    groups = []
    for title in titles:
        if title.duration < 600:
            continue
        group = [t for t in titles
                 if abs(t.duration - title.duration) <= 2 and t.chapters == title.chapters]
        if len(group) > 1 and group not in groups:
            groups.append(group)
    return groups


def title_advice(titles: list[TitleInfo], lang: str = "zh_hant") -> list[str]:
    notes = []
    rec = recommended_title(titles)
    if rec:
        word = {"zh_hant": f"★ 建議標題 {rec.index}（{fmt_duration(rec.duration)}，"
                            f"{rec.chapters} 章，{len(rec.audio)} 聲道，{len(rec.subtitles)} 字幕）",
                "zh_hans": f"★ 建议标题 {rec.index}（{fmt_duration(rec.duration)}，"
                            f"{rec.chapters} 章，{len(rec.audio)} 音轨，{len(rec.subtitles)} 字幕）",
                "en": f"★ Recommended title {rec.index} ({fmt_duration(rec.duration)}, "
                      f"{rec.chapters} chapters, {len(rec.audio)} audio, {len(rec.subtitles)} subs)"}
        notes.append(word[lang])
    for group in duplicate_groups(titles):
        ids = ", ".join(str(t.index) for t in group)
        notes.append({"zh_hant": f"⚠ 標題 {ids} 時長章節相同，可能是同一正片／導演版，轉一個就夠，唔好重覆轉。",
                      "zh_hans": f"⚠ 标题 {ids} 时长章节相同，可能是同一正片／导演版，转一个就够，不要重复转。",
                      "en": f"⚠ Titles {ids} share duration/chapters — likely the same feature or a director's cut; convert one."}[lang])
    episodes = [t for t in titles if 900 <= t.duration <= 3900]
    if len(episodes) >= 3:
        notes.append({"zh_hant": f"呢隻似劇集碟（{len(episodes)} 集），建議剔「全部標題逐個轉」。",
                      "zh_hans": f"这张像剧集碟（{len(episodes)} 集），建议勾「全部标题逐个转」。",
                      "en": f"This looks like a TV disc ({len(episodes)} episodes) — use 'convert every title'."}[lang])
    return notes


def backup_structure(source: str, dest_dir: str, log=lambda m: print(m)) -> Path:
    """Copy the readable disc structure so menus survive (play in VLC etc.)."""
    src, dest_root = Path(source), Path(dest_dir)
    dest_root.mkdir(parents=True, exist_ok=True)
    if src.is_file():
        dest = dest_root / src.name
        shutil.copy2(src, dest)
        log(f"✓ Backed up {dest}")
        return dest
    video_ts = src / "VIDEO_TS" if (src / "VIDEO_TS").is_dir() else src
    name = (src.name if src.name.upper() != "VIDEO_TS" else src.parent.name) or "DVD"
    dest = dest_root / f"{name}_VIDEO_TS_backup"
    if dest.exists():
        raise FileExistsError(f"Backup already exists: {dest}")
    shutil.copytree(video_ts, dest)
    log(f"✓ Menu-preserving backup: {dest} (open the folder in VLC to use menus)")
    return dest


# ---- subtitle OCR
def build_srt(entries: list[tuple[float, float, str]]) -> str:
    """Merge consecutive identical OCR lines into a clean SRT."""
    merged: list[list] = []
    for start, end, text in sorted(entries):
        text = " ".join((text or "").split())
        if not text:
            continue
        if merged and merged[-1][2] == text and start - merged[-1][1] <= 1.0:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, max(end, start + 0.8), text])

    def ts(sec: float) -> str:
        ms = int(round(sec * 1000))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    return "\n\n".join(f"{i}\n{ts(a)} --> {ts(b)}\n{text}"
                       for i, (a, b, text) in enumerate(merged, 1)) + ("\n" if merged else "")


_RAPID_OCR = None


def rapid_ocr_engine():
    """Bundled OCR engine (RapidOCR + ONNX models, Chinese + English).

    Packaged Apps include it, so subtitle OCR needs NO Tesseract install.
    Returns None in a bare source checkout without the package, where the
    Tesseract fallback below is used instead.
    """
    global _RAPID_OCR
    if _RAPID_OCR is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _RAPID_OCR = RapidOCR()
        except Exception:
            _RAPID_OCR = False
    return _RAPID_OCR or None


def ocr_image_text(frame: Path, lang: str) -> str:
    engine = rapid_ocr_engine()
    if engine is not None:
        result, _ = engine(str(frame))
        if not result:
            return ""
        # reading order: top-to-bottom, then left-to-right
        lines = sorted(result, key=lambda r: (min(pt[1] for pt in r[0]),
                                              min(pt[0] for pt in r[0])))
        return " ".join(text.strip() for _, text, conf in lines if conf > 0.5).strip()
    tess = find_tool("tesseract")
    if tess:
        out = _run_capture([tess, str(frame), "stdout", "-l", lang, "--psm", "6"],
                           timeout=120)
        return out.stdout.strip()
    return ""


def setup_ocr(log=lambda m: print(m)) -> bool:
    if rapid_ocr_engine() is not None:
        return True  # bundled in the packaged App — install nothing
    if find_tool("tesseract"):
        return True
    system = platform.system()
    brew = shutil.which("brew") or ("/opt/homebrew/bin/brew"
                                    if Path("/opt/homebrew/bin/brew").exists() else None)
    if system == "Darwin" and brew:
        log("Installing Tesseract OCR (chi_tra/chi_sim/eng) via Homebrew…")
        subprocess.run([brew, "install", "tesseract", "tesseract-lang"], check=False)
    elif system == "Windows" and shutil.which("winget"):
        log("Installing Tesseract OCR via winget…")
        subprocess.run(["winget", "install", "--id", "UB-Mannheim.TesseractOCR", "-e",
                        "--accept-source-agreements", "--accept-package-agreements"],
                       check=False)
    elif system == "Linux" and shutil.which("apt-get") and shutil.which("pkexec"):
        subprocess.run(["pkexec", "apt-get", "install", "-y", "tesseract-ocr",
                        "tesseract-ocr-chi-tra", "tesseract-ocr-chi-sim"], check=False)
    return bool(find_tool("tesseract"))


def ocr_subtitle_to_srt(opts: ConvertOptions, title: TitleInfo, log=lambda m: print(m),
                        cancel=None) -> Path:
    """Bitmap DVD subtitle -> text SRT. Best-effort OCR; review the result."""
    if not opts.subtitle_numbers:
        raise ValueError("Choose a subtitle track to OCR.")
    if not setup_ocr(log):
        raise RuntimeError("OCR engine unavailable (bundled RapidOCR missing and "
                           "Tesseract could not be auto-installed). "
                           "Use burned-in subtitles instead.")
    ffmpeg, ffprobe = find_tool("ffmpeg"), find_tool("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("OCR needs FFmpeg. Press the one-click codec install button.")
    import tempfile
    work = Path(tempfile.mkdtemp(prefix="disc2video-ocr-"))
    source, eff_title = opts.source, title
    try:
        eff_title = ensure_title(opts, title, "ffmpeg")
    except Exception:
        if not find_tool("HandBrakeCLI"):
            raise
        log("OCR: using HandBrake bridge to reach the subtitle track…")
        bridge = ConvertOptions(source=opts.source, title=opts.title,
                                output=str(work / "bridge.mkv"), fmt="mkv", preset="fast",
                                smooth="none", audio_numbers=opts.audio_numbers[:1],
                                subtitle_numbers=opts.subtitle_numbers[:1],
                                subtitle_mode="soft", audio_mode="copy",
                                engine="handbrake", overwrite=True)
        convert(bridge, title, log=log, cancel=cancel)
        source = bridge.output
        eff_title = scan_ffmpeg(source).titles[0]
        opts = ConvertOptions(**{**opts.__dict__, "subtitle_numbers": [1]})
    track = next((s for s in eff_title.subtitles
                  if s.number == opts.subtitle_numbers[0]), None)
    if track is None or track.stream_index is None:
        raise RuntimeError("Subtitle stream not found for OCR.")
    # packet timings
    cmd = [ffprobe, "-v", "error", "-select_streams", str(track.stream_index),
           "-show_packets", "-show_entries", "packet=pts_time,duration_time",
           "-of", "json"]
    if is_dvd_source(source):
        cmd += ["-f", "dvdvideo", "-title", str(opts.title)]
    cmd += [source]
    packets = json.loads(_run_capture(cmd, timeout=600).stdout or "{}").get("packets", [])
    times = [(float(p.get("pts_time", 0)), float(p.get("duration_time", 0) or 0))
             for p in packets]
    # subtitle frames as PNGs
    frames_dir = work / "frames"
    frames_dir.mkdir()
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    if is_dvd_source(source):
        cmd += ["-f", "dvdvideo", "-title", str(opts.title)]
    cmd += ["-i", source, "-map", f"0:{track.stream_index}",
            "-vf", "scale=iw*2:ih*2:flags=lanczos,format=gray",
            "-fps_mode", "vfr", str(frames_dir / "%06d.png")]
    proc = _run_capture(cmd, timeout=3600)
    frames = sorted(frames_dir.glob("*.png"))
    if proc.returncode != 0 or not frames:
        raise RuntimeError("Could not extract subtitle images for OCR.")
    log(f"OCR: {len(frames)} subtitle images, language {opts.ocr_lang}…")
    entries = []
    for i, frame in enumerate(frames):
        if cancel is not None and cancel.is_set():
            raise InterruptedError("Cancelled by user")
        start, dur = times[i] if i < len(times) else (i * 3.0, 3.0)
        text = ocr_image_text(frame, opts.ocr_lang)
        if text:
            entries.append((start, start + (dur or 3.0), text))
    srt_text = build_srt(entries)
    if not srt_text.strip():
        raise RuntimeError("OCR found no readable subtitle text.")
    dest = Path(opts.output).with_suffix(".srt")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(srt_text, encoding="utf-8")
    log(f"✓ OCR subtitles saved: {dest} (please spot-check the text)")
    return dest


# ---- preflight / keep-awake / pause / deep verify
def preflight(opts: ConvertOptions, title: TitleInfo | None,
              log=lambda m: print(m)) -> list[str]:
    notes = []
    out_dir = Path(opts.output).expanduser().parent
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        free_mb = shutil.disk_usage(out_dir).free / 1048576
        need_mb = estimate_size_mb(opts, title) * 2.2
        if need_mb and free_mb < need_mb:
            raise RuntimeError(
                f"Not enough disk space: need about {need_mb:,.0f} MB free "
                f"(estimate + working copy), only {free_mb:,.0f} MB available.")
        notes.append(f"✓ Disk space OK ({free_mb:,.0f} MB free)")
    except RuntimeError:
        raise
    except Exception as exc:
        notes.append(f"⚠ Disk check skipped: {exc}")
    if platform.system() == "Darwin":
        try:
            batt = _run_capture(["pmset", "-g", "batt"], timeout=30).stdout
            if "Battery Power" in batt:
                notes.append("⚠ Running on battery — plug in for a full-disc encode.")
        except Exception:
            pass
    for note in disc_health(opts.source):
        notes.append(note)
    for note in notes:
        log(note)
    return notes


class keep_awake:
    """Prevent sleep during a long encode (macOS caffeinate / Linux inhibit / Windows)."""

    def __enter__(self):
        self.proc = None
        try:
            if platform.system() == "Darwin" and shutil.which("caffeinate"):
                self.proc = subprocess.Popen(["caffeinate", "-dimsu"])
            elif platform.system() == "Linux" and shutil.which("systemd-inhibit"):
                self.proc = subprocess.Popen(
                    ["systemd-inhibit", "--what=sleep", "--who=Disc2Video",
                     "--why=Converting DVD", "sleep", "infinity"])
            elif platform.system() == "Windows":
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000003)
        except Exception:
            self.proc = None
        return self

    def __exit__(self, *exc):
        if self.proc:
            self.proc.terminate()
        if platform.system() == "Windows":
            try:
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            except Exception:
                pass
        return False


_current_proc: subprocess.Popen | None = None
_paused = False


def toggle_pause() -> bool:
    """Pause/resume the running encoder (macOS/Linux). Returns paused state."""
    global _paused
    if _current_proc is None or _current_proc.poll() is not None:
        return False
    if platform.system() == "Windows":
        raise RuntimeError("Pause is not supported on Windows; use Cancel instead.")
    import signal
    _current_proc.send_signal(signal.SIGCONT if _paused else signal.SIGSTOP)
    _paused = not _paused
    return _paused


def verify_deep(path: Path, log=lambda m: print(m)) -> dict:
    """Check head+tail decode and audio/video duration sync — no need to eyeball the end."""
    info = verify_output(path)
    ffmpeg, ffprobe = find_tool("ffmpeg"), find_tool("ffprobe")
    if not ffmpeg or not ffprobe:
        return info
    proc = _run_capture([ffprobe, "-v", "error", "-show_streams", "-of", "json",
                         str(path)], timeout=120)
    try:
        streams = json.loads(proc.stdout).get("streams", [])
    except Exception:
        streams = []
    durations = {s.get("codec_type"): float(s.get("duration", 0) or 0)
                 for s in streams if s.get("duration")}
    if "video" in durations and "audio" in durations:
        diff = abs(durations["video"] - durations["audio"])
        info["av_sync_diff_sec"] = round(diff, 2)
        log(("✓" if diff <= 0.5 else "⚠") +
            f" A/V duration difference {diff:.2f}s")
    total = info.get("duration") or 0
    for label, start in (("head", 0), ("tail", max(0, total - 10))):
        if total and start >= total:
            continue
        proc = _run_capture([ffmpeg, "-v", "error", "-ss", str(start), "-i", str(path),
                             "-t", "10", "-f", "null", "-"], timeout=300)
        ok = proc.returncode == 0
        info[f"{label}_decode_ok"] = ok
        log(("✓" if ok else "⚠") + f" {label} 10s decode {'OK' if ok else 'FAILED'}")
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video:
        log(f"✓ Output {video.get('width')}×{video.get('height')} "
            f"(source resolution kept, never upscaled)")
    return info


def plan_jobs(opts: ConvertOptions) -> list[tuple[Path, int | None]]:
    """Output files for a conversion, incl. one-file-per-audio-track mode."""
    output = Path(opts.output)
    if opts.lossless_remux:
        output = output.with_suffix(".mkv")
    elif output.suffix.lower() != f".{opts.fmt}":
        output = output.with_suffix(f".{opts.fmt}")
    if (opts.fmt in AUDIO_FORMATS or opts.audio_per_file) and len(opts.audio_numbers) > 1:
        return [(output.with_name(f"{output.stem}_audio{n}{output.suffix}"), n)
                for n in opts.audio_numbers]
    return [(output, opts.audio_numbers[0] if opts.fmt in AUDIO_FORMATS else None)]



# ---------------------------------------------------------------- GUI
def gui() -> None:
    import queue
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    cfg = load_config()
    state = {
        "lang": cfg.get("lang", "zh_hant") if cfg.get("lang") in LANGS else "zh_hant",
        "scan": None, "title_no": None,
        "audio_checked": set(), "sub_checked": set(),
        "format": "mp4", "preset": "balanced", "smooth": "source",
        "audio_mode": "aac_stereo", "subtitle_mode": "burn",
        "srt_file": "", "output_manual": False, "busy": False,
    }
    cancel_event = threading.Event()
    events: queue.Queue = queue.Queue()
    codec_cache: dict = {}

    root = tk.Tk()
    root.title(APP_NAME)
    root.minsize(900, 740)
    style = ttk.Style()
    try:
        style.theme_use("aqua" if platform.system() == "Darwin" else "clam")
    except Exception:
        pass
    style.configure(".", font=("", 11))
    style.configure("Title.TLabel", font=("", 20, "bold"))
    style.configure("Head.TLabel", font=("", 12, "bold"))

    main = ttk.Frame(root, padding=14)
    main.pack(fill="both", expand=True)
    main.columnconfigure(0, weight=1)

    labels: dict[str, ttk.Label] = {}
    combos: dict[str, tuple[ttk.Combobox, list[str], dict]] = {}
    checks: dict[str, tuple[ttk.Checkbutton, tk.BooleanVar]] = {}
    buttons: dict[str, ttk.Button] = {}

    def T(key):
        return tr(state["lang"], key)

    def add_label(parent, key, row, col=0, style_name=None, **kw):
        lbl = ttk.Label(parent, text=T(key), style=style_name or "TLabel", **kw)
        lbl.grid(row=row, column=col, sticky="w", **{k: v for k, v in kw.items()
                                                    if k in ("padx", "pady", "columnspan")})
        labels[key] = lbl
        return lbl

    def add_combo(parent, key, codes, label_map, row, col):
        add_label(parent, key, row, col)
        box = ttk.Combobox(parent, state="readonly", width=34)
        box.grid(row=row, column=col + 1, sticky="ew", padx=(6, 14), pady=3)
        combos[key] = (box, codes, label_map)
        box.bind("<<ComboboxSelected>>", lambda _e, k=key: on_combo(k))
        return box

    def add_check(parent, key, row, col, default=False):
        var = tk.BooleanVar(value=default)
        chk = ttk.Checkbutton(parent, text=T(key), variable=var,
                              command=lambda: refresh_estimate())
        chk.grid(row=row, column=col, sticky="w", padx=(0, 14), pady=2)
        checks[key] = (chk, var)
        return var

    def add_button(parent, key, command, row, col, **kw):
        btn = ttk.Button(parent, text=T(key), command=command, **kw)
        btn.grid(row=row, column=col, padx=(0, 8), pady=4, sticky="w")
        buttons[key] = btn
        return btn

    # header + language
    header = ttk.Frame(main)
    header.grid(row=0, column=0, sticky="ew")
    header.columnconfigure(0, weight=1)
    ttk.Label(header, text=APP_NAME, style="Title.TLabel").grid(row=0, column=0, sticky="w")
    labels["subtitle"] = ttk.Label(header, text=T("subtitle"))
    labels["subtitle"].grid(row=1, column=0, sticky="w")
    lang_frame = ttk.Frame(header)
    lang_frame.grid(row=0, column=1, rowspan=2, sticky="e")
    labels["language"] = ttk.Label(lang_frame, text=T("language"))
    labels["language"].pack(side="left", padx=(0, 6))
    lang_box = ttk.Combobox(lang_frame, state="readonly", width=14,
                            values=[LANG_LABELS[c] for c in LANGS])
    lang_box.current(LANGS.index(state["lang"]))
    lang_box.pack(side="left")

    # codec row — user never hunts for codecs
    codec_frame = ttk.Frame(main)
    codec_frame.grid(row=1, column=0, sticky="ew", pady=(10, 2))
    codec_frame.columnconfigure(1, weight=1)
    labels["codecs"] = ttk.Label(codec_frame, text=T("codecs"), style="Head.TLabel")
    labels["codecs"].grid(row=0, column=0, sticky="w", padx=(0, 8))
    codec_status = ttk.Label(codec_frame, text="…", wraplength=560)
    codec_status.grid(row=0, column=1, sticky="w")
    add_button(codec_frame, "setup_codecs", lambda: run_setup(), 0, 2)

    # step 1 source
    step1 = ttk.LabelFrame(main, text=T("step1"), padding=10)
    step1.grid(row=2, column=0, sticky="ew", pady=6)
    step1.columnconfigure(0, weight=1)
    source_var = tk.StringVar()
    ttk.Entry(step1, textvariable=source_var).grid(row=0, column=0, sticky="ew", padx=(0, 8))
    add_button(step1, "pick_folder", lambda: pick_source(folder=True), 0, 1)
    add_button(step1, "pick_file", lambda: pick_source(folder=False), 0, 2)
    add_button(step1, "scan", lambda: run_scan(), 0, 3)
    labels["source_hint"] = ttk.Label(step1, text=T("source_hint"))
    labels["source_hint"].grid(row=1, column=0, columnspan=4, sticky="w", pady=(4, 0))

    # step 2 tracks
    step2 = ttk.LabelFrame(main, text=T("step2"), padding=10)
    step2.grid(row=3, column=0, sticky="ew", pady=6)
    step2.columnconfigure(1, weight=1)
    add_label(step2, "title", 0, 0)
    title_box = ttk.Combobox(step2, state="readonly", width=52)
    title_box.grid(row=0, column=1, sticky="ew", padx=(6, 0), pady=3)
    title_box.bind("<<ComboboxSelected>>", lambda _e: on_title_change())
    recommend_label = ttk.Label(step2, text="", wraplength=760)
    recommend_label.grid(row=1, column=0, columnspan=2, sticky="w")
    add_label(step2, "audio_tracks", 2, 0)
    audio_frame = ttk.Frame(step2)
    audio_frame.grid(row=2, column=1, sticky="w")
    add_label(step2, "subtitle_tracks", 3, 0)
    sub_frame = ttk.Frame(step2)
    sub_frame.grid(row=3, column=1, sticky="w")
    srt_row = ttk.Frame(step2)
    srt_row.grid(row=4, column=1, sticky="w", pady=(4, 0))
    add_button(srt_row, "add_srt", lambda: pick_srt(), 0, 0)
    srt_label = ttk.Label(srt_row, text="")
    srt_label.grid(row=0, column=1, sticky="w")

    # step 3 output
    step3 = ttk.LabelFrame(main, text=T("step3"), padding=10)
    step3.grid(row=4, column=0, sticky="ew", pady=6)
    step3.columnconfigure(1, weight=1)
    step3.columnconfigure(3, weight=1)
    add_combo(step3, "format", list(ALL_FORMATS), FORMAT_LABELS, 0, 0)
    add_combo(step3, "preset", list(PRESETS), {k: v["label"] for k, v in PRESETS.items()}, 0, 2)
    add_combo(step3, "smooth", list(SMOOTH_MODES),
              {k: v["label"] for k, v in SMOOTH_MODES.items()}, 1, 0)
    add_combo(step3, "audio_mode", list(AUDIO_MODES),
              {k: v["label"] for k, v in AUDIO_MODES.items()}, 1, 2)
    add_combo(step3, "subtitle_mode", list(SUBTITLE_MODES),
              {k: v["label"] for k, v in SUBTITLE_MODES.items()}, 2, 0)
    estimate_label = ttk.Label(step3, text="")
    estimate_label.grid(row=2, column=2, columnspan=2, sticky="w")
    add_label(step3, "options", 3, 0)
    opt_frame = ttk.Frame(step3)
    opt_frame.grid(row=3, column=1, columnspan=3, sticky="w")
    add_check(opt_frame, "opt_autocrop", 0, 0, default=True)
    add_check(opt_frame, "opt_denoise", 0, 1)
    add_check(opt_frame, "opt_normalize", 0, 2)
    add_check(opt_frame, "opt_hardware", 1, 0)
    add_check(opt_frame, "opt_lossless", 1, 1)
    add_check(opt_frame, "opt_all_titles", 1, 2)
    add_check(opt_frame, "opt_eject", 1, 3)
    add_check(opt_frame, "opt_ocr", 2, 0)
    add_check(opt_frame, "opt_audio_per_file", 2, 1)
    add_check(opt_frame, "opt_sharpen", 2, 2)
    add_label(step3, "output", 4, 0)
    output_var = tk.StringVar()
    out_entry = ttk.Entry(step3, textvariable=output_var)
    out_entry.grid(row=4, column=1, columnspan=2, sticky="ew", padx=(6, 8), pady=3)
    out_entry.bind("<KeyRelease>", lambda _e: state.update(output_manual=True))
    add_button(step3, "browse", lambda: pick_output(), 4, 3)

    # actions
    actions = ttk.Frame(main)
    actions.grid(row=5, column=0, sticky="ew", pady=(6, 2))
    add_button(actions, "preview", lambda: run_convert("preview"), 0, 0)
    add_button(actions, "compare_preview", lambda: run_convert("compare"), 0, 1)
    add_button(actions, "start", lambda: run_convert("full"), 0, 2)
    add_button(actions, "cancel", lambda: cancel_event.set(), 0, 3)
    add_button(actions, "open_folder", lambda: open_output_folder(), 0, 4)
    add_button(actions, "pause", lambda: on_pause(), 1, 0)
    add_button(actions, "backup_structure", lambda: run_backup(), 1, 1)
    progress_bar = ttk.Progressbar(main, maximum=100)
    progress_bar.grid(row=6, column=0, sticky="ew", pady=4)
    status_label = ttk.Label(main, text=T("ready"))
    status_label.grid(row=7, column=0, sticky="w")
    labels["log"] = ttk.Label(main, text=T("log"), style="Head.TLabel")
    labels["log"].grid(row=8, column=0, sticky="w", pady=(6, 2))
    log_text = tk.Text(main, height=7, wrap="word")
    log_text.grid(row=9, column=0, sticky="nsew")
    main.rowconfigure(9, weight=1)
    labels["legal"] = ttk.Label(main, text=T("legal"), wraplength=840)
    labels["legal"].grid(row=10, column=0, sticky="w", pady=(6, 0))
    frames = {"step1": step1, "step2": step2, "step3": step3}

    # ---------- helpers
    def log(msg):
        events.put(("log", str(msg)))

    def current_title() -> TitleInfo | None:
        scan = state["scan"]
        if not scan:
            return None
        return next((t for t in scan.titles if t.index == state["title_no"]), None)

    def combo_code(key):
        box, codes, _ = combos[key]
        idx = box.current()
        return codes[idx] if 0 <= idx < len(codes) else codes[0]

    def set_combo(key, code):
        box, codes, _ = combos[key]
        if code in codes:
            box.current(codes.index(code))

    def refresh_combos():
        for key, (box, codes, label_map) in combos.items():
            current = state[key]
            box["values"] = [label_map[c][state["lang"]] for c in codes]
            set_combo(key, current)

    def refresh_codec_status():
        report = codec_cache.get("report") or codec_report()
        codec_cache["report"] = report
        if report["ok"]:
            codec_status.config(text="✓ " + T("codecs_ok"))
        elif report.get("usable"):
            missing = [k for k, v in report["tools"].items() if not v]
            codec_status.config(text="⚠ " + ", ".join(missing) + " — " + T("setup_codecs"))
        else:
            codec_status.config(text="⚠ " + T("engine_missing"))
        return report

    def refresh_tracks():
        for frame in (audio_frame, sub_frame):
            for child in frame.winfo_children():
                child.destroy()
        title = current_title()
        if not title:
            ttk.Label(audio_frame, text=T("scan_first")).pack(side="left")
            ttk.Label(sub_frame, text=T("scan_first")).pack(side="left")
            return
        if not title.audio:
            ttk.Label(audio_frame, text=T("no_tracks")).pack(side="left")
        for track in title.audio:
            var = tk.BooleanVar(value=track.number in state["audio_checked"])
            ttk.Checkbutton(
                audio_frame, text=track.label(state["lang"]), variable=var,
                command=lambda n=track.number, v=var: toggle("audio_checked", n, v),
            ).pack(side="left", padx=(0, 12))
        if not title.subtitles:
            ttk.Label(sub_frame, text=T("no_tracks")).pack(side="left")
        for track in title.subtitles:
            var = tk.BooleanVar(value=track.number in state["sub_checked"])
            ttk.Checkbutton(
                sub_frame, text=track.label(state["lang"]), variable=var,
                command=lambda n=track.number, v=var: toggle("sub_checked", n, v),
            ).pack(side="left", padx=(0, 12))
        tip = recommend_smooth(title, state["lang"])
        recommend_label.config(text=(f"{T('recommend')}：{tip}" if tip else ""))
        refresh_estimate()

    def toggle(key, number, var):
        (state[key].add if var.get() else state[key].discard)(number)
        refresh_estimate()

    def refresh_titles():
        scan = state["scan"]
        if not scan:
            title_box["values"] = []
            return
        title_box["values"] = [t.label(state["lang"]) for t in scan.titles]
        idx = next((i for i, t in enumerate(scan.titles)
                    if t.index == state["title_no"]), 0)
        title_box.current(idx)

    def default_output():
        if state["output_manual"]:
            return
        source = source_var.get().strip()
        stem = Path(source).stem if source else "movie"
        if stem.upper() in ("VIDEO_TS", ""):
            stem = Path(source).parent.name or "movie"
        out_dir = Path.home() / "Movies" / "Disc2Video"
        if platform.system() == "Windows":
            out_dir = Path.home() / "Videos" / "Disc2Video"
        title_part = f"_title{state['title_no']}" if state["title_no"] else ""
        output_var.set(str(out_dir / f"{stem}{title_part}.{state['format']}"))

    def refresh_estimate(*_args):
        title = current_title()
        if not title:
            estimate_label.config(text="")
            return
        opts = build_opts(preview=False)
        mb = estimate_size_mb(opts, title)
        estimate_label.config(text=f"{T('estimate')} {mb:,.0f} MB" if mb else "")

    def build_opts(preview: bool) -> ConvertOptions:
        title = current_title()
        opts = ConvertOptions(
            source=source_var.get().strip(),
            title=state["title_no"] or 1,
            output=output_var.get().strip() or f"output.{state['format']}",
            fmt=state["format"], preset=state["preset"], smooth=state["smooth"],
            audio_numbers=sorted(state["audio_checked"]),
            subtitle_numbers=sorted(state["sub_checked"]),
            subtitle_mode=state["subtitle_mode"], audio_mode=state["audio_mode"],
            auto_crop=checks["opt_autocrop"][1].get(),
            denoise=checks["opt_denoise"][1].get(),
            normalize_audio=checks["opt_normalize"][1].get(),
            hardware=checks["opt_hardware"][1].get(),
            lossless_remux=checks["opt_lossless"][1].get(),
            eject_when_done=checks["opt_eject"][1].get(),
            ocr_subtitles=checks["opt_ocr"][1].get(),
            audio_per_file=checks["opt_audio_per_file"][1].get(),
            sharpen=checks["opt_sharpen"][1].get(),
            srt_file=state["srt_file"],
        )
        if preview and title:
            opts.preview_start = min(600.0, max(0.0, title.duration / 3))
            opts.preview_seconds = 30
            p = Path(opts.output)
            opts.output = str(p.with_name(f"{p.stem}_preview{p.suffix}"))
            opts.overwrite = True
        return opts

    # ---------- events
    def on_combo(key):
        state[key] = combo_code(key)
        if key == "format":
            fmt = state["format"]
            if fmt in AUDIO_FORMATS:
                state["subtitle_mode"] = "none"
                set_combo("subtitle_mode", "none")
            elif fmt == "mkv" and state["subtitle_mode"] == "burn":
                state["subtitle_mode"] = "soft"
                set_combo("subtitle_mode", "soft")
                state["audio_mode"] = "copy"
                set_combo("audio_mode", "copy")
            elif fmt == "mp4" and state["subtitle_mode"] == "soft":
                state["subtitle_mode"] = "burn"
                set_combo("subtitle_mode", "burn")
            if not state["output_manual"]:
                default_output()
            else:
                p = Path(output_var.get())
                output_var.set(str(p.with_suffix(f".{fmt}")))
        refresh_estimate()

    def on_title_change():
        scan = state["scan"]
        if not scan or title_box.current() < 0:
            return
        title = scan.titles[title_box.current()]
        state["title_no"] = title.index
        state["audio_checked"] = {title.audio[0].number} if title.audio else set()
        state["sub_checked"] = {title.subtitles[0].number} if title.subtitles else set()
        refresh_tracks()
        default_output()

    def on_language(_event=None):
        state["lang"] = LANGS[lang_box.current()]
        cfg["lang"] = state["lang"]
        save_config(cfg)
        for key, lbl in labels.items():
            lbl.config(text=T(key))
        for key, frame in frames.items():
            frame.config(text=T(key))
        for key, btn in buttons.items():
            btn.config(text=T(key))
        for key, (chk, _var) in checks.items():
            chk.config(text=T(key))
        refresh_combos()
        refresh_titles()
        refresh_tracks()
        refresh_codec_status()
        status_label.config(text=T("ready"))

    lang_box.bind("<<ComboboxSelected>>", on_language)

    def pick_source(folder: bool):
        path = (filedialog.askdirectory() if folder else
                filedialog.askopenfilename(filetypes=[
                    ("DVD / video", "*.iso *.img *.vob *.mp4 *.mkv *.mov *.avi *.ts *.m2ts"),
                    ("All files", "*.*")]))
        if path:
            source_var.set(path)
            state["output_manual"] = False
            default_output()
            run_scan()

    def pick_output():
        path = filedialog.asksaveasfilename(
            defaultextension=f".{state['format']}",
            initialfile=Path(output_var.get()).name)
        if path:
            output_var.set(path)
            state["output_manual"] = True

    def pick_srt():
        path = filedialog.askopenfilename(filetypes=[("SRT subtitles", "*.srt")])
        if path:
            state["srt_file"] = path
            srt_label.config(text=Path(path).name)
            if state["subtitle_mode"] == "none":
                state["subtitle_mode"] = "soft" if state["format"] == "mkv" else "burn"
                set_combo("subtitle_mode", state["subtitle_mode"])

    def open_output_folder():
        folder = Path(output_var.get()).expanduser().parent
        folder.mkdir(parents=True, exist_ok=True)
        if platform.system() == "Darwin":
            subprocess.Popen(["open", str(folder)])
        elif platform.system() == "Windows":
            os.startfile(folder)  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", str(folder)])

    def set_busy(busy: bool, status_key: str):
        state["busy"] = busy
        status_label.config(text=T(status_key))
        for key in ("scan", "preview", "compare_preview", "start", "setup_codecs"):
            buttons[key].config(state="disabled" if busy else "normal")

    def on_pause():
        try:
            paused = toggle_pause()
            log("⏸ Paused" if paused else "▶ Resumed")
        except Exception as exc:
            messagebox.showinfo(APP_NAME, str(exc))

    def run_backup():
        source = source_var.get().strip()
        if not source:
            messagebox.showinfo(APP_NAME, T("pick_source_first"))
            return
        dest = filedialog.askdirectory()
        if not dest:
            return
        set_busy(True, "converting")

        def work():
            try:
                backup_structure(source, dest, log=log)
                events.put(("convert_done", "full"))
            except Exception as exc:
                log(f"✗ {exc}")
                events.put(("failed", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def run_setup():
        if state["busy"]:
            return
        cancel_event.clear()
        set_busy(True, "converting")

        def work():
            try:
                report = setup_codecs(log=log)
                codec_cache["report"] = report
                events.put(("setup_done", report["ok"]))
            except Exception as exc:
                log(f"✗ {exc}")
                events.put(("setup_done", False))

        threading.Thread(target=work, daemon=True).start()

    def run_scan():
        source = source_var.get().strip()
        if not source:
            messagebox.showinfo(APP_NAME, T("pick_source_first"))
            return
        if state["busy"]:
            return
        set_busy(True, "scanning")

        def work():
            try:
                result = scan(source)
                events.put(("scan_done", result))
            except Exception as exc:
                log(f"✗ {exc}")
                events.put(("failed", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def run_convert(mode: str):
        title = current_title()
        if not title:
            messagebox.showinfo(APP_NAME, T("scan_before_convert"))
            return
        if state["busy"]:
            return
        opts = build_opts(preview=(mode == "preview"))
        all_titles = checks["opt_all_titles"][1].get() and mode == "full"
        if mode == "full" and Path(opts.output).exists() and not all_titles:
            if not messagebox.askyesno(APP_NAME, T("overwrite_q")):
                return
            opts.overwrite = True
        cancel_event.clear()
        progress_bar["value"] = 0
        state["encode_started"] = time.time()
        set_busy(True, "converting")

        def work():
            try:
                if mode == "compare":
                    preview_compare(opts, title, log=log,
                                    progress=lambda p: events.put(("progress", p)),
                                    cancel=cancel_event)
                elif all_titles:
                    base = Path(opts.output)
                    for t in state["scan"].titles:
                        if t.duration < 10:
                            log(f"Skip short title {t.index} ({fmt_duration(t.duration)})")
                            continue
                        clone = ConvertOptions(**{**opts.__dict__})
                        clone.title = t.index
                        clone.audio_numbers = [n for n in opts.audio_numbers
                                               if any(a.number == n for a in t.audio)] \
                            or ([t.audio[0].number] if t.audio else [])
                        clone.subtitle_numbers = [n for n in opts.subtitle_numbers
                                                  if any(s.number == n for s in t.subtitles)]
                        clone.output = str(base.with_name(
                            f"{base.stem}_title{t.index}{base.suffix}"))
                        clone.overwrite = True
                        log(f"— Title {t.index} —")
                        convert(clone, t, log=log,
                                progress=lambda p: events.put(("progress", p)),
                                cancel=cancel_event)
                else:
                    convert(opts, title, log=log,
                            progress=lambda p: events.put(("progress", p)),
                            cancel=cancel_event)
                events.put(("convert_done", mode))
            except InterruptedError:
                events.put(("cancelled", None))
            except Exception as exc:
                log(f"✗ {exc}")
                events.put(("failed", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def poll():
        try:
            while True:
                kind, payload = events.get_nowait()
                if kind == "log":
                    log_text.insert("end", payload + "\n")
                    log_text.see("end")
                elif kind == "progress":
                    progress_bar["value"] = payload
                    started = state.get("encode_started")
                    if started and payload > 2:
                        elapsed = time.time() - started
                        eta = elapsed * (100 - payload) / payload
                        status_label.config(
                            text=f"{payload:.0f}% · ETA {fmt_duration(eta)}")
                elif kind == "scan_done":
                    state["scan"] = payload
                    main_title = recommended_title(payload.titles) or payload.main_title()
                    for note in title_advice(payload.titles, state["lang"]):
                        log(note)
                    for note in disc_health(source_var.get().strip()):
                        log(note)
                    state["title_no"] = main_title.index if main_title else None
                    if main_title:
                        state["audio_checked"] = {main_title.audio[0].number} if main_title.audio else set()
                        state["sub_checked"] = {main_title.subtitles[0].number} if main_title.subtitles else set()
                    for warning in payload.warnings:
                        log("⚠ " + warning)
                    log(f"✓ {len(payload.titles)} title(s) via {payload.engine}")
                    refresh_titles()
                    refresh_tracks()
                    default_output()
                    set_busy(False, "ready")
                elif kind == "setup_done":
                    refresh_codec_status()
                    set_busy(False, "ready")
                    messagebox.showinfo(APP_NAME, T("setup_done" if payload else "setup_failed"))
                elif kind == "convert_done":
                    progress_bar["value"] = 100
                    set_busy(False, "done")
                    messagebox.showinfo(
                        APP_NAME, T("preview_done" if payload in ("preview", "compare")
                                    else "full_done"))
                elif kind == "cancelled":
                    set_busy(False, "cancelled")
                elif kind == "failed":
                    set_busy(False, "failed")
        except queue.Empty:
            pass
        root.after(120, poll)

    refresh_combos()
    refresh_tracks()
    default_output()
    report = refresh_codec_status()
    root.after(120, poll)
    if not report["ok"]:
        def ask_install():
            if messagebox.askyesno(APP_NAME, T("codecs_missing_q")):
                run_setup()
        root.after(600, ask_install)
    root.mainloop()


# ---------------------------------------------------------------- CLI
def _print_scan(result: ScanResult, lang: str) -> None:
    for warning in result.warnings:
        print("⚠", warning)
    for title in result.titles:
        print(title.label(lang))
        for track in title.audio + title.subtitles:
            print("   ", track.label(lang))
        tip = recommend_smooth(title, lang)
        if tip:
            print("   💡", tip)
    for note in title_advice(result.titles, lang):
        print(note)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False, prog="dvd2video", description=APP_NAME)
    parser.add_argument("--lang", choices=LANGS, default=load_config().get("lang", "zh_hant"))
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("gui", help="Open the graphical interface (default)")
    sub.add_parser("doctor", help="Check engines and codecs")
    sub.add_parser("setup", help="One-click install/repair of all required codecs")
    p_backup = sub.add_parser("backup-structure",
                              help="Copy readable disc structure, preserving menus")
    p_backup.add_argument("source")
    p_backup.add_argument("dest")
    p_verify = sub.add_parser("verify", help="Deep-check an output file (head/tail/sync)")
    p_verify.add_argument("file")
    p_scan = sub.add_parser("scan", help="List titles, audio and subtitle tracks")
    p_scan.add_argument("source")
    p_scan.add_argument("--engine", choices=("auto", "handbrake", "ffmpeg"), default="auto")
    p_conv = sub.add_parser("convert", help="Convert a title to video or audio")
    p_conv.add_argument("source")
    p_conv.add_argument("--title", type=int, default=0, help="0 = longest (main feature)")
    p_conv.add_argument("--all-titles", action="store_true")
    p_conv.add_argument("--format", choices=ALL_FORMATS, default="mp4")
    p_conv.add_argument("--preset", choices=tuple(PRESETS), default="balanced")
    p_conv.add_argument("--smooth", choices=tuple(SMOOTH_MODES), default="source")
    p_conv.add_argument("--audio", default="1", help='e.g. "1,2", "all", "none"')
    p_conv.add_argument("--subtitles", default="", help='e.g. "1", "1,2", "all"')
    p_conv.add_argument("--subtitle-mode", choices=tuple(SUBTITLE_MODES), default=None)
    p_conv.add_argument("--audio-mode", choices=tuple(AUDIO_MODES), default="aac_stereo")
    p_conv.add_argument("--engine", choices=("auto", "handbrake", "ffmpeg"), default="auto")
    p_conv.add_argument("--output", default="")
    p_conv.add_argument("--preview", type=float, default=0, help="Preview seconds (e.g. 30)")
    p_conv.add_argument("--preview-start", type=float, default=None)
    p_conv.add_argument("--preview-compare", action="store_true",
                        help="20s previews in source/bob/cfr smoothness modes")
    p_conv.add_argument("--srt", default="", help="External .srt subtitle file")
    p_conv.add_argument("--angle", type=int, default=1)
    p_conv.add_argument("--chapters-range", default="", help='e.g. "3-6" (HandBrake)')
    p_conv.add_argument("--no-crop", action="store_true")
    p_conv.add_argument("--denoise", action="store_true")
    p_conv.add_argument("--normalize", action="store_true")
    p_conv.add_argument("--hardware", action="store_true")
    p_conv.add_argument("--lossless", action="store_true", help="Lossless MKV remux")
    p_conv.add_argument("--eject", action="store_true")
    p_conv.add_argument("--ocr-subtitles", action="store_true",
                        help="OCR bitmap DVD subtitles to text SRT (switchable in MP4)")
    p_conv.add_argument("--ocr-lang", default="chi_tra+eng")
    p_conv.add_argument("--audio-per-file", action="store_true",
                        help="One video file per audio track (TV-friendly MP4)")
    p_conv.add_argument("--sharpen", action="store_true")
    p_conv.add_argument("--overwrite", action="store_true")
    p_conv.add_argument("--dry-run", action="store_true", help="Print the encoder command only")
    args = parser.parse_args(argv)
    lang = args.lang if args.lang in LANGS else "zh_hant"

    if args.command in (None, "gui"):
        gui()
        return 0
    if args.command == "doctor":
        report = codec_report()
        for name, path in report["tools"].items():
            print(f"{name}: {path or 'NOT FOUND'}")
        print("FFmpeg encoders:", ", ".join(
            f"{k}={'✓' if v else '✗'}" for k, v in report["encoders"].items()))
        print("FFmpeg decoders:", ", ".join(
            f"{k}={'✓' if v else '✗'}" for k, v in report["decoders"].items()))
        print("dvdvideo demuxer:", "✓" if report["dvdvideo"] else "✗ (HandBrake route still works)")
        print("All codecs ready:", "✓" if report["ok"] else "✗ — run: dvd2video setup")
        print("Subtitle OCR:", "✓ bundled (RapidOCR, install nothing)"
              if rapid_ocr_engine() is not None
              else ("✓ Tesseract" if find_tool("tesseract") else "✗ unavailable"))
        return 0 if report["ok"] else 1
    if args.command == "setup":
        report = setup_codecs()
        return 0 if report["ok"] else 1
    if args.command == "backup-structure":
        backup_structure(args.source, args.dest)
        return 0
    if args.command == "verify":
        verify_deep(Path(args.file))
        return 0
    if args.command == "scan":
        _print_scan(scan(args.source, args.engine), lang)
        return 0

    # convert
    result = scan(args.source, args.engine if args.engine != "auto" else "auto")
    _print_scan(result, lang)
    titles = result.titles if args.all_titles else [
        next((t for t in result.titles if t.index == args.title), None)
        or result.main_title()]
    last_pct = [-1]

    def progress(pct):
        if int(pct) != last_pct[0] and int(pct) % 5 == 0:
            last_pct[0] = int(pct)
            print(f"\r{pct:.0f}%", end="", flush=True)

    for title in titles:
        if title is None or (args.all_titles and title.duration < 10):
            continue
        subtitle_mode = args.subtitle_mode or (
            "none" if not args.subtitles else
            "soft" if args.format == "mkv" else "burn")
        output = args.output
        if not output:
            stem = Path(args.source).stem or "movie"
            if stem.upper() == "VIDEO_TS":
                stem = Path(args.source).parent.name or "movie"
            output = f"{stem}_title{title.index}.{args.format}"
        elif args.all_titles:
            p = Path(output)
            output = str(p.with_name(f"{p.stem}_title{title.index}{p.suffix}"))
        opts = ConvertOptions(
            source=args.source, title=title.index, output=output, fmt=args.format,
            preset=args.preset, smooth=args.smooth,
            audio_numbers=parse_numbers(args.audio, [a.number for a in title.audio]),
            subtitle_numbers=parse_numbers(args.subtitles,
                                           [s.number for s in title.subtitles]),
            subtitle_mode=subtitle_mode, audio_mode=args.audio_mode,
            engine=args.engine, srt_file=args.srt, angle=args.angle,
            chapters_range=args.chapters_range, auto_crop=not args.no_crop,
            denoise=args.denoise, normalize_audio=args.normalize,
            hardware=args.hardware, lossless_remux=args.lossless,
            eject_when_done=args.eject, overwrite=args.overwrite,
            ocr_subtitles=args.ocr_subtitles, ocr_lang=args.ocr_lang,
            audio_per_file=args.audio_per_file, sharpen=args.sharpen,
            preview_seconds=args.preview or None, preview_start=args.preview_start)
        if args.dry_run:
            engine = resolve_engine(opts)
            eff_title = ensure_title(opts, title, engine)
            cmd = (build_handbrake_cmd(opts, eff_title, find_tool("HandBrakeCLI"), output)
                   if engine == "handbrake" else
                   build_ffmpeg_cmd(opts, eff_title, find_tool("ffmpeg"), output,
                                    audio_only_track=opts.audio_numbers[0]
                                    if args.format in AUDIO_FORMATS else None))
            print(" ".join(cmd))
            continue
        if args.preview_compare:
            preview_compare(opts, title, progress=progress)
        else:
            convert(opts, title, progress=progress)
        print()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError, FileExistsError) as exc:
        print(f"✗ {exc}", file=sys.stderr)
        raise SystemExit(1)
