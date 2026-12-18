# 碟影轉檔 Disc2Video

將 DVD 光碟／`VIDEO_TS` 資料夾／ISO／VOB 轉做 MP4、MKV、WebM 影片，
或者 MP3、M4A、FLAC、WAV、Opus 聲音檔。可逐條揀聲道同字幕，
介面有**繁體中文／简体中文／English** 即時切換（右上角，選擇會記住）。

## 點解 HandBrake 轉出嚟唔流暢？呢個程式點解決

唔流暢通常唔係編碼器差，而係設定錯：

| 問題 | 原因 | 本程式做法 |
|---|---|---|
| 畫面一頓一頓 | 夾硬改幀率（PAL 25fps 轉 30fps、電影 23.976 轉 25） | 預設**保留原幀率**，唔亂改 |
| 橫紋／鋸齒、動作拖影 | DVD 隔行掃描（25i／29.97i）無正確去隔行 | 智能 Decomb；「流暢優先 Bob」將 25i→50p、29.97i→59.94p |
| 電影碟動作唔順 | NTSC 3:2 pulldown 未還原 | Detelecine 模式 |
| 舊電視／平板播 H.265 卡 | 裝置硬件解碼唔支援 | 預設 H.264；細檔案 H.265 有警告 |
| 轉完先發現字幕／聲道錯 | 無預覽 | **先轉 30 秒預覽**，甚至三種流暢模式各轉 20 秒比較，啱先轉全片 |

## 快速開始（唔使煩編碼）

1. 解壓成個資料夾。
2. 開啟程式：
   - macOS：雙擊 `run_mac.command`（第一次可能要右鍵→開啟）
   - Windows：雙擊 `run_windows.bat`
   - Linux：`./run_linux.sh`
   - 需要 Python 3（macOS 會自動提示安裝；Windows 去 python.org 裝，記得剔「Add to PATH」）。
3. **編碼器唔使自己搵**：程式開頭會自動檢查 H.264／H.265／AAC／AC-3／MP3／FLAC／VP9／Opus 齊唔齊。
   缺咗會問你，撳「是」即一鍵安裝官方完整版（HandBrakeCLI + FFmpeg）到程式嘅 `tools/` 資料夾，
   唔使改 PATH、唔使管理員權限、唔使裝 codec pack。之後頂部會顯示「✓ 編碼器齊全」。
4. 揀來源（光碟機／VIDEO_TS／ISO）→ 自動掃描標題、聲道、字幕 → 揀啱 →
   先撳「先轉 30 秒預覽試片」檢查流暢度、字幕、聲道 → 啱就「開始轉全片」。

## 格式點揀

- **MP4**：最兼容（手機、電視、QuickTime）。字幕建議**燒錄**（DVD 字幕係圖片，
  軟字幕入 MP4 好多播放器唔顯示）；聲道用 AAC 立體聲最穩。
- **MKV**：收藏最佳。可保留多條原聲（AC-3／DTS 直通）同多條**軟字幕**隨時開關。
- **WebM**：網頁播放用。
- **聲音檔**：MP3／M4A（一般聽）、FLAC／WAV（無損收藏）、Opus（檔案最細）。
  揀多條聲道會逐條出檔（`_audio1`、`_audio2`…）。
- **無損封裝 MKV**：原畫質原聲直接封裝，檔案最大，適合先備份後再壓。

## 其他功能

全部標題逐個轉（劇集碟）、外置 SRT 字幕、自動裁黑邊、輕度降噪、音量平衡
（對白太細聲）、硬件加速編碼、預計檔案大小、來源智能建議、完成彈碟、
轉檔後自動驗證（時長／聲道／字幕軌報告）、中途取消唔留爛檔。

## 要留意（重要）

1. **複製保護**：本程式不含解密。受 CSS 等複製保護嘅商業 DVD 可能讀唔到——
   HandBrake 官方亦只支援無複製保護嘅來源。只轉你有權處理嘅影碟／檔案，唔好分發。
2. **正片未必係標題 1**：程式預設揀最長標題，但劇集碟／導演剪輯版要自己核對時長。
   DVD 選單唔會保留。
3. **字幕係圖片唔係文字**：軟字幕只喺 MKV 先穩陣；MP4 燒錄就邊度都睇到，
   但之後關唔到。自動裁黑邊有機會裁到貼邊字幕，預覽時睇清楚，唔啱就熄咗佢。
4. **多聲道入 MP4**：部分電視只播第一條；要保留粵／國／英多聲道，MKV 較好。
5. **時間同空間**：全片編碼要幾十分鐘至幾小時（視乎電腦），期間唔好瞓機／關機；
   預留約預計大小兩倍空間。光碟花咗／光碟機供電唔穩會讀取失敗或中途出錯。
