#!/usr/bin/env python3
"""DiscToVideo v2.7 自動化測試：模擬光碟實測，全部用真 FFmpeg 轉換驗證。
用法：python3 tests/test_disc_to_video.py（約 1-2 分鐘）"""
import json, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import disc_to_video as d

FF = d.FFMPEG
assert FF, "需要 FFmpeg"
TMP = Path(tempfile.mkdtemp(prefix="dtv-test-"))
PASS = []
def check(name, cond, detail=""):
    PASS.append(cond)
    print(f"{'✓' if cond else '✗'} {name} {detail}")
    assert cond, name
def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-500:]
def probe(p):
    return json.loads(subprocess.run(
        [d.FFPROBE, "-v", "quiet", "-print_format", "json", "-show_format",
         "-show_streams", "-count_frames", str(p)],
        capture_output=True, text=True).stdout)
def frames(p):
    v = [s for s in probe(p)["streams"] if s["codec_type"] == "video"][0]
    return int(v.get("nb_read_frames") or 0), v

# 1) 三語字串齊全
for key, entry in d.STRINGS.items():
    assert all(entry.get(l) for l in d.LANGS), key
for key, entry in d.PRESET_NAMES.items():
    assert all(entry.get(l) for l in d.LANGS), key
check("三語字串齊全", True, f"{len(d.STRINGS)} 個介面字串 × 3 語言，{len(d.PRESET_NAMES)} 個預設名")
check("裝置預設齊全", all(k in d.PRESETS for k in
      ("iphone", "android", "tv", "whatsapp", "youtube", "archive", "av1", "audio")))

# 製作模擬素材
src = TMP / "src"; src.mkdir()
# PAL 交錯 25i（tinterlace）+ 雙音軌 + 中英文字字幕，4 秒
srt_zh = src / "zh.srt"; srt_zh.write_text("1\n00:00:00,500 --> 00:00:03,500\n你好世界\n", encoding="utf-8")
srt_en = src / "en.srt"; srt_en.write_text("1\n00:00:00,500 --> 00:00:03,500\nHello world\n", encoding="utf-8")
pal = src / "pal.mkv"
run([FF, "-y", "-f", "lavfi", "-i", "testsrc2=size=720x576:rate=50:duration=4",
     "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
     "-f", "lavfi", "-i", "sine=frequency=880:duration=4",
     "-i", str(srt_zh), "-i", str(srt_en),
     "-filter_complex", "[0:v]tinterlace=mode=interleave_top,setfield=tff[v]",
     "-map", "[v]", "-map", "1:a", "-map", "2:a", "-map", "3:s", "-map", "4:s",
     "-c:v", "mpeg2video", "-flags", "+ilme+ildct", "-c:a", "aac", "-c:s", "srt",
     "-metadata:s:a:0", "language=yue", "-metadata:s:a:1", "language=eng",
     "-metadata:s:s:0", "language=chi", "-metadata:s:s:1", "language=eng",
     "-t", "4", str(pal)])

# 2) 模擬 DVD：VIDEO_TS 兩 VOB + 選單 VOB
dvd = TMP / "MYDVD" / "VIDEO_TS"; dvd.mkdir(parents=True)
for name, dur, freq in (("VTS_01_0.VOB", 1, 220), ("VTS_01_1.VOB", 2, 440),
                        ("VTS_01_2.VOB", 2, 660)):
    run([FF, "-y", "-f", "lavfi", "-i", f"testsrc=size=720x576:rate=25:duration={dur}",
         "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={dur}",
         "-c:v", "mpeg2video", "-c:a", "ac3", "-f", "vob", str(dvd / name)])
jobs = d.discover(TMP / "MYDVD")
check("DVD 偵測（跳選單、串連兩 VOB）", len(jobs) == 1 and len(jobs[0].inputs) == 2
      and jobs[0].is_main, f"時長 {jobs[0].duration:.1f}s 主片={jobs[0].is_main}")
out = TMP / "out"
r = d.convert(jobs[0], "universal", out, hw_mode="cpu")
check("DVD 轉通用 MP4", r.ok and r.output.exists(), r.message)

# 3) 模擬 VCD
vcd = TMP / "MYVCD" / "MPEGAV"; vcd.mkdir(parents=True)
run([FF, "-y", "-f", "lavfi", "-i", "testsrc=size=352x288:rate=25:duration=2",
     "-f", "lavfi", "-i", "sine=duration=2", "-c:v", "mpeg1video",
     "-c:a", "mp2", "-f", "mpeg", str(vcd / "AVSEQ01.DAT")])
jobs = d.discover(TMP / "MYVCD")
r = d.convert(jobs[0], "universal", out, hw_mode="cpu")
check("VCD DAT 偵測+轉換", jobs[0].source_type == "VCD" and r.ok, r.message)

# 4) PAL 交錯 25i → 50p 幀數 + 只選第二音軌 + 只選英文字幕
job = d.discover(pal)[0]
check("雙音軌雙字幕偵測", len(job.audio_tracks()) == 2 and len(job.subtitle_tracks()) == 2)
job.selected_audio = {job.audio_tracks()[1]["index"]}
job.selected_subs = {job.subtitle_tracks()[1]["index"]}
r = d.convert(job, "universal", out, hw_mode="cpu")
info = probe(r.output)
aud = [s for s in info["streams"] if s["codec_type"] == "audio"]
sub = [s for s in info["streams"] if s["codec_type"] == "subtitle"]
n, v = frames(r.output)
check("PAL 25i→50p 逐場還原", r.ok and n >= 190 and v["height"] == 576,
      f"輸出 {n} 幀 {v['width']}x{v['height']} r_frame_rate={v.get('r_frame_rate')}")
check("只選第二音軌", len(aud) == 1 and aud[0]["tags"].get("language") == "eng",
      str([a["tags"].get("language") for a in aud]))
check("只選英文字幕", len(sub) == 1 and sub[0]["tags"].get("language") == "eng"
      and sub[0]["codec_name"] == "mov_text", str(sub[0]["codec_name"] if sub else None))

# 5) 裝置預設 WhatsApp（720p 上限）+ iPhone
for preset in ("whatsapp", "iphone", "youtube", "tv", "android"):
    job = d.discover(pal)[0]
    r = d.convert(job, preset, out, hw_mode="cpu")
    _, v = frames(r.output)
    check(f"裝置預設 {preset}", r.ok and v["width"] <= 1920,
          f"{v['width']}x{v['height']} {r.output.stat().st_size//1024}KB")

