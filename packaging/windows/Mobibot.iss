#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6D2B3C61-92E7-4A4E-9A57-6D4A5A5A0B17}
AppName=Mobibot
AppVersion={#AppVersion}
AppVerName=Mobibot {#AppVersion}
AppPublisher=Mobibot
DefaultDirName={autopf}\Mobibot
DefaultGroupName=Mobibot
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\Mobibot.exe
OutputDir=..\..\dist\installer
OutputBaseFilename=Mobibot-Setup-x64
SetupIconFile=
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
Uninstallable=yes
SetupLogging=yes
VersionInfoCompany=Mobibot
VersionInfoDescription=Mobibot Windows desktop automation workbench
VersionInfoProductName=Mobibot
VersionInfoProductVersion={#AppVersion}
VersionInfoVersion={#AppVersion}

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加快捷方式："; Flags: unchecked

[Files]
Source: "..\..\dist\Mobibot\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\apps\mobibot-desktop\README.md"; DestDir: "{app}"; DestName: "README-安装说明.md"; Flags: ignoreversion

[Icons]
Name: "{group}\Mobibot"; Filename: "{app}\Mobibot.exe"
Name: "{autodesktop}\Mobibot"; Filename: "{app}\Mobibot.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Mobibot.exe"; Description: "启动 Mobibot"; Flags: postinstall nowait skipifsilent
