#!/usr/bin/env python3
"""Download official portable codecs into packaging/bundled-tools/.

Run this BEFORE PyInstaller (the build scripts and GitHub Actions workflow
already do). The codecs are then bundled INSIDE the App, so end users
install nothing — no Python, no HandBrake, no FFmpeg, no codec packs.

What is bundled per platform:
  Linux   : BtbN FFmpeg GPL build (ffmpeg + ffprobe; includes libx264,
            libx265, libvpx-vp9, libmp3lame, libopus, AAC, AC-3, FLAC,
            MPEG-2 + DVD-subtitle decoding and the dvdvideo demuxer).
            HandBrake has no official portable Linux CLI build; the
            bundled FFmpeg covers every codec and DVD-structure reading.
  Windows : BtbN FFmpeg GPL build + official HandBrakeCLI portable zip.
  macOS   : evermeet.cx FFmpeg/ffprobe static builds + official
            HandBrakeCLI from the HandBrake DMG.
Licences of the bundled binaries are copied alongside them.
"""
from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "bundled-tools"
UA = {"User-Agent": "Disc2Video-packaging/1.2"}


def download(url: str, dest: Path) -> Path:
    print(f"Downloading {url}")
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest, "wb") as fh:
        shutil.copyfileobj(resp, fh, length=1024 * 512)
    print(f"  -> {dest.name} ({dest.stat().st_size // 1048576} MB)")
    return dest


def fetch_btbn(variant: str, tmp: Path) -> None:
    """BtbN FFmpeg-Builds: full GPL builds incl. dvdvideo demuxer."""
    if variant.startswith("win"):
        url = ("https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
               "ffmpeg-master-latest-win64-gpl.zip")
        archive = download(url, tmp / "ffmpeg.zip")
        with zipfile.ZipFile(archive) as zf:
            for name in zf.namelist():
                base = Path(name).name
                if "/bin/" in name and base in ("ffmpeg.exe", "ffprobe.exe"):
                    (OUT / base).write_bytes(zf.read(name))
                if base.upper().startswith("LICENSE"):
                    (OUT / "FFMPEG-LICENSE.txt").write_bytes(zf.read(name))
    else:
        url = ("https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
               "ffmpeg-master-latest-linux64-gpl.tar.xz")
        archive = download(url, tmp / "ffmpeg.tar.xz")
        with tarfile.open(archive) as tf:
            for member in tf.getmembers():
                base = Path(member.name).name
                if "/bin/" in member.name and base in ("ffmpeg", "ffprobe"):
                    src = tf.extractfile(member)
                    if src:
                        (OUT / base).write_bytes(src.read())
                        (OUT / base).chmod(0o755)
                if base.upper().startswith("LICENSE"):
                    src = tf.extractfile(member)
                    if src:
                        (OUT / "FFMPEG-LICENSE.txt").write_bytes(src.read())


def fetch_handbrake_windows(tmp: Path) -> None:
    req = urllib.request.Request(
        "https://api.github.com/repos/HandBrake/HandBrake/releases/latest", headers=UA)
    with urllib.request.urlopen(req, timeout=60) as resp:
        release = json.load(resp)
    asset = next(a for a in release["assets"]
                 if a["name"].startswith("HandBrakeCLI") and a["name"].endswith("win-x86_64.zip"))
    archive = download(asset["browser_download_url"], tmp / asset["name"])
    with zipfile.ZipFile(archive) as zf:
        for name in zf.namelist():
            if Path(name).name == "HandBrakeCLI.exe":
                (OUT / "HandBrakeCLI.exe").write_bytes(zf.read(name))


def fetch_macos(tmp: Path) -> None:
    for tool in ("ffmpeg", "ffprobe"):
        archive = download(f"https://evermeet.cx/ffmpeg/getrelease/{tool}/zip",
                           tmp / f"{tool}.zip")
        with zipfile.ZipFile(archive) as zf:
            for name in zf.namelist():
                if Path(name).name == tool:
                    (OUT / tool).write_bytes(zf.read(name))
                    (OUT / tool).chmod(0o755)
    req = urllib.request.Request(
        "https://api.github.com/repos/HandBrake/HandBrake/releases/latest", headers=UA)
    with urllib.request.urlopen(req, timeout=60) as resp:
        release = json.load(resp)
    asset = next(a for a in release["assets"]
                 if a["name"].startswith("HandBrakeCLI") and a["name"].endswith(".dmg"))
    dmg = download(asset["browser_download_url"], tmp / asset["name"])
    mount = tmp / "hb-mount"
    subprocess.run(["hdiutil", "attach", str(dmg), "-mountpoint", str(mount),
                    "-nobrowse", "-quiet"], check=True)
    try:
        binary = next(mount.rglob("HandBrakeCLI"))
        shutil.copy2(binary, OUT / "HandBrakeCLI")
        (OUT / "HandBrakeCLI").chmod(0o755)
    finally:
        subprocess.run(["hdiutil", "detach", str(mount), "-quiet"], check=False)


def verify() -> None:
    ffmpeg = OUT / ("ffmpeg.exe" if sys.platform.startswith("win") else "ffmpeg")
    out = subprocess.run([str(ffmpeg), "-hide_banner", "-encoders"],
                         capture_output=True, text=True).stdout
    needed = ("libx264", "libx265", "aac", "ac3", "libvpx-vp9",
              "libopus", "libmp3lame", "flac")
    missing = [n for n in needed if n not in out]
    demux = subprocess.run([str(ffmpeg), "-hide_banner", "-demuxers"],
                           capture_output=True, text=True).stdout
    print("Bundled:", ", ".join(sorted(p.name for p in OUT.iterdir())))
    print("Encoders OK" if not missing else f"MISSING encoders: {missing}")
    print("dvdvideo demuxer:", "yes" if "dvdvideo" in demux else "NO (disc-structure reading limited)")
    if missing:
        raise SystemExit("Bundled FFmpeg is missing required encoders; not packaging.")


def ensure_ocr_package() -> None:
    """Bundled subtitle OCR: install RapidOCR into the BUILD environment so
    PyInstaller packs it (with its Chinese/English models) into the App.
    End users then need no Tesseract. Done here so every build route —
    local scripts and CI alike — gets it without extra steps."""
    try:
        import rapidocr_onnxruntime  # noqa: F401
        print("RapidOCR already present for bundling")
        return
    except ImportError:
        pass
    print("Installing RapidOCR for bundling (subtitle OCR, no Tesseract needed)…")
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet",
                    "rapidocr-onnxruntime", "pillow"], check=True)


def main() -> None:
    ensure_ocr_package()
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = HERE / ".codec-downloads"
    tmp.mkdir(exist_ok=True)
    try:
        if sys.platform.startswith("win"):
            fetch_btbn("win64", tmp)
            fetch_handbrake_windows(tmp)
        elif sys.platform == "darwin":
            fetch_macos(tmp)
        elif platform.machine() in ("x86_64", "AMD64"):
            fetch_btbn("linux64", tmp)
        else:
            raise SystemExit(f"No bundled-codec recipe for {sys.platform}/{platform.machine()}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    verify()


if __name__ == "__main__":
    main()
