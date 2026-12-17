#ifdef StudioPreview
  #ifdef AppIdGuid
    #error Preview has a fixed identity and cannot be a fixture.
  #endif
  #ifdef PatchFromVersion
    #error Preview does not support patches.
  #endif
  #ifndef InstallerSourceCommit
    #error Use scripts/build_installer.ps1 -PreRelease for a preview build.
  #endif
  #define PreviewGuard AddBackslash(SourcePath) + "..\..\scripts\assert_installer_preview.ps1"
  #if Exec("powershell.exe", "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File """ + PreviewGuard + """ -ExpectedSourceCommit """ + InstallerSourceCommit + """") != 0
    #error Preview installer compilation requires clean integration source.
  #endif
  #define AppName "FPVS Studio Preview"
  #define AppIdGuid "D2AC0288-0D26-4CF1-A70A-EC02B245893F"
#else
  #define AppName "FPVS Studio"
#endif
#ifndef AppVersion
#define AppVersion "0.0.0-dev"
#endif
#define AppPublisher "FPVS Studio"
#define AppExeName "FPVS Studio.exe"
#define UpdaterExeName "Updater\FPVS Studio Updater.exe"
#ifndef StudioPreview
#ifndef AppIdGuid
  #define AppIdGuid "C0EAFB18-1DC5-4C77-8FDB-F6C1E7874694"
  #ifndef InstallerSourceCommit
    #error Use scripts/build_installer.ps1 to compile the verified main-branch Studio bundle.
  #endif
  #define MainGuard AddBackslash(SourcePath) + "..\..\scripts\assert_installer_main.ps1"
  #if Exec("powershell.exe", "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File """ + MainGuard + """ -ExpectedSourceCommit """ + InstallerSourceCommit + """") != 0
    #error Production installer compilation requires clean canonical GitHub main.
  #endif
#else
  // Only synthetic lifecycle fixtures override the application identity.
  #if LowerCase(AppIdGuid) == "c0eafb18-1dc5-4c77-8fdb-f6c1e7874694"
    #error A fixture must use a distinct application ID.
  #endif
  #define IsLifecycleFixture
#endif
#endif
#if VER < 0x06050000
  #error Inno Setup 6.5 or later is required for handle-bound SHA-256 cleanup.
#endif
#ifndef BundleRoot
  #define BundleRoot "..\..\dist\FPVS Studio"
#endif
#ifndef OwnedInventoryRoot
  #define OwnedInventoryRoot "..\..\build\installer-inventory"
#endif
#ifdef IsLifecycleFixture
  #define FixtureExe AddBackslash(BundleRoot) + AppExeName
  #if FileSize(FixtureExe) > 128
    #error Installer fixtures require an inert synthetic payload.
  #endif
  #define FixtureHandle FileOpen(FixtureExe)
  #define FixtureText FileRead(FixtureHandle)
  #expr FileClose(FixtureHandle)
  #if Copy(FixtureText, 1, 29) != "INERT NON-EXECUTABLE FIXTURE "
    #error Installer fixtures require an inert synthetic payload.
  #endif
#endif

