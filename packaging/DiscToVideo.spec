# PyInstaller 打包設定：Windows / macOS / Linux 各自喺自己平台執行
import sys
block_cipher = None
a = Analysis(['../disc_to_video.py'], pathex=[], binaries=[],
             datas=[('../README.md', '.'), ('../用戶手冊.md', '.'),
                    ('../LICENSE_EULA.md', '.'), ('../PRIVACY.md', '.')],
             hiddenimports=[], hookspath=[], runtime_hooks=[],
             excludes=[], cipher=block_cipher)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(pyz, a.scripts, a.binaries, a.zipfiles, a.datas, [],
          name='DiscToVideo', debug=False, strip=False, upx=True,
          console=False, icon=('../assets/icon.ico' if sys.platform == 'win32' else None))
if sys.platform == 'darwin':
    app = BUNDLE(exe, name='DiscToVideo.app', icon=None,
                 bundle_identifier='hk.disc2video.app')
