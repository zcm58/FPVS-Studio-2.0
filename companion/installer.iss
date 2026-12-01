[Setup]
AppId=OpenFPVS.RecordingCompanion
AppName=FPVS Recording Companion
AppVersion=1.0.0
DefaultDirName={localappdata}\Programs\FPVS Recording Companion
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\RecordingCompanion.exe
OutputBaseFilename=FPVS-Recording-Companion-1.0.0-Setup
[Files]
Source: "{#BuildDir}\RecordingCompanion.exe"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{userprograms}\FPVS Recording Companion"; Filename: "{app}\RecordingCompanion.exe"
