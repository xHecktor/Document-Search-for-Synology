#ifndef AppVersion
  #error AppVersion must be supplied
#endif
[Setup]
AppId={{C370682C-27CD-4B9F-A625-BC0FB6EE7C72}
AppName=Document Search for Synology
AppVersion={#AppVersion}
AppPublisher=Document Search for Synology contributors
DefaultDirName={autopf}\Synology Document Search
DefaultGroupName=Document Search for Synology
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.22000
OutputDir=..\dist
OutputBaseFilename=Synology-Document-Search-{#AppVersion}-Windows-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\build\app.ico
UninstallDisplayIcon={app}\SynologyDocumentSearch.exe
LicenseFile=..\LICENSE
CloseApplications=yes
RestartApplications=no
SetupMutex=SynologyDocumentSearchSetup
UsePreviousTasks=no
UsePreviousLanguage=no
LanguageDetectionMethod=uilanguage
ShowLanguageDialog=auto

[Languages]
Name: english; MessagesFile: compiler:Default.isl
Name: german; MessagesFile: compiler:Languages\German.isl

[CustomMessages]
english.CreateDesktopIcon=Create a desktop shortcut
german.CreateDesktopIcon=Desktop-Verknüpfung erstellen
english.Shortcuts=Shortcuts
german.Shortcuts=Verknüpfungen
english.LaunchApplication=Launch Document Search for Synology
german.LaunchApplication=Document Search for Synology starten
english.ExistingInstallation=Existing installation
german.ExistingInstallation=Vorhandene Installation
english.OtherInstallMode=Document Search for Synology is already installed in the other installation mode. First uninstall that installation through Windows, then run Setup again. Your settings and data in your user profile are kept. Setup will not create a second installation.
german.OtherInstallMode=Document Search for Synology ist bereits im anderen Installationsmodus vorhanden. Diese Installation zuerst über Windows deinstallieren und danach das Setup erneut starten. Persönliche Einstellungen und Daten im Benutzerprofil bleiben erhalten. Es wird keine zweite Installation angelegt.
english.SaveInstallScopeFailed=Could not save the installation scope.
german.SaveInstallScopeFailed=Der Installationsbereich konnte nicht gespeichert werden.

[Tasks]
Name: desktopicon; Description: {cm:CreateDesktopIcon}; GroupDescription: {cm:Shortcuts}; Flags: unchecked

[Files]
Source: ..\dist\SynologyDocumentSearch\*; DestDir: {app}; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; The optional developer component (Qt WebEngine) existed until 0.17. Every
; update removes its files; the generated list covers anything the build still
; finds, the patterns cover earlier Qt versions.
#include "..\build\webengine-cleanup.iss"
Type: filesandordirs; Name: "{app}\_internal\PySide6\*WebEngine*"
Type: filesandordirs; Name: "{app}\_internal\PySide6\qml\*WebEngine*"
Type: filesandordirs; Name: "{app}\_internal\PySide6\resources\qtwebengine*"
Type: filesandordirs; Name: "{app}\_internal\PySide6\translations\qtwebengine_locales"
Type: files; Name: "{app}\_internal\PySide6\translations\qtwebengine_*.qm"
Type: files; Name: "{app}\_internal\PySide6\resources\icudtl.dat"
Type: files; Name: "{app}\_internal\PySide6\resources\v8_context_snapshot*"
; Sichtbarer Name seit 0.45 „Document Search for Synology“: Verknüpfungen unter dem alten Namen ersetzen.
Type: files; Name: "{autoprograms}\Synology Document Search.lnk"
Type: files; Name: "{autodesktop}\Synology Document Search.lnk"; Tasks: desktopicon

[Icons]
Name: {autoprograms}\Document Search for Synology; Filename: {app}\SynologyDocumentSearch.exe
Name: {autodesktop}\Document Search for Synology; Filename: {app}\SynologyDocumentSearch.exe; Tasks: desktopicon

[UninstallDelete]
Type: files; Name: "{app}\installation.json"

[Run]
Filename: {app}\SynologyDocumentSearch.exe; Description: {cm:LaunchApplication}; Flags: nowait postinstall skipifsilent

[Code]
function OppositeInstallation: String;
var
  OtherRoot: Integer;
  OtherPath: String;
begin
  Result := '';
  if IsAdminInstallMode then OtherRoot := HKCU64 else OtherRoot := HKLM64;
  if RegKeyExists(OtherRoot,
    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{C370682C-27CD-4B9F-A625-BC0FB6EE7C72}_is1') then begin
    Result := CustomMessage('ExistingInstallation');
    if RegQueryStringValue(OtherRoot,
    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{C370682C-27CD-4B9F-A625-BC0FB6EE7C72}_is1',
    'InstallLocation', OtherPath) then Result := OtherPath;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if OppositeInstallation <> '' then
    Result := CustomMessage('OtherInstallMode');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Scope: String;
begin
  if CurStep = ssPostInstall then begin
    if IsAdminInstallMode then Scope := 'machine' else Scope := 'user';
    if not SaveStringToFile(ExpandConstant('{app}\installation.json'),
      '{"schema":1,"scope":"' + Scope + '"}' + #13#10, False) then
      RaiseException(CustomMessage('SaveInstallScopeFailed'));
  end;
end;
