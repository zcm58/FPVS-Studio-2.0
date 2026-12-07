#define AppName "FPVS Studio"
#ifndef AppVersion
#define AppVersion "0.0.0-dev"
#endif
#define AppPublisher "FPVS Studio"
#define AppExeName "FPVS Studio.exe"
#define UpdaterExeName "Updater\FPVS Studio Updater.exe"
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
#ifdef PatchFromVersion
DisableDirPage=yes
#endif
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=..\..\dist\installer
OutputBaseFilename=FPVS-Studio-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#AppExeName}
SetupIconFile=..\..\src\fpvs_studio\assets\fpvs-studio.ico
#ifdef IsLifecycleFixture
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
Name: "{group}\FPVS Studio Update & Repair"; Filename: "{app}\{#UpdaterExeName}"; WorkingDir: "{app}"; Check: UpdaterShortcutRequested
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon; Check: ShortcutsRequested

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent; Check: NormalLaunchRequested

[Code]
#include "owned_files.iss"
#include "updater_cache.iss"
#ifdef PatchFromVersion
#include "patch_upgrade.iss"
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
  WizardForm.StatusLabel.Caption := 'Installing FPVS Studio... ' + IntToStr(Percent) + '%';
  ProgressWindow := StrToInt64Def(ExpandConstant('{param:PROGRESSWND|0}'), 0);
  if ProgressWindow <> 0 then
    // WM_APP + 1; queued notification never waits for the updater UI.
    PostMessage(ProgressWindow, $8001, Percent, 0);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  try
#ifdef PatchFromVersion
    Result := PatchPrepare;
    if Result <> '' then
      Exit;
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
    if RelaunchRequested and (not WizardSilent) then
      if not Exec(OwnedTarget(ExpandConstant('{app}'), '{#AppExeName}'), '', ExpandConstant('{app}'),
        SW_SHOWNORMAL, ewNoWait, ResultCode) then
        Log('Application relaunch failed: ' + IntToStr(ResultCode));
  end;
end;

procedure DeinitializeSetup;
begin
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
