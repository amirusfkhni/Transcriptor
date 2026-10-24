; Inno Setup script for the Transcriptor installer.
;
;   iscc /DAppVersion=1.1.0 installer\transcriptor.iss
;
; Expects the PyInstaller output in dist\Transcriptor and writes dist\Transcriptor-<version>-setup.exe.
; Installs per user by default (no administrator rights needed); "Install for all users"
; is offered on the first page.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Transcriptor"
#define AppExe "Transcriptor.exe"
#define AppUrl "https://github.com/amirusfkhni/Transcriptor"

[Setup]
AppId={{6F1E2C1A-4B7D-4E59-9C2A-7A0D3B6E8F21}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=amirusfkhni
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName} installer
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename={#AppName}-{#AppVersion}-setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
WizardSizePercent=110
Compression=lzma2/ultra64
SolidCompression=yes
LZMANumBlockThreads=4
CloseApplications=yes
RestartApplications=no
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "sendto"; Description: "Add Transcriptor to the ""Send to"" menu in File Explorer"; GroupDescription: "File Explorer:"
Name: "openwith"; Description: "List Transcriptor under ""Open with"" for audio and video files"; GroupDescription: "File Explorer:"

[Files]
Source: "..\dist\Transcriptor\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Files of an older version that the new one no longer ships.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; Comment: "Offline speech-to-text"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon
Name: "{usersendto}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: sendto

[Registry]
; "Open with" entry. Only lists the app, it never takes over the default player.
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Flags: uninsdeletekey; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: openwith
#define Exts "mp3 m4a ogg wav flac aac wma opus amr aiff mp4 mkv mov avi webm wmv m4v flv ts 3gp mpg mpeg"
#sub AddExt
  #define Ext Copy(Exts, 1, Pos(" ", Exts + " ") - 1)
  #define Exts Copy(Exts, Pos(" ", Exts + " ") + 1, Len(Exts))
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".{#Ext}"; ValueData: ""; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.{#Ext}\OpenWithList\{#AppExe}"; ValueType: none; Flags: uninsdeletekey; Tasks: openwith
#endsub
#for {0; Len(Exts) > 0; 0} AddExt

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
// On uninstall, offer to remove the downloaded models (they can be several GB) and settings.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Models, Settings: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Models := ExpandConstant('{localappdata}\Transcriptor');
    Settings := ExpandConstant('{userappdata}\Transcriptor');
    if (DirExists(Models) or DirExists(Settings)) and not UninstallSilent then
      if MsgBox('Also delete the downloaded speech models and your Transcriptor settings?' #13#10#13#10 +
                'Your transcripts are not affected.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(Models, True, True, True);
        DelTree(Settings, True, True, True);
      end;
  end;
end;
