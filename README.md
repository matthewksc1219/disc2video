# DiscToVideo 影片光碟一鍵轉檔

將影片光碟轉成影片檔。**唔使識編碼**：揀來源、揀用途、撳「一鍵轉換」，
編碼、音軌、字幕、去交錯、畫面比例全部由程式自動決定。

## 支援來源（未加密、你有權轉換嘅光碟／檔案）

| 來源 | 點揀 |
|---|---|
| DVD | 光碟機，或者 `VIDEO_TS` 資料夾，或者 `.VOB` / DVD `.ISO` |
| VCD / SVCD | 光碟機，或者 `MPEGAV` 資料夾，或者 `.DAT` / `.MPG` |
| Blu-ray | `BDMV` 資料夾，或者 `.M2TS` |
| 一般影片 | MP4 / MKV / MOV / AVI / TS / WMV / WebM 等 |

> **加密界線**：本程式不包含、亦不會繞過 CSS / AACS / 區碼等光碟加密保護。
> 商業加密光碟會如實報告讀唔到，唔會扮轉到。自己拍攝、自己製作、
> 機構授權或未加密嘅光碟，全部功能都用得。

## 輸出用途（揀用途，唔使揀編碼）

- **一鍵通用 MP4（推薦）** H.264 + AAC，手機／電腦／電視／WhatsApp 都播到
- **收藏原汁原味 MKV** 唔重新編碼，保留全部音軌字幕，零損失、最快
- **高畫質細檔案 MP4** H.265，檔案細約一半
- **最新細檔案 MKV** AV1 + Opus，檔案最細
- **舊裝置相容 MP4** 720p 立體聲
- **只抽聲音 MP3** 演唱會碟／講座碟

## 流暢優先（預設開）

- DVD 交錯畫面逐場還原：PAL 25i → **50p**、NTSC 29.97i → **59.94p**，唔掉幀、動作唔窒
- 逐行畫面保留原幀率，唔製造 judder
- 修復光碟時間戳 + 音訊同步校正，防音畫唔同步
- 還原正確畫面比例（DVD 像素唔係正方形，16:9 唔會變形）

## 音軌同字幕可選擇

- 偵測後逐條列出：語言（廣東話／英文／日文…）、編碼、聲道，**預設全部保留**，可逐條取消
- 字幕方式：自動（推薦）／保留可開關字幕／燒入畫面／唔要字幕
- DVD 圖像字幕入 MP4 會自動燒入畫面；想保留可開關字幕揀 MKV 預設
- 第一條揀咗嘅音軌／字幕自動設為預設，播放器播啱嗰條

## 專業設定（⚙ 按鈕，唔開都得）

- 品質 CRF、編碼速度、**目標檔案大小兩遍編碼**、最高解析度
- 自動去黑邊、降噪（輕／強）、銳化、旋轉、HDR 轉 SDR（UHD 碟唔會灰濛濛）
- 音量正規化 EBU R128、聲道混音、音畫同步微調（ms）
- 只轉主片（跳過選單／預告／花絮）、按章節分割、預覽片段
- 元資料（標題／年份）、檔名範本 `{title} {preset} {date}`
- 完成後抽封面圖、全片解碼驗證 + SHA-256 報告、彈出光碟
- 花碟容錯讀取：跳過損壞幀，唔好成條片停低
- 硬件加速自動偵測（NVIDIA / Intel QSV / AMD / Apple VideoToolbox），失敗自動改 CPU

## v2.2 加強功能

- **轉換前預檢**：偵測後即顯示預計檔案大小同所需時間，空間唔夠會警告；普通模式有「轉換前睇一睇」摘要卡，進階模式有完整報告（交錯、黑邊、音軌字幕清單）
- **智能檔名**：自動用光碟名＋日期＋用途命名，重名自動加序號，唔會覆寫舊檔
- **字幕另存**：文字字幕可另存 `.srt`／`.vtt`，OCR 結果同樣可以
- **自動封面**：抽代表畫面做封面圖（自動避開黑畫面），可嵌入影片檔
- **歷史紀錄**：最近轉換清單，一鍵開輸出資料夾或者重新轉換
- **完成動作**：可選自動開資料夾、系統通知、完成音效
- **設定匯入/匯出**：JSON 檔案，匯出唔含個人路徑，回報問題時附上方便檢查

## 安裝（只需一次）

需要 Python 3.10+ 同 FFmpeg 引擎：

