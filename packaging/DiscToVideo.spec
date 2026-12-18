# PyInstaller 打包設定 v2.0：Windows / macOS / Linux 各自喺自己平台執行
# 先跑 packaging/fetch_codecs.py 下載 FFmpeg 入 bundled-tools，
# 引擎會打包入 App，用戶零安裝。RapidOCR 如有安裝亦會一併打包。
import sys
from pathlib import Path
ROOT = Path(SPECPATH).parent
datas = [('../README.md', '.'), ('../用戶手冊.md', '.'),
         ('../LICENSE_EULA.md', '.'), ('../PRIVACY.md', '.')]
bundled = ROOT / 'packaging' / 'bundled-tools'
if bundled.exists():
    datas.append((str(bundled), 'tools'))
binaries, hidden = [], []
try:
    from PyInstaller.utils.hooks import collect_all
    for pkg in ('rapidocr_onnxruntime', 'onnxruntime'):
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
except Exception as exc:
    print(f'WARNING: RapidOCR 未打包（{exc}）；字幕 OCR 將誠實降級')
a = Analysis(['../disc_to_video.py'], pathex=[], binaries=binaries,
             datas=datas, hiddenimports=hidden, hookspath=[],
             runtime_hooks=[], excludes=['pandas', 'matplotlib', 'scipy'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='DiscToVideo',
          debug=False, strip=False, upx=False, console=False,
          icon=('../assets/icon.ico' if sys.platform == 'win32' else None))
if sys.platform == 'darwin':
    app = BUNDLE(exe, name='DiscToVideo.app', icon=None,
                 bundle_identifier='hk.disc2video.app',
                 info_plist={'CFBundleName': 'DiscToVideo',
                             'CFBundleShortVersionString': '2.4.0',
                             'NSHighResolutionCapable': True})
