; Inno Setup script for TREND Performance Review. build_exe.py compiles this
; after PyInstaller, passing /DAppVersion=YYYY.MM.DD.
;
; Why an installer rather than a zip: Windows' "Extract All" copies a
; download's internet mark onto every extracted file, and .NET Framework then
; refuses to run pythonnet's Python.Runtime.dll - the app dies on launch with
; "Failed to resolve Python.Runtime.Loader.Initialize". Files written by an
; installer carry no such mark.

#define AppName "TREND Performance Review"
#define AppExe "TREND Performance Review.exe"
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
; Never change AppId: it's how a newer setup recognises and upgrades an
; existing install.
AppId={{4971BAFF-EC85-4618-A1EA-08F641120F60}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=TREND Electronics (Thailand) Co., Ltd.
; Per-user install: no admin rights needed.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#AppName}
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
OutputDir=dist\installer
OutputBaseFilename={#AppName} Setup
; Restart Manager can't close the pywebview window or its windowless
; Streamlit worker, so it just aborts the upgrade. [Code] closes them instead.
CloseApplications=no

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Clear the previous build's files so an upgrade never mixes old and new.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
; Uploaded data lives in %LOCALAPPDATA%\TREND-performance-review\, so neither
; upgrading nor uninstalling touches it.
Source: "dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
// Uploads are saved the moment they're read, so force-closing the app before
// replacing its files loses nothing.
procedure CloseRunningApp();
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM "{#AppExe}"', '',
    SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CloseRunningApp();
  Result := '';
end;

function InitializeUninstall(): Boolean;
begin
  CloseRunningApp();
  Result := True;
end;
