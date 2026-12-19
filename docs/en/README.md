# DiscToVideo — Disc to Video File, One Click

Ad-free edition, free for everyone to use.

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

## What's new in v2.8
- Free-first subtitle-translation AI (local, nothing uploaded, then free-tier cloud, then paid optional); 5 slots.

## What's new in v2.6
- **Subtitle translation guide (Advanced, optional, free first)**:
  recommendations in order: (1) local AI (Ollama / LM Studio / Jan / GPT4All /
  llama.cpp - runs entirely on your computer, nothing uploaded, no key, with
  step-by-step install/model/server guidance plus hardware and model-size
  notes), (2) free-tier cloud (Groq / OpenRouter free models, no card),
  (3) paid optional (DeepSeek / Qwen / OpenAI, charges clearly shown).
  Up to 5 slots (including keyless local ones), keys stored locally only.
  If quota runs out or a connection fails, the next slot is tried and finally
  the original subtitles are kept - no paid-upgrade prompts.
- **My collection**: finished conversions are catalogued automatically;
  browse, search, tag and export the list from a big card in Normal mode.
- **Chapter menu**: export chapters with thumbnails as one print-friendly
  page so family members can pick a part to watch.