6. **唔好放大**：DVD 係標清，放大到 1080p 唔會清啲，只會大檔同更易卡。
7. 轉完拉去片尾檢查一次時長同聲畫同步，先好收起隻碟；重要影碟建議另做一份備份。

## 命令列（進階）

```bash
python3 dvd2video.py doctor          # 檢查編碼器
python3 dvd2video.py setup           # 一鍵安裝／修復編碼器
python3 dvd2video.py scan /Volumes/DVD
python3 dvd2video.py convert /Volumes/DVD --format mp4 --audio 1 --subtitles 1 --preview 30
python3 dvd2video.py convert /Volumes/DVD --format mkv --audio all --subtitles all --subtitle-mode soft --audio-mode copy
python3 dvd2video.py convert /Volumes/DVD --format mp3 --audio 1,2
python3 dvd2video.py convert /Volumes/DVD --preview-compare
python3 dvd2video.py --lang en scan disc.iso     # zh_hant / zh_hans / en
```

## 技術說明

雙引擎：HandBrakeCLI（DVD 結構、章節、角度最完整）＋ FFmpeg（聲音抽取、
無損封裝、後備）。一鍵安裝只下載官方來源（HandBrake GitHub 發佈、
gyan.dev／evermeet.cx 嘅 FFmpeg 完整版，ffmpeg.org 連結嘅建置者），
有 SHA-256 校驗（來源有提供時）。程式本身只用 Python 標準庫。

---

## 简体中文摘要

DVD／VIDEO_TS／ISO 转 MP4、MKV、WebM 或 MP3、M4A、FLAC、WAV、Opus 声音文件；
可多选音轨与字幕（软字幕／烧录）；界面繁体／简体／English 即时切换。
首次打开自动检查编码器，缺了点「是」一键安装官方完整版，不用自己找 codec。
流畅关键：保留原帧率、智能去隔行／Bob 50p·59.94p、先转 30 秒预览再转全片。
注意：不含解密，受复制保护的商业 DVD 可能无法读取；只转换你有权处理的光盘。

## English summary

Convert DVD / VIDEO_TS / ISO to MP4, MKV, WebM or MP3, M4A, FLAC, WAV, Opus audio.
Pick any audio/subtitle tracks (soft or burned-in); UI in Traditional Chinese,
Simplified Chinese or English. On first launch it checks for all required codecs
and offers one-click installation of the official HandBrakeCLI + FFmpeg builds —
no codec hunting, no PATH editing. Smoothness: keep the source frame rate,
smart deinterlace / Bob to 50p·59.94p, and always make a 30-second preview first.
Note: no decryption is included; copy-protected commercial DVDs may not read.
Convert only discs/files you have the right to process.

## v1.1：六個問題點解決

1. **複製保護**：唔會解密（無得繞過），但會分辨係保護／區碼／碟花並用三語講清楚下一步。
2. **正片偵測**：按時長＋章節＋聲道＋字幕評分標示 ★ 建議標題；重覆標題、劇集碟會警告；
   「備份原碟結構」可保留選單（用 VLC 開）。
3. **字幕**：剔「字幕 OCR」可將圖片字幕認做文字 SRT，MP4 都可開關（OCR 要校對）；
   燒錄字幕時自動熄裁黑邊，唔會裁走字幕。
4. **多聲道 MP4**：剔「每條聲道一個檔案」，電視只播第一條都無問題。
5. **時間／空間／碟花**：轉前檢查空間、電源、碟身抽查；防瞓機、顯示 ETA、
   可暫停／繼續（Mac／Linux）、失敗自動用另一引擎重試一次。
6. **唔放大**：鎖定原解像度，可輕度銳化代替；轉完自動檢查片頭片尾解碼同聲畫同步差。

## v1.2 — 所有編碼器已包埋，用家乜都唔使裝

打包版 App 內置完整編碼器：FFmpeg/ffprobe（H.264、H.265、VP9、AAC、AC-3、
MP3、FLAC、Opus、MPEG-2 解碼、DVD 圖片字幕解碼、DVD 結構讀取），
Mac／Windows 版另外內置官方 HandBrakeCLI。唔使裝 Python、唔使裝
HandBrake、唔使搵 codec。代價係 App 體積約 150 MB。

打包流程（`packaging/fetch_codecs.py`）會喺打包時自動下載官方便攜版
編碼器並驗證齊全，先至封入 App；GitHub Actions 流程同樣自動做，
一次過出 Mac（Apple Silicon＋Intel）、Windows、Linux 四版。
字幕 OCR 亦已包埋（RapidOCR 中英模型），唔使裝 Tesseract；
OCR 失敗時仍會自動改用燒錄字幕，唔影響轉檔。