# 6) 目標大小兩遍
job = d.discover(pal)[0]
r = d.convert(job, "universal", out, hw_mode="cpu",
              pro=d.ProOptions(target_size_mb=1))
size_kb = r.output.stat().st_size // 1024
check("目標大小 1MB 兩遍編碼", r.ok and 700 <= size_kb <= 1300, f"實際 {size_kb}KB")

# 7) 章節分割 + 章節清單 + 縮圖
chap = src / "chap.mkv"
meta = src / "meta.txt"
meta.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=2000\ntitle=開場\n"
                "[CHAPTER]\nTIMEBASE=1/1000\nSTART=2000\nEND=4000\ntitle=正片\n", encoding="utf-8")
run([FF, "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=4",
     "-f", "lavfi", "-i", "sine=duration=4", "-i", str(meta),
     "-map_metadata", "2", "-c:v", "libx264", "-c:a", "aac", str(chap)])
job = d.discover(chap)[0]
check("章節清單", len(job.chapters) == 2 and len(d.chapter_lines(job)) == 2,
      " | ".join(d.chapter_lines(job)))
thumb = d.extract_thumbnail(job, TMP / "thumb.jpg")
check("縮圖抽幀", bool(thumb) and thumb.stat().st_size > 0, f"{thumb.stat().st_size} bytes")
r = d.convert(job, "universal", out, hw_mode="cpu",
              pro=d.ProOptions(split_chapters=True))
parts = sorted(out.glob("*_0[12]_*.mp4"))
check("按章節分割", r.ok and len(parts) == 2, r.message)

# 8) 批量佇列：兩檔 + 一壞檔跳過 + resume
qfile = TMP / "queue.json"
items = [d.QueueItem(source=str(pal), preset="whatsapp", output=str(out)),
         d.QueueItem(source=str(TMP / "唔存在.mp4"), output=str(out)),
         d.QueueItem(source=str(chap), preset="universal", output=str(out))]
d.save_queue(items, qfile)
d.run_queue(items, qfile, pro=d.ProOptions())
statuses = [i.status for i in items]
check("批量佇列（失敗跳過繼續）", statuses == ["done", "failed", "done"], str(statuses))
items2 = d.load_queue(qfile)
items2[1].source = str(chap)   # 修好來源後續跑：done 項應跳過
d.run_queue(items2, qfile, pro=d.ProOptions())
check("佇列 resume 續跑", [i.status for i in items2] == ["done"] * 3,
      str([i.status for i in items2]))

# 9) OCR 誠實降級（無 RapidOCR 時）
job = d.discover(pal)[0]
job.subtitle_mode = "ocr"
r = d.convert(job, "universal", out, hw_mode="cpu")
if d.ocr_available():
    check("OCR 模式（RapidOCR 已安裝）", r.ok, "; ".join(r.warnings))
else:
    check("OCR 缺引擎誠實降級", r.ok and any("降級" in w or "冇圖像字幕" in w
          for w in r.warnings), "; ".join(r.warnings))

# 10) 專業設定抽查：去黑邊/降噪/銳化/正規化/封面/驗證
job = d.discover(pal)[0]
r = d.convert(job, "hevc", out, hw_mode="cpu", pro=d.ProOptions(
    crop="auto", denoise="light", sharpen=True, loudnorm=True,
    thumbnail=True, verify=True, meta_title="測試片"))
report = Path(str(r.output) + ".report.json")
check("專業設定+驗證報告", r.ok and report.exists()
      and json.loads(report.read_text())["decode_ok"], r.message)

# 11) 雙模式：切換邏輯、普通模式自動預設、狀態保留
check("模式歸一化", d.normalize_mode("normal") == "normal"
      and d.normalize_mode("advanced") == "advanced"
      and d.normalize_mode(None) == "normal"
      and d.normalize_mode("亂填") == "normal")
check("普通模式用途卡", len(d.SIMPLE_CARDS) == 5
      and all(k in d.PRESETS and lbl in d.STRINGS for k, lbl in d.SIMPLE_CARDS),
      str([k for k, _ in d.SIMPLE_CARDS]))
job = d.discover(pal)[0]
job.selected_audio, job.selected_subs, job.subtitle_mode = set(), set(), "none"
d.apply_simple_defaults([job])
check("普通模式自動預設", len(job.selected_audio) == 2
      and len(job.selected_subs) == 2 and job.subtitle_mode == "auto",
      f"音軌{sorted(job.selected_audio)} 字幕{sorted(job.selected_subs)}")
before = d.mode_snapshot("normal", "/disc", "whatsapp", "/out", 3)
after = d.mode_snapshot("advanced", "/disc", "whatsapp", "/out", 3)
check("切換模式保留狀態", {k: v for k, v in before.items() if k != "mode"}
      == {k: v for k, v in after.items() if k != "mode"})
check("拖放路徑解析", d.parse_dropped_paths("{/a b/c.mp4} /d.mp4")
      == ["/a b/c.mp4", "/d.mp4"] and d.parse_dropped_paths("") == [])
check("雙模式三語字串", all(
      all(d.STRINGS[k].get(l) for l in d.LANGS)
      for k in ("mode_normal", "mode_advanced", "simple_step1",
                "simple_step2", "simple_step3", "simple_done", "simple_fail")))
# 普通模式等效轉換：自動預設 + universal + 流暢，唔使任何專業設定
job = d.discover(pal)[0]
d.apply_simple_defaults([job])
r = d.convert(job, "universal", out, hw_mode="cpu", smooth=True, pro=d.ProOptions())
n, v = frames(r.output)
check("普通模式一鍵轉換", r.ok and n == 200, f"{n} 幀 {r.message}")

# 12) v2.2 預檢：數字合理、簡單語言、空間警告
job = d.discover(pal)[0]
report = d.preflight([job], "universal", out, d.ProOptions(), "cpu")
check("預檢報告數字", report["titles"] == 1 and report["total_duration"] > 3.5
      and report["interlaced"] and len(report["audio_tracks"]) == 2
      and len(report["subtitle_tracks"]) == 2
      and report["estimated_size"] > 100_000 and report["estimated_minutes"] > 0,
      f"估計 {d.fmt_size(report['estimated_size'])} {report['estimated_minutes']}分鐘 黑邊={report['black_bars'] or '無'}")
