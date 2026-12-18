#!/usr/bin/env python3
"""版面截圖檢查：虛擬顯示下影普通/進階/大字/高對比四張，存 docs/screenshots/。
用法（Linux）：xvfb-run -a python3 scripts/screenshots.py
每張圖用獨立 HOME 設定，唔影響用戶真設定。"""
import json, os, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "screenshots"
SHOTS = [
    ("normal.png", {"mode": "normal", "font_scale": "large"}),
    ("advanced.png", {"mode": "advanced", "font_scale": "standard"}),
    ("extra-large.png", {"mode": "normal", "font_scale": "extra"}),
    ("high-contrast.png", {"mode": "normal", "font_scale": "large",
                           "high_contrast": True}),
    ("collection.png", {"mode": "normal", "font_scale": "large"}, "collection"),
    ("ai-translate.png", {"mode": "advanced", "font_scale": "standard"},
     "ai_translate"),
    ("wizard.png", {"mode": "normal", "font_scale": "large"}, "wizard"),
    ("quality.png", {"mode": "normal", "font_scale": "large"}, "quality"),
]

def main() -> int:
    try:
        from PIL import ImageGrab
    except ImportError:
        print("需要 Pillow 先影到截圖：pip install pillow"); return 1
    OUT.mkdir(parents=True, exist_ok=True)
    for shot in SHOTS:
        name, cfg = shot[0], shot[1]
        open_win = shot[2] if len(shot) > 2 else ""
        with tempfile.TemporaryDirectory() as home:
            cfg_dir = Path(home) / ".disc2video"; cfg_dir.mkdir()
            full_cfg = {"onboarded": True, **cfg}
            (cfg_dir / "config.json").write_text(json.dumps(full_cfg), encoding="utf-8")
            env = dict(os.environ, HOME=home, DISC2VIDEO_OPEN=open_win)
            if open_win == "quality":
                sample = Path(home) / "sample.mp4"
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                                "-i", "testsrc=size=640x360:rate=50:duration=2",
                                "-f", "lavfi", "-i", "sine=duration=2",
                                "-c:v", "libx264", "-c:a", "aac", str(sample)],
                               check=False)
                env["DISC2VIDEO_QUALITY_FILE"] = str(sample)
            proc = subprocess.Popen([sys.executable, str(ROOT / "disc_to_video.py")],
                                    env=env, cwd=ROOT)
            try:
                time.sleep(3.5)
                img = ImageGrab.grab()
                img.save(OUT / name)
                print(f"✓ {name} {img.size[0]}x{img.size[1]}")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
    return 0

if __name__ == "__main__":
    sys.exit(main())
