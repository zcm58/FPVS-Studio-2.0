[Setup]
AppId=OpenFPVS.RecordingCompanion
AppName=FPVS Recording Companion
AppVersion=1.1.1
DefaultDirName={localappdata}\Programs\FPVS Recording Companion
PrivilegesRequired=lowest
SetupIconFile=recording-companion.ico
UninstallDisplayIcon={app}\RecordingCompanion.exe
OutputBaseFilename=FPVS-Recording-Companion-1.1.1-Setup
[Files]
Source: "{#BuildDir}\RecordingCompanion.exe"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{userprograms}\FPVS Recording Companion"; Filename: "{app}\RecordingCompanion.exe"