[Setup]
AppId={{{#AppIdGuid}}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\{#AppName}
#ifdef StudioPreview
UsePreviousAppDir=no
DisableDirPage=yes
#else
#ifdef PatchFromVersion
DisableDirPage=yes
#endif
#endif
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=..\..\dist\installer
#ifdef StudioPreview
OutputBaseFilename=FPVS-Studio-Preview-{#AppVersion}
#else
OutputBaseFilename=FPVS-Studio-Setup-{#AppVersion}
#endif
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#AppExeName}
SetupIconFile=..\..\src\fpvs_studio\assets\fpvs-studio.ico
#if defined(IsLifecycleFixture) || defined(StudioPreview)
CloseApplications=no
#else
CloseApplications=yes
#endif
UninstallLogMode=append

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
#ifdef PatchFromVersion
Source: "{#PatchRoot}\payload\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#PatchRoot}\source-owned-files.txt"; Flags: dontcopy
Source: "{#PatchRoot}\patch-payload-files.txt"; Flags: dontcopy
Source: "{#PatchRoot}\patch-transaction.txt"; Flags: dontcopy
#else
Source: "{#BundleRoot}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif
Source: "{#OwnedInventoryRoot}\current-owned-files.txt"; DestDir: "{app}"; DestName: "fpvs-owned-files-v1.txt"; Flags: ignoreversion
Source: "{#OwnedInventoryRoot}\current-owned-files.txt"; Flags: dontcopy
Source: "{#OwnedInventoryRoot}\legacy-owned-files.txt"; Flags: dontcopy

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Check: ShortcutsRequested
Name: "{group}\{#AppName} Maintenance"; Filename: "{app}\{#UpdaterExeName}"; WorkingDir: "{app}"; Check: UpdaterShortcutRequested
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon; Check: ShortcutsRequested

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent; Check: NormalLaunchRequested

[Code]
#include "owned_files.iss"
#include "updater_cache.iss"
#ifdef PatchFromVersion
#include "patch_upgrade.iss"
#endif

#ifndef IsLifecycleFixture
// Pin this build's uninstaller and (for offline Preview repair) original setup.
procedure MaintenanceRecord;
var
  Key, Hash: String;
begin
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#AppIdGuid}}_is1';
  if not RegKeyExists(HKCU, Key) then
    Exit;
  RegDeleteValue(HKCU, Key, 'StudioUninstallSHA256');
  if OwnedHashFile(ExpandConstant('{uninstallexe}'), Hash) then
    RegWriteStringValue(HKCU, Key, 'StudioUninstallSHA256', Hash);
#ifdef StudioPreview
  RegDeleteValue(HKCU, Key, 'StudioSetupSHA256');
  if OwnedHashFile(ExpandConstant('{srcexe}'), Hash) then begin
    RegWriteStringValue(HKCU, Key, 'StudioSetupPath', ExpandConstant('{srcexe}'));
    RegWriteStringValue(HKCU, Key, 'StudioSetupSHA256', Hash);
  end;
#endif
end;

function MaintenanceCreate(Attributes: THandle; InitialOwner: Boolean; Name: String): THandle;
  external 'CreateMutexW@kernel32.dll stdcall';

var
  MaintenanceHandle: THandle;

procedure MaintenanceRelease;
begin
  if MaintenanceHandle <> 0 then begin
    OwnedCloseHandle(MaintenanceHandle);
    MaintenanceHandle := 0;
  end;
end;

function MaintenanceEnter: Boolean;
begin
  if MaintenanceHandle = 0 then begin
    MaintenanceHandle := MaintenanceCreate(0, False, 'Local\{#AppIdGuid}-Maintenance');
    if OwnedLastError = 183 then begin
      MaintenanceRelease;
      Result := False;
      Exit;
    end;
  end;
  Result := (MaintenanceHandle <> 0) and (not CheckForMutexes('Local\{#AppIdGuid}-Studio'));
  if not Result then
    MaintenanceRelease;
end;

function InitializeUninstall: Boolean;
begin
  Result := MaintenanceEnter;
  if not Result then
    MsgBox('Close {#AppName} and finish other maintenance before uninstalling.',
      mbError, MB_OK);
end;

// Only this installation's QSettings file. Never follow values stored in the INI.
function MaintenanceReset: Boolean;
var
  Root, Path: String;
  Guards: TOwnedHandles;
  Handle: THandle;
  Missing: Boolean;
  DeleteFlag: Byte;
begin
  Result := False;
  Root := ExpandConstant('{userappdata}\{#AppName}');
  Path := OwnedTarget(Root, '{#AppName}.ini');
  if not OwnedSafeInstallRoot(Root) then
    Exit;
  if not OwnedOpenRegular(Path, True, Handle, Guards, Missing) then begin
    Result := Missing;
    Exit;
  end;
  try
    DeleteFlag := 1;
    Result := OwnedSetDisposition(Handle, 4, DeleteFlag, 1);
  finally
    OwnedCloseHandle(Handle);
    OwnedReleaseGuards(Guards);
  end;
end;

procedure MaintenanceFinish;
begin
  if ExpandConstant('{param:STUDIOMAINTENANCE|0}') <> '1' then
    Exit;
  // Give the staged one-file loader a bounded opportunity to release its image.
  Sleep(750);
  if ExpandConstant('{param:RESETSTUDIO|0}') = '1' then
    if not MaintenanceReset then
      MsgBox('Studio was removed, but Windows could not safely reset your preferences. ' +
        'Your projects were kept.', mbError, MB_OK);
end;
#endif

function RelaunchRequested: Boolean; forward;

var
  InstallProgressStarted: Boolean;
  LastInstallPercent: Integer;

procedure CurInstallProgressChanged(CurProgress, MaxProgress: Integer);
var
  Percent: Integer;
  ProgressWindow: HWND;
begin
  if MaxProgress <= 0 then
    Exit;
  Percent := Round(100.0 * CurProgress / MaxProgress);
  if InstallProgressStarted and (Percent = LastInstallPercent) then
    Exit;
  InstallProgressStarted := True;
  LastInstallPercent := Percent;
  WizardForm.StatusLabel.Caption := 'Installing {#AppName}... ' + IntToStr(Percent) + '%';
  ProgressWindow := StrToInt64Def(ExpandConstant('{param:PROGRESSWND|0}'), 0);
  if ProgressWindow <> 0 then
    // WM_APP + 1; queued notification never waits for the updater UI.
    PostMessage(ProgressWindow, $8001, Percent, 0);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
#ifdef StudioPreview
var
  PreviewRoot, RegisteredRoot: String;
#endif
begin
  try
#ifdef StudioPreview
    // Disallow command-line redirection onto a production or unrelated installation.
    PreviewRoot := ExpandConstant('{localappdata}\Programs\FPVS Studio Preview');
    if (CompareText(RemoveBackslashUnlessRoot(ExpandConstant('{app}')), PreviewRoot) <> 0) or
       (RegQueryStringValue(HKCU,
          'Software\Microsoft\Windows\CurrentVersion\Uninstall\{C0EAFB18-1DC5-4C77-8FDB-F6C1E7874694}_is1',
          'InstallLocation', RegisteredRoot) and
          (CompareText(RemoveBackslashUnlessRoot(RegisteredRoot), PreviewRoot) = 0)) then begin
      Result := 'Studio Preview requires its own installation folder.';
      Exit;
    end;
#endif
#ifdef PatchFromVersion
    Result := PatchPrepare;
    if Result <> '' then
      Exit;
#endif
#ifndef IsLifecycleFixture
    if not MaintenanceEnter then begin
      Result := 'Finish any active experiment and close {#AppName} before continuing.';
      Exit;
    end;
#endif
    Result := OwnedPrepareUpgrade;
  except
    Result := 'Could not safely prepare the application upgrade: ' + GetExceptionMessage;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
#ifndef IsLifecycleFixture
  if CurStep = ssDone then begin
    try
      MaintenanceRecord;
    except
      Log('Maintenance registration failed: ' + GetExceptionMessage);
    end;
  end;
#endif
  // Inno has committed here. Relaunch only after obsolete metadata is reconciled.
  if CurStep = ssPostInstall then begin
#ifdef PatchFromVersion
    if not PatchVerifyInstalledTarget then
      Exit;
#endif
    try
      OwnedReconcileAfterSuccess;
    except
      Log('Ownership cleanup remains pending: ' + GetExceptionMessage);
    end;
#ifdef PatchFromVersion
    PatchFinish;
#else
    OwnedRemoveRecoveredPatchMarker;
#endif
#ifndef IsLifecycleFixture
    MaintenanceRelease;
#endif
    if RelaunchRequested and (not WizardSilent) then
      if not Exec(OwnedTarget(ExpandConstant('{app}'), '{#AppExeName}'), '', ExpandConstant('{app}'),
        SW_SHOWNORMAL, ewNoWait, ResultCode) then
        Log('Application relaunch failed: ' + IntToStr(ResultCode));
  end;
end;

procedure DeinitializeSetup;
begin
#ifndef IsLifecycleFixture
  MaintenanceRelease;
#endif
  OwnedDisposeState;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then begin
    try
      OwnedRemovePendingOnUninstall;
    except
      Log('Nonfatal ownership-journal uninstall cleanup error: ' + GetExceptionMessage);
    end;
    try
#ifndef IsLifecycleFixture
      MaintenanceFinish;
      UpdateCleanupCacheOnUninstall;
#endif
    except
      Log('Nonfatal update-cache uninstall cleanup error: ' + GetExceptionMessage);
    end;
  end;
end;

function RelaunchRequested: Boolean;
begin
  Result := (Pos('/RELAUNCH=1', Uppercase(GetCmdTail)) > 0) and
    (Pos('/NOLAUNCH=1', Uppercase(GetCmdTail)) = 0);
#ifdef PatchFromVersion
  Result := Result and (not PatchVerificationFailed);
#endif
end;

function NormalLaunchRequested: Boolean;
begin
  Result := (not RelaunchRequested) and
    (Pos('/NOLAUNCH=1', Uppercase(GetCmdTail)) = 0);
#ifdef PatchFromVersion
  Result := Result and (not PatchVerificationFailed);
#endif
end;

function ShortcutsRequested: Boolean;
begin
  Result := Pos('/NOSHORTCUTS=1', Uppercase(GetCmdTail)) = 0;
end;

function UpdaterShortcutRequested: Boolean;
begin
  Result := ShortcutsRequested and FileExists(ExpandConstant('{app}') + '\{#UpdaterExeName}');
end;
