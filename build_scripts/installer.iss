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
; Microsoft'un küçük WebView2 yükleyicisi (https://go.microsoft.com/fwlink/p/?LinkId=2124703): yalnız eksikse çalışır, internetten indirir.
Source: "MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: WebView2Missing

[Icons]
Name: "{autoprograms}\{#AppName}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autoprograms}\{#AppName}\Kullanım Kılavuzu"; Filename: "{app}\KULLANIM.pdf"
Name: "{autoprograms}\{#AppName}\{#AppName} Kaldır"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Microsoft WebView2 kuruluyor (internetten indirilir)..."; Check: WebView2Missing
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
const
  WebView2Key = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function HasVersion(RootKey: Integer; Key: String): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(RootKey, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0');
end;

{ Yüklenemezse kurulum sürer: program açılışta eksik olduğunu kendisi söyler. }
function WebView2Missing: Boolean;
begin
  Result := not (HasVersion(HKLM32, 'SOFTWARE\' + WebView2Key) or HasVersion(HKCU, 'Software\' + WebView2Key));
end;
