; EPUBArchiver Inno Setup 6 kurulum betiği
; Derleme: ISCC.exe /DAppVersion=0.3.0 build_scripts\installer.iss

#ifndef AppVersion
  #define AppVersion "0.4.0"
#endif

#define AppName "EPUBArchiver"
#define AppExeName "EPUBArchiver.exe"
#define AppURL "https://github.com/Ardasimsekcs/pdf-to-epub-tr"

[Setup]
AppId={{B4E7F2A1-6C3D-4E9B-8F1A-2D5C7E9A1B3F}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Arda Şimşek
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
AllowNoIcons=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=EPUBArchiver-Kurulum-{#AppVersion}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
CloseApplications=yes
RestartApplications=no
UninstallDisplayIcon={app}\{#AppExeName}
SetupIconFile=..\resources\icon\icon.ico
UninstallDisplayName={#AppName}

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

; Önceki sürümün dosyaları (ör. PyQt6) klasörde kalmasın; kullanıcının verisi {app} altında değildir.
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\EPUBArchiver\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autoprograms}\{#AppName}\Kullanım Kılavuzu"; Filename: "{app}\KULLANIM.pdf"
Name: "{autoprograms}\{#AppName}\{#AppName} Kaldır"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
