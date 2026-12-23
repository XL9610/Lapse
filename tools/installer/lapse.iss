; Inno Setup script of the installer (INS-R1, INS-R7, INS-R8). tools/build_installer.py compiles it
; and passes Version, Source (the program folder), Icon and the two texts from lapse/lang.
[Setup]
; Never change the id: it is how a new version finds and replaces the old one.
AppId={{6F0B7C52-3B0E-4B7E-9C51-2D9C3C0C2A94}
AppName=Lapse
AppVersion={#Version}
AppPublisher=Lapse
AppPublisherURL=https://github.com/XL9610/Lapse
VersionInfoVersion={#Version}
DefaultDirName={autopf}\Lapse
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Setup first deletes the old version's libraries: a cancel after that would leave no working Lapse.
AllowCancelDuringInstall=no
; Created by tools/installer/launch.py: setup and uninstall ask to close a running Lapse first.
AppMutex=LapseRunning
SetupIconFile={#Icon}
UninstallDisplayIcon={app}\Lapse.exe
UninstallDisplayName=Lapse
OutputBaseFilename=Lapse-{#Version}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ShowLanguageDialog=auto

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "zh"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Messages]
en.ConfirmUninstall={#UninstallEn}
zh.ConfirmUninstall={#UninstallZh}

[InstallDelete]
; The old version's libraries, so that no file of it stays behind (INS-R7).
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Lapse"; Filename: "{app}\Lapse.exe"

[Run]
Filename: "{app}\Lapse.exe"; Description: "{cm:LaunchProgram,Lapse}"; Flags: nowait postinstall skipifsilent