1. **FFmpeg**：由 https://ffmpeg.org/download.html 下載，將 `ffmpeg` 同 `ffprobe`
   放喺程式旁邊嘅 `tools/` 資料夾（最穩陣），或者安裝到系統 PATH。
   Windows 可用 `winget install Gyan.FFmpeg`；Mac 可用 `brew install ffmpeg`。
2. **啟動**：Windows 雙擊 `啟動_Windows.bat`；Mac 雙擊 `啟動_Mac.command`；
   或者執行 `python3 disc_to_video.py`。

## 指令版（進階／批量）

```bash
python3 disc_to_video.py D:\ --list                     # 只偵測標題/音軌/字幕
python3 disc_to_video.py D:\ --preset universal --yes   # 一鍵通用
python3 disc_to_video.py ~/VIDEO_TS --audio 1 --subtitle 2 --yes
python3 disc_to_video.py ~/VIDEO_TS --main-only --target-size 700 --yes
python3 disc_to_video.py ~/VIDEO_TS --crop auto --loudnorm --verify --thumbnail --yes
python3 disc_to_video.py --help                         # 全部專業參數
```

## 打包成單一程式（畀其他人用）

```bash
pip install pyinstaller
# Windows
pyinstaller --onefile --windowed --name DiscToVideo disc_to_video.py
# Mac
pyinstaller --onefile --windowed --name DiscToVideo disc_to_video.py
```

將 `ffmpeg` / `ffprobe` 放喺打包後程式旁邊嘅 `tools/` 資料夾一齊派發
（留意 FFmpeg 授權條款，派發時附上授權文件）。

## 常見問題

- **讀唔到隻碟？** 確認光碟機讀到碟、揀啱光碟機／`VIDEO_TS` 資料夾；
  加密商業碟本程式唔會破除保護，會如實報告。
- **轉得慢？** 揀「收藏原汁原味」最快（唔重新編碼）；或者確認硬件加速有開。
- **檔案太大？** 揀 H.265／AV1，或者專業設定填目標檔案大小。
- **字幕唔見咗？** DVD 圖像字幕入 MP4 係燒入畫面；想可開關就揀 MKV。

## v2.0 新增
- **零安裝引擎**：打包版內置 FFmpeg，開箱即用；開發版首次使用自動下載。
- **三語介面**：右上角即時切換繁體中文／简体中文／English，記住選擇。
- **批量佇列**：撳「＋加入佇列」排多隻碟/多個檔，失敗自動跳過繼續，完成有系統通知；中斷後重開自動續跑未完成項（指令版：多個來源，或 `--resume ~/.disc2video/queue.json`）。
- **裝置預設**：iPhone/iPad、Android、電視、WhatsApp 分享、YouTube 上載，解像度同碼率自動調好。
- **主片識別 + 章節 + 縮圖**：偵測時標記主片、列出章節；指令版 `--thumbnails 資料夾` 抽標題縮圖。
- **字幕 OCR**：字幕方式揀「OCR 轉文字字幕」，DVD 圖像字幕可辨識成可開關文字字幕（需 RapidOCR，打包版已內置；缺失時會如實降級燒入/保留，唔會假裝成功）。
- 法律界線：本程式不破除 CSS／AACS／區碼等加密保護，只處理未加密或你有權轉換嘅光碟；加密商業碟會如實報告讀唔到。

## 普通模式／進階模式（v2.1）

右上角隨時切換，唔會唔見已揀嘅光碟、用途同佇列，程式會記住你用開邊個模式。

**普通模式（預設，推薦新手同長者）**：大字大掣，三步搞掂——
1. 撳「💿 揀光碟／資料夾」或者「🎬 揀影片檔」（亦可拖入視窗或貼路徑）
2. 揀用途卡：📱 手機／電腦、📺 電視、💬 WhatsApp、💾 收藏原版、🎵 只抽聲音（唔使識編碼）
3. 撳「▶ 一鍵轉換」，等完成提示；聲音同字幕自動揀最好，只轉主片

**進階模式**：音軌字幕逐條揀、字幕 OCR、專業設定（畫質/檔案大小/濾鏡/HDR/音量/章節）、批量佇列管理、診斷報告，全部喺晒度。

## v2.3 新功能
片段剪輯、合併模式（章節保留）、靜音偵測同自動剪走、燒入字幕樣式（大字易讀）同時間偏移、GIF/WebP 動圖匯出、音軌分軌同波形圖、光碟插入自動偵測提示。CLI 例：`--clip-start 1:30 --clip-end 2:00`、`--merge`、`--silence-report`、`--remove-silence`、`--sub-style large --sub-offset 0.5`、`--gif`、`--audio-tracks`、`--waveform`。
