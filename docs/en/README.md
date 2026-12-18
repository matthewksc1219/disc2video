# DiscToVideo — Disc to Video File, One Click

Convert video discs to video files. **No codec knowledge needed**: pick a
source, pick a use, press Convert. Codecs, audio, subtitles, deinterlacing
and aspect ratio are handled automatically.

## Sources (unencrypted discs you have the right to convert)
DVD (drive / `VIDEO_TS` / `.VOB` / unencrypted ISO), VCD (`MPEGAV` / `.DAT`),
Blu-ray (`BDMV` / `.M2TS`, unencrypted), regular videos (MP4/MKV/MOV/AVI/TS/WebM).

> **Encryption boundary**: this app does not bypass CSS/AACS/region-code
> protection. It only handles unencrypted discs you have the right to convert.

## Highlights
- Simple mode: three big-button steps (beginners & seniors). Advanced mode:
  every professional control. Switch anytime, nothing is lost.
- Smooth first: interlaced video restored to double frame rate
  (25i→50p, 29.97i→59.94p) with audio sync correction.
- Per-track audio/subtitle choice, subtitle OCR, SRT/VTT export, burn-in styles.
- 11 use presets (phone/TV/WhatsApp/YouTube/archive MKV/HEVC/AV1/MP3).
- Preflight estimates, preview clip, batch queue with resume, history,
  automatic cover art, output verification.
- Upload guide: privacy-first platform recommendations, copy-ready
  title/description/tags, spec checks. No passwords collected, no auto-upload.
- Traditional Chinese / Simplified Chinese / English, font sizes,
  high contrast, reduce motion, keyboard shortcuts.

## Use
Packaged builds need no installation. From source: Python 3.10+ and FFmpeg,
run `python3 disc_to_video.py`. Automation: `python3 scripts/automate.py`.

## What's new in v2.6
- **Subtitle translation guide (Advanced, optional)**: provider recommendations
  by budget/privacy, step-by-step sign-up, up to 3 key slots stored locally
  only, connection test, and SRT translation (Traditional/Simplified/English)
  with your own key. Usage is billed to your provider account; without a key
  the original subtitles are exported unchanged. Ollama offers free local
  translation for maximum privacy.
- **My collection**: finished conversions are catalogued automatically;
  browse, search, tag and export the list from a big card in Normal mode.
- **Chapter menu**: export chapters with thumbnails as one print-friendly
  page so family members can pick a part to watch.