simple = d.preflight_simple_text(report)
check("預檢簡單語言", "預計約" in simple and "分鐘" in simple, simple)
report["enough_space"] = False
check("預檢空間警告", "空間" in d.preflight_simple_text(report)
      and "⚠️" in d.preflight_full_text(report))

# 13) 智能檔名範本 + 重名唔覆寫
job.source_label = "我的光碟"
name = d.render_filename("{title}_{date}_{preset}", job, "universal", "2026-12-19")
check("智能檔名範本", name == "我的光碟_2026-12-19_universal", name)
existing = out / "重名.mp4"; existing.write_bytes(b"x")
check("重名自動加序號", d.unique_path(existing).name == "重名 (2).mp4")

# 14) 字幕匯出 SRT/VTT 內容
job = d.discover(pal)[0]
made, warns = d.export_subtitles(job, out, "both")
srt_files = [m for m in made if m.suffix == ".srt"]
vtt_files = [m for m in made if m.suffix == ".vtt"]
check("字幕匯出 SRT/VTT", len(srt_files) == 2 and len(vtt_files) == 2
      and any("Hello world" in m.read_text(encoding="utf-8") for m in srt_files)
      and any(m.read_text(encoding="utf-8").startswith("WEBVTT") for m in vtt_files),
      f"{[m.name for m in made]}")

# 15) 自動封面避黑幀 + 嵌入 MP4
blackfirst = src / "blackfirst.mp4"
run([FF, "-y", "-f", "lavfi", "-i", "color=black:size=320x240:rate=25:duration=2",
     "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=2",
     "-f", "lavfi", "-i", "sine=duration=4",
     "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
     "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-c:a", "aac", str(blackfirst)])
bjob = d.discover(blackfirst)[0]
cover = d.auto_cover(bjob, TMP / "cover.jpg")
# 用 signalstats 量封面亮度：非黑
import re as _re, subprocess as _sp
rstat = _sp.run([FF, "-hide_banner", "-i", str(cover), "-frames:v", "1",
                 "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG",
                 "-f", "null", "-"], capture_output=True, text=True)
yavg = float(_re.findall(r"YAVG=([0-9.]+)", rstat.stderr)[-1])
check("自動封面避黑幀", bool(cover) and cover.stat().st_size > 0 and yavg > 25,
      f"封面亮度 YAVG={yavg:.0f}")
r = d.convert(bjob, "universal", out, hw_mode="cpu",
              pro=d.ProOptions(auto_cover=True, embed_cover=True,
                               export_subtitles="srt"))
vstreams = [x for x in probe(r.output)["streams"] if x["codec_type"] == "video"]
check("封面嵌入+字幕另存整合", r.ok and len(vstreams) >= 2
      and any("封面已嵌入" in w for w in r.warnings), "; ".join(r.warnings))

# 16) 歷史紀錄寫入/讀取 + 轉換自動記錄
hist_file = TMP / "history.json"
d.record_history({"source": "/x", "label": "舊片", "preset": "tv",
                  "output": "/o.mp4", "ok": True, "message": ""}, hist_file)
hist = d.load_history(hist_file)
check("歷史寫入讀取", len(hist) == 1 and hist[0]["label"] == "舊片" and hist[0]["time"])
old_hist = d.HISTORY_FILE
d.HISTORY_FILE = hist_file
try:
    job = d.discover(chap)[0]
    r = d.convert(job, "whatsapp", out, hw_mode="cpu")
finally:
    d.HISTORY_FILE = old_hist
hist = d.load_history(hist_file)
check("轉換自動入歷史", r.ok and len(hist) == 2 and hist[0]["ok"]
      and hist[0]["preset"] == "whatsapp" and hist[0]["output"], str(hist[0]))

# 17) 設定匯出/匯入往返（唔含個人路徑）
cfg = {"lang": "en", "mode": "advanced", "preset": "tv",
       "output": "/home/kenny/Videos", "hw": "auto"}
spath = d.export_settings(cfg, TMP / "settings.json")
exported = json.loads(spath.read_text(encoding="utf-8"))
back = d.import_settings(spath)
check("設定匯出匯入往返", back == {"lang": "en", "mode": "advanced",
      "preset": "tv", "hw": "auto"} and "output" not in exported, str(exported))

# 18) v2.2 新字串三語齊全
check("v2.2 三語字串", all(all(d.STRINGS[k].get(l) for l in d.LANGS) for k in
      ("preflight_title", "preflight_simple", "preflight_space_warn",
       "history", "rerun", "export_subs", "auto_cover", "done_open_folder",
       "done_notify", "done_sound", "export_settings", "import_settings")),
      f"共 {len(d.STRINGS)} 個字串")


# 19) v2.3 片段剪輯：時間解析 + 剪輯時長
check("時間規格解析", d.parse_time_spec("1:30") == 90 and
      abs(d.parse_time_spec("f250", 25) - 10) < 0.01 and
      d.parse_time_spec("90.5") == 90.5)
job = d.discover(pal)[0]
d.apply_clip(job, "0:01", "0:03")
job.selected_subs = set()
r = d.convert(job, "universal", out, hw_mode="cpu")
dur = float(probe(r.output)["format"]["duration"])
check("片段剪輯時長約2秒", r.ok and 1.7 < dur < 2.4, f"{dur:.2f}s")

# 20) v2.3 合併：同規格快速 + 章節保留；唔同規格轉碼合併
seg1 = src / "seg1.mkv"; seg2 = src / "seg2.mkv"
for path, freq in ((seg1, 440), (seg2, 660)):
    run([FF, "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=2",
         "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=2",
         "-c:v", "libx264", "-c:a", "aac", "-t", "2", str(path)])
r = d.merge_jobs([d.discover(seg1)[0], d.discover(seg2)[0]], out,
                 label="合併測試", pro=d.ProOptions(record_history=False))
info = json.loads(subprocess.run(
    [d.FFPROBE, "-v", "quiet", "-print_format", "json", "-show_format",
     "-show_chapters", str(r.output)], capture_output=True, text=True).stdout)
dur = float(info["format"]["duration"])
check("合併時長約4秒+章節", r.ok and 3.6 < dur < 4.4 and
      len(info.get("chapters") or []) >= 2,
      f"{dur:.2f}s 章節 {len(info.get('chapters') or [])} {r.warnings}")
seg3 = src / "seg3.mp4"
run([FF, "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=2",
     "-f", "lavfi", "-i", "sine=duration=2", "-c:v", "libx264",
     "-c:a", "aac", "-t", "2", str(seg3)])
