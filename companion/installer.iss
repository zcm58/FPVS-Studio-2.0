#define MainGuard AddBackslash(SourcePath) + "..\scripts\assert_installer_main.ps1"
#if Exec("powershell.exe", "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File """ + MainGuard + """") != 0
  #error Recording Companion installer compilation requires the release branch.
#endif
#define CompanionVersion GetStringFileInfo(BuildDir + "\RecordingCompanion.exe", "ProductVersion")
[Setup]
AppId=OpenFPVS.RecordingCompanion
AppName=FPVS Recording Companion
AppVersion={#CompanionVersion}
VersionInfoVersion={#CompanionVersion}
DisableReadyPage=no
DefaultDirName={localappdata}\Programs\FPVS Recording Companion
PrivilegesRequired=lowest
SetupIconFile=recording-companion.ico
UninstallDisplayIcon={app}\RecordingCompanion.exe
OutputBaseFilename=FPVS-Recording-Companion-{#CompanionVersion}-Setup
[Files]
Source: "{#BuildDir}\RecordingCompanion.exe"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{userprograms}\FPVS Recording Companion"; Filename: "{app}\RecordingCompanion.exe"
Name: "{userdesktop}\FPVS Recording Companion"; Filename: "{app}\RecordingCompanion.exe"
[Messages]
FinishedLabel=Open FPVS Recording Companion from your desktop. To keep it on the taskbar, right-click its running taskbar icon and choose Pin to taskbar.
[Code]
const
  CompanionKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenFPVS.RecordingCompanion_is1';

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  PreviousVersion, Uninstaller, Location: String;
  OldNumber, NewNumber: Int64;
  ExitCode: Integer;
begin
  Result := '';
  if not RegKeyExists(HKCU, CompanionKey) then exit;
  if not RegQueryStringValue(HKCU, CompanionKey, 'DisplayVersion', PreviousVersion) or
     not StrToVersion(PreviousVersion, OldNumber) or
     not StrToVersion('{#CompanionVersion}', NewNumber) then
  begin
    Result := 'Setup could not identify the installed Recording Companion version.';
    exit;
  end;
  if OldNumber = NewNumber then exit;
  if OldNumber > NewNumber then
  begin
    Result := 'A newer Recording Companion is already installed.';
    exit;
  end;
  Result := 'Close Recording Companion and retry. If the previous version cannot be removed, uninstall it from Windows Settings.';
  if not RegQueryStringValue(HKCU, CompanionKey, 'InstallLocation', Location) or
     not RegQueryStringValue(HKCU, CompanionKey, 'UninstallString', Uninstaller) then exit;
  Uninstaller := RemoveQuotes(Uninstaller);
  if (CompareText(ExtractFileDir(Uninstaller), RemoveBackslashUnlessRoot(Location)) <> 0) or
     not FileExists(Uninstaller) then exit;
  WizardForm.StatusLabel.Caption := 'Removing Recording Companion ' + PreviousVersion + '…';
  if not Exec(Uninstaller, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', Location,
              SW_HIDE, ewWaitUntilTerminated, ExitCode) then exit;
  if (ExitCode <> 0) or RegKeyExists(HKCU, CompanionKey) or
     FileExists(AddBackslash(Location) + 'RecordingCompanion.exe') then exit;
  Result := '';
end;

procedure CurPageChanged(CurPageID: Integer);
var
  PreviousVersion: String;
begin
  if (CurPageID = wpReady) and RegQueryStringValue(HKCU, CompanionKey,
      'DisplayVersion', PreviousVersion) then
  begin
    if PreviousVersion = '{#CompanionVersion}' then
    begin
      WizardForm.PageNameLabel.Caption := 'Reinstall FPVS Recording Companion';
      WizardForm.ReadyLabel.Caption := 'Recording Companion {#CompanionVersion} is already installed. Click Reinstall to replace its program files.';
      WizardForm.NextButton.Caption := '&Reinstall';
    end else begin
      WizardForm.PageNameLabel.Caption := 'Update FPVS Recording Companion';
      WizardForm.ReadyLabel.Caption := 'Recording Companion ' + PreviousVersion + ' is installed. Click Update to install version {#CompanionVersion}. Your pairing key will be kept.';
      WizardForm.NextButton.Caption := '&Update';
    end;
  end;
end;
