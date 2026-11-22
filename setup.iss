; Inno Setup 自动打包安装向导脚本
; 用于为《AI自动剪辑与智能导演工具》构建向导安装程序 (Setup.exe)

#define MyAppName "AI自动剪辑与智能导演工具"
#define MyAppVersion "2.1.4"
#define MyAppPublisher "我家的小明"
#define MyAppExeName "web_gui.exe"

[Setup]
AppId={{5E9F800C-4A2D-4B6D-8E1E-50E91959C512}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\AIAutoEditor
DisableDirPage=no
DisableProgramGroupPage=yes
; 采用低权限安装（安装至 AppData），无需管理员 UAC 弹窗弹窗，对粉丝非常友好！
PrivilegesRequired=lowest
OutputDir=.
OutputBaseFilename=AIAutoEditor_Setup_v{#MyAppVersion}
Compression=lzma
SolidCompression=yes
WizardStyle=modern
SetupIconFile=logo.ico

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加快捷方式"; Flags: unchecked

[Files]
Source: "dist\web_gui\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载{#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即运行 {#MyAppName}"; Flags: nowait postinstall skipifsilent
