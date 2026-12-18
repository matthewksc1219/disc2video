; Inno Setup 安裝檔腳本（Windows）：先執行 build_windows.bat，再用 Inno Setup 編譯呢個檔
#define MyAppName "DiscToVideo 影片光碟轉檔"
#define MyAppVersion "2.7.0"
[Setup]
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\DiscToVideo
DefaultGroupName=DiscToVideo
OutputBaseFilename=DiscToVideo-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE_EULA.md
[Files]
Source: "..\dist\DiscToVideo.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\用戶手冊.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\PRIVACY.md"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{group}\DiscToVideo"; Filename: "{app}\DiscToVideo.exe"
Name: "{autodesktop}\DiscToVideo"; Filename: "{app}\DiscToVideo.exe"
[Run]
Filename: "{app}\DiscToVideo.exe"; Description: "立即啟動 DiscToVideo"; Flags: nowait postinstall skipifsilent