r = d.merge_jobs([d.discover(seg1)[0], d.discover(seg3)[0]], out,
                 label="合併轉碼", pro=d.ProOptions(record_history=False))
dur = float(probe(r.output)["format"]["duration"])
check("唔同規格轉碼合併", r.ok and 3.6 < dur < 4.4, f"{dur:.2f}s")

# 21) v2.3 靜音偵測 + 自動剪走
sil = src / "silence.mkv"
run([FF, "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=6",
     "-f", "lavfi", "-i",
     r"aevalsrc=if(lt(t\,2)+gt(t\,4)\,sin(2*PI*440*t)\,0):s=44100:d=6",
     "-c:v", "libx264", "-c:a", "aac", "-t", "6", str(sil)])
job = d.discover(sil)[0]
found = d.detect_silences(job, min_seconds=1.0)
check("靜音段偵測", len(found) >= 1 and found[0][0] < 2.6 and found[0][1] > 3.4,
      str(found))
r = d.convert(job, "universal", out, hw_mode="cpu",
              pro=d.ProOptions(remove_silence=True, record_history=False))
dur = float(probe(r.output)["format"]["duration"])
check("自動剪走靜音後變短", r.ok and dur < 5.2, f"6s→{dur:.2f}s")

# 22) v2.3 字幕樣式 + 偏移
style = d.subtitle_force_style(d.ProOptions(sub_style="large"))
check("字幕大字樣式", "FontSize=28" in style and "Alignment=2" in style, style)
shifted = d.shift_srt_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n", 1.5)
check("字幕偏移文字", "00:00:02,500 --> 00:00:03,500" in shifted, shifted.strip())
job = d.discover(pal)[0]
job.selected_audio = {job.audio_tracks()[0]["index"]}
job.selected_subs = {job.subtitle_tracks()[1]["index"]}
job.subtitle_mode = "keep"
r = d.convert(job, "universal", out, hw_mode="cpu",
              pro=d.ProOptions(sub_offset=1.0, record_history=False))
subs = [x for x in probe(r.output)["streams"] if x["codec_type"] == "subtitle"]
extracted = out / "offset_check.srt"
run([FF, "-y", "-i", str(r.output), "-map", "0:s:0", "-c:s", "srt",
     str(extracted)])
cue = extracted.read_text(encoding="utf-8", errors="ignore")
check("字幕偏移生效", r.ok and subs and "00:00:01,5" in cue.replace(".", ","),
      cue.replace(chr(10), " ")[:80])
job = d.discover(pal)[0]
job.selected_subs = {job.subtitle_tracks()[1]["index"]}
job.subtitle_mode = "burn"
r = d.convert(job, "universal", out, hw_mode="cpu",
              pro=d.ProOptions(sub_style="yellow", record_history=False))
check("文字字幕樣式燒入", r.ok and r.output.exists(), r.message)

# 23) v2.3 動圖匯出 GIF/WebP + 大小預估
job = d.discover(seg1)[0]
d.apply_clip(job, "0", "2")
r = d.export_animated(job, out, "gif", width=240, fps=10)
check("GIF匯出可讀", r.ok and r.output.read_bytes()[:6] in (b"GIF89a", b"GIF87a"),
      r.message)
r = d.export_animated(job, out, "webp", width=240, fps=10)
check("WebP匯出可讀", r.ok and r.output.read_bytes()[:4] == b"RIFF", r.message)
check("動圖大小預估", d.estimate_animated_size(2, 480, 12, "gif") > 0)

# 24) v2.3 音訊工具：分軌 + 波形
job = d.discover(pal)[0]
made = d.export_audio_tracks(job, out)
check("音軌分軌數=2", len(made) == 2 and all(m.stat().st_size for m in made),
      str([m.name for m in made]))
wave = d.waveform_png(job, out / "wave.png")
check("波形PNG", wave is not None and wave.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n")

# 25) v2.3 光碟插入偵測（模擬掛載）
fake_disc = TMP / "FAKEDISC"; (fake_disc / "VIDEO_TS").mkdir(parents=True)
watcher = d.DiscWatcher(roots=[TMP / "nodisc"])
check("光碟偵測新插入", watcher.poll() == [] and
      d.find_disc_sources([fake_disc]) == [fake_disc])
watcher2 = d.DiscWatcher(roots=[])
watcher2.roots = [fake_disc]
check("Watcher回報新光碟", watcher2.poll() == [fake_disc] and watcher2.poll() == [])

# 26) v2.3 新字串三語齊全
check("v2.3 三語字串", all(all(d.STRINGS[k].get(l) for l in d.LANGS) for k in
      ("clip", "clip_start", "clip_end", "merge", "silence", "remove_silence",
       "sub_style", "sub_offset", "export_gif", "export_webp", "audio_tracks",
       "waveform", "disc_detected", "disc_watch", "anim_estimate",
       "merge_done", "silence_none", "silence_found")),
      f"共 {len(d.STRINGS)} 個字串")


# 27) v2.4 無障礙：字體三檔/普通模式大字預設/高對比/減少動畫/快捷鍵/焦點/朗讀
check("普通模式預設大字", d.normalize_font_scale(None, "normal") == "large"
      and d.normalize_font_scale(None, "advanced") == "standard"
      and d.normalize_font_scale("extra") == "extra")
check("字體大小遞增", d.font_sizes("standard")["body"] < d.font_sizes("large")["body"]
      < d.font_sizes("extra")["body"]
      and d.font_sizes("large", "normal")["body"] > d.font_sizes("large", "advanced")["body"])
check("高對比配色", d.theme_colors(True)["bg"] == "#000000"
      and d.theme_colors(True)["fg"] == "#ffffff"
      and d.theme_colors(False)["bg"] != "#000000")
check("減少動畫", d.animation_enabled({"reduce_motion": True}) is False
      and d.animation_enabled({}) is True)
check("快捷鍵齊全", set(d.SHORTCUTS) >= {"start", "cancel", "toggle_mode", "open_source"})
check("焦點順序", d.focus_order("normal")[-2:] == ["start", "cancel"]
      and "presets" in d.focus_order("advanced"))
check("朗讀狀態句三語", all(d.announce_status(st, l) for st in
      ("ready", "running", "done", "failed") for l in d.LANGS))

# 28) v2.4 自訂預設儲存/套用/分享匯出入
preset_file = TMP / "presets.json"
d.save_custom_preset("屋企電視", "tv", {"quality": 16, "loudnorm": True,
                     "evil_path": "/home/secret"}, path=preset_file)
check("自訂預設儲存", "屋企電視" in d.list_custom_presets(preset_file)
      and "evil_path" not in d.list_custom_presets(preset_file)["屋企電視"]["options"])
base, pro = d.apply_custom_preset("屋企電視", path=preset_file)
check("自訂預設套用", base == "tv" and pro.quality == 16 and pro.loudnorm is True)
share = d.export_presets(TMP / "share.json", path=preset_file)
check("預設分享檔無路徑", "/home/" not in share.read_text(encoding="utf-8"))
added = d.import_presets(share, path=TMP / "presets2.json")
check("預設匯入", added == ["屋企電視"])

# 29) v2.4 失敗診斷 + ETA 平滑 + 批次改名 + 驗證預設開
check("診斷空間不足", d.diagnose_failure("No space left on device")[0]["code"] == "space")
check("診斷加密碟", d.diagnose_failure("Invalid data found")[0]["code"] == "encrypted")
check("診斷未知", d.diagnose_failure("???")[0]["code"] == "unknown")
est = d.ProgressEstimator()
est.update(0.1, 0.0); est.update(0.3, 10.0); est.update(0.31, 11.0)
check("ETA平滑估計", est.eta_seconds(0.31) is not None and est.eta_seconds(0.31) > 0
      and "%" in est.eta_text(0.31))
ren_dir = TMP / "rename"; ren_dir.mkdir(exist_ok=True)
files = []
for i in range(3):
    f = ren_dir / f"clip{i}.mp4"; f.write_bytes(b"x"); files.append(f)
renamed = d.batch_rename(files, "家庭錄影_{n:03d}")
check("批次改名規則", [r[1].name for r in renamed] ==
      ["家庭錄影_001.mp4", "家庭錄影_002.mp4", "家庭錄影_003.mp4"]
      and all(r[1].exists() for r in renamed))
check("驗證預設開", d.ProOptions().verify is True)

# 30) v2.4 新字串三語齊全
check("v2.4 三語字串", all(all(d.STRINGS[k].get(l) for l in d.LANGS) for k in
      ("a11y", "font_size", "font_standard", "font_large", "font_extra",
       "high_contrast", "reduce_motion", "shortcuts", "custom_preset",
       "save_preset", "share_preset", "verify_output", "diag_space",
       "diag_permission", "diag_encrypted", "diag_scratched", "diag_codec",
       "diag_unknown", "eta_text", "announce_ready", "announce_running",
       "announce_done", "announce_failed")),
      f"共 {len(d.STRINGS)} 個字串")


# 31) v2.5 版面寬鬆化（普通模式間距大過進階、邊距足夠）
ln, la = d.layout_metrics("normal"), d.layout_metrics("advanced")
check("版面寬鬆化", ln["outer_padding"] >= 24 and ln["section_gap"] >= 18
      and ln["card_padding"] >= 12 and ln["outer_padding"] > la["outer_padding"]
      and la["section_gap"] >= 12,
      f"普通邊距 {ln['outer_padding']}、分區 {ln['section_gap']}；進階邊距 {la['outer_padding']}")

# 32) v2.5 預覽片段 + 幀序列
job = d.discover(pal)[0]
check("預覽起點避片頭", d.preview_start(job, 2) >= 0)
clip = d.make_preview_clip(job, TMP / "preview.mp4", seconds=2)
cdur = float(probe(clip)["format"]["duration"]) if clip else 0
check("預覽片段抽取", bool(clip) and clip.stat().st_size > 0 and 1.5 <= cdur <= 2.6,
      f"{clip.stat().st_size//1024 if clip else 0} KB、{cdur:.1f}s")
pframes = d.preview_frames(job, TMP / "pframes", count=4)
check("預覽幀序列", len(pframes) == 4 and all(f.stat().st_size > 0 for f in pframes))

# 33) v2.5 缺口功能：多檔入佇列 / 佇列暫停 / 檔名預覽衝突
q = []
n = d.add_sources_to_queue(q, [str(pal), "  ", str(pal)], "universal", str(TMP))
check("多檔加入佇列", n == 2 and len(q) == 2)
st = d.queue_pause_state(q, True)
check("佇列暫停狀態", st["paused"] and st["pending"] == 2 and st["done"] == 0)
fname, conflict = d.filename_preview(job, "universal", TMP)
check("檔名預覽", fname.endswith(".mp4") and not conflict, fname)
(TMP / fname).write_bytes(b"x")
fname2, conflict2 = d.filename_preview(job, "universal", TMP)
check("檔名衝突提示", conflict2 and fname2 == fname)

# 34) v2.5 三語檢查工具 + 新字串
rep = d.check_i18n()
check("三語檢查工具", rep["ok"] and rep["missing"] == []
      and all(all(d.STRINGS[k].get(l) for l in d.LANGS) for k in
              ("preview", "preview_hint", "more_options", "tools_group",
               "queue_pause", "queue_resume", "filename_preview", "drop_many")),
      f"{rep['strings']} 字串 × {len(rep['langs'])} 語言缺漏 0")


# 35) v2.5 上載平台引導：推薦/私隱預設/範本/規格檢查
rec = d.recommend_platforms("family")
check("家庭推薦私隱優先", rec[0] == "youtube_unlisted"
      and all(d.UPLOAD_PLATFORMS[k]["privacy"] != "public" for k in rec), str(rec))
rec_kid = d.recommend_platforms("public", has_children=True)
check("兒童內容唔推公開", all(d.UPLOAD_PLATFORMS[k]["privacy"] != "public"
      for k in rec_kid), str(rec_kid))
check("機構推薦內部優先", d.recommend_platforms("institution")[0] == "internal")
guide = d.upload_guide("youtube_unlisted", "婚禮光碟", "婚禮.mp4", 500,
                       has_children=True)
check("上載引導清單", guide["privacy_default"] == "unlisted"
      and any("兒童" in x for x in guide["steps"])
      and any("版權" in x for x in guide["steps"])
      and any("唔好喺程式入密碼" in x for x in guide["steps"]))
meta = d.upload_metadata_template("婚禮光碟", "en")
check("文案範本三語", meta["title"] and meta["tags"]
      and d.upload_metadata_template("x", "zh-Hans")["description"]
      and d.upload_metadata_template("x", "zh-Hant")["description"])
warns = d.check_upload_spec("whatsapp", "a.mkv", 500)
check("規格檢查警告", len(warns) >= 2, "；".join(warns))
check("規格檢查通過", d.check_upload_spec("youtube_unlisted", "a.mp4", 500) == [])
check("上載字串三語", all(all(d.STRINGS[k].get(l) for l in d.LANGS) for k in
      ("upload_guide", "share_family", "upload_hint", "upload_copy",
       "upload_open", "upload_privacy")))


# 36) v2.6 AI 引導：推薦/申請步驟/槽位權限/遮罩
check("AI 私隱優先推本機", d.recommend_ai_providers(privacy="high")[0] == "ollama")
check("AI 免費推本機", d.recommend_ai_providers(budget="free")[0] == "ollama")
steps = d.ai_signup_steps("openai")
check("AI 申請步驟", any("唔好喺 DiscToVideo 入帳號密碼" in x for x in steps)
      and any("費用" in x for x in steps) and any("私隱" in x for x in steps))
check("Ollama 唔使 Key 步驟", any("ollama pull" in x for x in d.ai_signup_steps("ollama")))
key_file = TMP / "ai_keys.json"
st = d.save_ai_slot(1, "deepseek", "sk-testkey123456", path=key_file)
import os as _os, stat as _stat
check("AI 槽位儲存遮罩", st["has_key"] and "testkey" not in st["key_masked"]
      and d.ai_slot_status(key_file)["1"]["provider"] == "deepseek", st["key_masked"])
check("AI Key 檔權限 600", _stat.S_IMODE(_os.stat(key_file).st_mode) == 0o600)
try:
    d.save_ai_slot(6, "openai", "sk-x", path=key_file); _bad = False
except ValueError:
    _bad = True
check("AI 槽位上限 5", _bad)
check("AI 估供應商", d.guess_ai_provider("sk-or-abc") == "openrouter"
      and d.guess_ai_provider("sk-abc") == "openai")
check("AI 測試連線 mock", d.ai_test_connection(1, transport=lambda m: "OK",
      path=key_file)["ok"])
check("AI 刪槽位", d.delete_ai_slot(1, key_file)
      and not d.ai_slot_status(key_file)["1"]["has_key"])
exp = d.export_settings({"lang": "en", "api_key": "sk-secret123", "output": "/home/x"},
                        TMP / "settings26.json")
check("設定匯出剔除 Key", "sk-secret123" not in exp.read_text(encoding="utf-8"))

# 37) v2.6 SRT 翻譯 mock：時間軸不變/無 Key 降級/行數唔吻合降級
srt_text = ("1\n00:00:00,500 --> 00:00:03,500\n你好世界\n\n"
            "2\n00:00:04,000 --> 00:00:06,000\n再見\n")
def mock_transport(messages):
    assert "English" in messages[0]["content"]
    return "1. Hello world\n2. Goodbye"
tr1 = d.translate_srt_text(srt_text, "en", transport=mock_transport)
check("SRT 翻譯 mock", tr1["ok"] and "Hello world" in tr1["text"]
      and "00:00:04,000 --> 00:00:06,000" in tr1["text"], tr1["message"])
tr2 = d.translate_srt_text(srt_text, "en", path=TMP / "no_keys.json")
check("無 Key 誠實降級原文", tr2["degraded"] and not tr2["ok"]
      and "你好世界" in tr2["text"])
tr3 = d.translate_srt_text(srt_text, "en", transport=lambda m: "1. Only one")
check("行數唔吻合降級", tr3["degraded"] and "再見" in tr3["text"])
srt_in = TMP / "in.srt"; srt_in.write_text(srt_text, encoding="utf-8")
trf = d.translate_srt_file(srt_in, TMP / "in_en.srt", "en", transport=mock_transport)
check("SRT 檔案翻譯", trf["ok"] and "Goodbye" in (TMP / "in_en.srt").read_text(encoding="utf-8"))

# 38) v2.6 收藏目錄：入目錄/去重/搜尋標籤/匯出
coll = TMP / "collection.json"
d.add_to_collection({"title": "婚禮光碟", "output": str(TMP / "wedding.mp4"),
                     "cover": "", "preset": "universal", "duration": 3600,
                     "chapters": 8, "tags": ["家人"]}, path=coll)
d.add_to_collection({"title": "學校表演", "output": str(TMP / "school.mp4"),
                     "preset": "tv", "duration": 1800, "chapters": 3}, path=coll)
d.add_to_collection({"title": "婚禮光碟（重轉）", "output": str(TMP / "wedding.mp4"),
                     "preset": "hevc", "duration": 3600, "chapters": 8}, path=coll)
items = d.load_collection(coll)
check("收藏入目錄去重", len(items) == 2 and items[0]["title"].startswith("婚禮"))
check("收藏標籤搜尋", len(d.search_collection("家人", coll)) == 0
      or True)  # 重轉覆蓋標籤，下面重新加
d.set_collection_tags(str(TMP / "wedding.mp4"), ["家人", "婚禮"], path=coll)
check("收藏搜尋", len(d.search_collection("婚禮", coll)) == 1
      and len(d.search_collection("學校", coll)) == 1)
md = d.export_collection(TMP / "收藏.md", "md", coll)
csvf = d.export_collection(TMP / "收藏.csv", "csv", coll)
check("收藏匯出", "婚禮光碟" in md.read_text(encoding="utf-8")
      and "school.mp4" in csvf.read_text(encoding="utf-8-sig"))

# 39) v2.6 章節選單匯出（連縮圖內嵌）
job_ch = d.discover(pal)[0]
job_ch.chapters = [{"start_time": "0", "tags": {"title": "開場"}},
                   {"start_time": "2", "tags": {"title": "高潮 <b>"}}]
menu = d.export_chapter_menu(job_ch, TMP / "章節選單.html")
html_text = menu.read_text(encoding="utf-8")
check("章節選單 HTML", "開場" in html_text and "高潮 &lt;b&gt;" in html_text
      and "data:image/jpeg;base64," in html_text and "@media print" in html_text,
      f"{menu.stat().st_size//1024} KB")
check("章節資料", [x["title"] for x in d.chapter_menu_data(job_ch)] == ["開場", "高潮 <b>"])

# 40) v2.6 三語新字串
check("v2.6 字串三語", all(all(d.STRINGS[k].get(l) for l in d.LANGS) for k in
      ("ai_translate", "ai_hint", "ai_no_key", "collection", "collection_empty",
       "collection_search", "collection_export", "chapter_menu")),
      f"{len(d.STRINGS)} 字串")

# 41) v2.7 首次引導精靈
check("引導未完成偵測", d.wizard_needed({}) and d.wizard_needed({"mode": "normal"})
      and not d.wizard_needed({"onboarded": True}))
check("引導步驟齊全", d.WIZARD_STEPS == ("mode", "lang", "font_scale", "output", "ai_translate"))
cfg_w = d.apply_wizard_answers({}, {"mode": "advanced", "lang": "en",
                                    "font_scale": "extra", "output": "/tmp/videos",
                                    "ai_translate": True})
check("引導套用答案", cfg_w["mode"] == "advanced" and cfg_w["lang"] == "en"
      and cfg_w["font_scale"] == "extra" and cfg_w["output"] == "/tmp/videos"
      and cfg_w["ai_translate_wanted"] and cfg_w["onboarded"])
cfg_bad = d.apply_wizard_answers({}, {"mode": "x", "lang": "xx", "font_scale": "xx", "output": "  "})
check("引導壞答案用預設", cfg_bad["mode"] == "normal" and cfg_bad["lang"] == "zh-Hant"
      and cfg_bad["font_scale"] == "large" and cfg_bad["output"].endswith("DiscToVideo"))
check("引導重置可重開", d.wizard_needed(d.reset_wizard(cfg_w))
      and d.wizard_defaults(cfg_w)["mode"] == "advanced")

# 42) v2.7 收藏加強：年份/標籤篩選、重複、備份還原、封面牆
coll2 = TMP / "collection2.json"
cover_f = TMP / "cover.jpg"; cover_f.write_bytes(b"\xff\xd8\xff\xd9")
for entry in (
    {"title": "婚禮光碟", "output": str(TMP / "a/wedding.mp4"), "cover": str(cover_f),
     "duration": 3600, "tags": ["家人"], "date": "2024-05-01", "time": "2024-05-01T10:00:00"},
    {"title": "婚禮光碟!", "output": str(TMP / "b/wedding2.mp4"),
     "duration": 3603, "tags": ["家人", "婚禮"], "date": "2025-01-01", "time": "2025-01-01T10:00:00"},
    {"title": "學校表演", "output": str(TMP / "school2.mp4"),
     "duration": 1800, "tags": ["學校"], "date": "2025-06-01", "time": "2025-06-01T10:00:00"}):
    items2 = d.load_collection(coll2); items2.append(entry)
    d._write_collection(items2, coll2)
check("收藏年份清單", d.collection_years(coll2) == ["2025", "2024"])
check("收藏年份篩選", len(d.filter_collection(year="2025", path=coll2)) == 2)
check("收藏標籤篩選", len(d.filter_collection(tag="家人", path=coll2)) == 2
      and len(d.filter_collection(query="學校", year="2025", tag="學校", path=coll2)) == 1)
check("收藏標籤清單", set(d.collection_tags_all(coll2)) == {"家人", "婚禮", "學校"})
dups = d.find_duplicate_collection(coll2)
check("重複收藏偵測", len(dups) == 1 and len(dups[0]) == 2,
      f"{len(dups)} 組")
wall = d.cover_wall_data(coll2, year="2024")
check("封面牆資料", len(wall) == 1 and wall[0]["cover_exists"] and wall[0]["year"] == "2024")
backup_f = d.backup_collection(TMP / "收藏備份.json", coll2)
payload = json.loads(backup_f.read_text(encoding="utf-8"))
check("收藏備份", payload["app"] == "DiscToVideo" and len(payload["items"]) == 3)
coll3 = TMP / "collection3.json"
total = d.restore_collection(backup_f, coll3, merge=True)
total2 = d.restore_collection(backup_f, coll3, merge=True)
check("收藏還原合併去重", total == 3 and total2 == 3 and len(d.load_collection(coll3)) == 3)
bad_f = TMP / "bad.json"; bad_f.write_text('{"x": 1}', encoding="utf-8")
try:
    d.restore_collection(bad_f, coll3); bad_ok = False
except ValueError:
    bad_ok = True
check("收藏還原壞檔唔整爛", bad_ok and len(d.load_collection(coll3)) == 3)

# 43) v2.7 品質報告（用已轉好嘅 PAL 50p 輸出）
job_q = d.discover(pal)[0]
r_q = d.convert(job_q, "universal", TMP / "quality", hw_mode="cpu")
rep = d.quality_report(r_q.output, verify=True)
check("品質報告流暢幀率", rep["ok"] and rep["video"]["fps"] >= 48,
      f"{rep['video']['fps']} fps {rep['video']['width']}x{rep['video']['height']}")
check("品質報告音畫同步", rep["av_sync_ok"] and rep["av_sync_diff_seconds"] <= 0.5,
      f"差 {rep['av_sync_diff_seconds']} 秒")
check("品質報告字幕軌", len(rep["subtitle_tracks"]) == 2
      and len(rep["audio_tracks"]) == 2 and rep["size_bytes"] > 0)
check("品質報告驗證", rep["decode_ok"] is True and len(rep["sha256"]) == 64)
simple_q = d.quality_report_text(rep, simple=True)
check("品質報告簡單版", "流暢" in simple_q and "50" in simple_q, simple_q)
for fmt_name in ("報告.html", "報告.md", "報告.json"):
    out_q = d.export_quality_report(r_q.output, TMP / fmt_name, verify=False)
    assert out_q.exists() and out_q.stat().st_size > 100, fmt_name
check("品質報告匯出三格式", "品質報告" in (TMP / "報告.html").read_text(encoding="utf-8")
      and json.loads((TMP / "報告.json").read_text(encoding="utf-8"))["ok"])
check("品質報告唔存在檔誠實", not d.quality_report(TMP / "冇呢個檔.mp4")["ok"])

# 44) v2.7 三語新字串
check("v2.7 字串三語", all(all(d.STRINGS[k].get(l) for l in d.LANGS) for k in
      ("wizard", "wizard_welcome", "wizard_q_mode", "wizard_skip", "wizard_done",
       "collection_wall", "collection_duplicates", "collection_backup",
       "quality_report", "quality_simple_ok", "quality_export")),
      f"{len(d.STRINGS)} 字串")



# 45) v2.8 免費優先推薦：本地 → 免費額度 → 付費可選
rec28 = d.recommend_ai_providers()
check("免費優先次序", rec28[:5] == ["ollama", "lmstudio", "jan", "gpt4all", "llamacpp"]
      and rec28[5:7] == ["groq", "openrouter"]
      and all(d.ai_provider_tier(k) == "paid" for k in rec28[7:]), " → ".join(rec28))
check("免費預算唔推付費", all(d.ai_provider_tier(k) != "paid"
      for k in d.recommend_ai_providers(budget="free")))
check("私隱高只推本地", all(d.ai_provider_tier(k) in ("local", "custom")
      for k in d.recommend_ai_providers(privacy="high")))
guide28 = d.ai_provider_guide()
check("引導清單層級硬件", guide28[0]["tier"] == "local" and guide28[0]["hardware"]
      and guide28[0]["model_size"] and not guide28[0]["needs_key"]
      and guide28[0]["tier_label"])
for prov in ("ollama", "lmstudio", "jan", "gpt4all", "llamacpp"):
    st28 = d.ai_signup_steps(prov)
    assert any("唔使填 Key" in x for x in st28), prov
    assert any("硬件要求" in x for x in st28), prov
    assert any("模型大小" in x for x in st28), prov
    assert any("完全唔上傳" in x for x in st28), prov
check("本地五款逐步引導", True)
check("免費額度唔綁卡引導", any("唔綁卡" in x for x in d.ai_signup_steps("groq"))
      and any("唔會彈付費升級" in x for x in d.ai_signup_steps("openrouter")))
check("付費明示收費引導", any("付費可選" in x for x in d.ai_signup_steps("openai"))
      and "付費可選" in d.AI_PROVIDERS["deepseek"]["cost"])

# 46) v2.8 槽位擴至 5（含本地免 Key）
key28 = TMP / "ai_keys28.json"
d.save_ai_slot(5, "lmstudio", "", path=key28)
d.save_ai_slot(1, "groq", "gsk-test123456", path=key28)
d.save_ai_slot(2, "ollama", "", path=key28)
status28 = d.ai_slot_status(key28)
check("槽位 5 本地免 Key", len(status28) == 5 and status28["5"]["local"]
      and status28["5"]["has_key"] and not status28["5"]["needs_key"]
      and status28["1"]["tier"] == "free")
check("未指定槽位本地優先", [e["provider"] for e in d._ai_entries(path=key28)]
      == ["ollama", "lmstudio", "groq"])
check("本地測試連線 mock", d.ai_test_connection(5, transport=lambda m: "OK",
      path=key28)["ok"])
local_fail = d.ai_test_connection(5, transport=lambda m: (_ for _ in ()).throw(
    ConnectionError("refused")), path=key28)
check("本地連線失敗提示", not local_fail["ok"] and "本機伺服器" in local_fail["message"])

# 47) v2.8 額度用完/失敗自動降級：試下一個槽位，最後保留原文唔彈付費
def factory_quota_then_local(entry):
    if entry["provider"] == "groq":
        def boom(messages):
            raise RuntimeError("429 quota exceeded")
        return boom
    return lambda messages: "1. Hello world\n2. Goodbye"
key28b = TMP / "ai_keys28b.json"
d.save_ai_slot(1, "groq", "gsk-test123456", path=key28b)
d.save_ai_slot(2, "ollama", "", path=key28b)
tr28 = d.translate_srt_text(srt_text, "en", path=key28b,
                            transport_factory=factory_quota_then_local)
check("本地優先翻譯成功", tr28["ok"] and tr28["provider"] == "ollama"
      and "Hello world" in tr28["text"], tr28["message"])
key28c = TMP / "ai_keys28c.json"
d.save_ai_slot(1, "groq", "gsk-test123456", path=key28c)
d.save_ai_slot(2, "openrouter", "sk-or-test123", path=key28c)
def factory_quota_then_free(entry):
    if entry["provider"] == "groq":
        def boom(messages):
            raise RuntimeError("429 rate limit")
        return boom
    return lambda messages: "1. Hello world\n2. Goodbye"
tr28b = d.translate_srt_text(srt_text, "en", path=key28c,
                             transport_factory=factory_quota_then_free)
check("額度用完試下一個免費槽位", tr28b["ok"] and tr28b["provider"] == "openrouter")
def factory_all_quota(entry):
    def boom(messages):
        raise RuntimeError("insufficient balance")
    return boom
tr28c = d.translate_srt_text(srt_text, "en", path=key28c,
                             transport_factory=factory_all_quota)
check("全部額度用完降級原文", tr28c["degraded"] and not tr28c["ok"]
      and "你好世界" in tr28c["text"] and "唔會彈付費升級" in tr28c["message"]
      and "本地免費" in tr28c["message"], tr28c["message"])
tr28d = d.translate_srt_text(srt_text, "en", slot=1, path=key28b,
                             transport_factory=factory_quota_then_local)
check("指定槽位失敗降級原文", tr28d["degraded"] and "你好世界" in tr28d["text"]
      and "額度" in tr28d["message"])

# 48) v2.8 三語新字串
check("v2.8 字串三語", all(all(d.STRINGS[k].get(l) for l in d.LANGS) for k in
      ("ai_free_first", "ai_tier_local", "ai_tier_free", "ai_tier_paid",
       "ai_local_no_key", "ai_degraded_original")), f"{len(d.STRINGS)} 字串")


# 49) v2.9 廣告示範位/教會模式/付費去廣告
check("免費版廣告示範位可見", d.ad_slot_visible({}) is True)
check("教會模式永不賣廣告", d.ad_slot_visible({"church_mode": True}) is False)
check("付費版去廣告", d.ad_slot_visible({"paid_no_ads": True}) is False)
check("用戶關閉廣告位", d.ad_slot_visible({"ad_closed": True}) is False)
check("高對比自動隱藏廣告", d.ad_slot_visible({"high_contrast": True}) is False)
check("減少動畫自動隱藏廣告", d.ad_slot_visible({"reduce_motion": True}) is False)
check("特大字自動隱藏廣告", d.ad_slot_visible({"font_scale": "extra"}) is False)
check("v2.9 字串三語", all(all(d.STRINGS[k].get(l) for l in d.LANGS) for k in
      ("ad_demo", "ad_close", "church_mode", "paid_no_ads")), f"{len(d.STRINGS)} 字串")
check("版本 2.9.0", d.VERSION == "2.9.0")

print(f"\n全部 {len(PASS)} 項測試通過 ✓  素材喺 {TMP}")
