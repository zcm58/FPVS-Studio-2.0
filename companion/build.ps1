param(
    [string]$OutputDirectory = "$env:LOCALAPPDATA/FPVS-QA/recording-companion",
    [string]$InnoCompiler = "$env:LOCALAPPDATA/Programs/Inno/ISCC.exe",
    [switch]$ExecutableOnly
)
$ErrorActionPreference = "Stop"
if (-not $ExecutableOnly) {
    & (Join-Path $PSScriptRoot "../scripts/assert_installer_main.ps1") | Out-Null
}
$build = (New-Item -ItemType Directory -Force $OutputDirectory).FullName
$compiler = "$env:WINDIR/Microsoft.NET/Framework64/v4.0.30319/csc.exe"
& $compiler /nologo /target:winexe /reference:System.Web.Extensions.dll /optimize+ "/win32icon:$PSScriptRoot\recording-companion.ico" "/out:$build\RecordingCompanion.exe" "$PSScriptRoot\Recording.cs" "$PSScriptRoot\BrainVisionHeader.cs" "$PSScriptRoot\Window.cs"
if ($LASTEXITCODE -ne 0) { throw "Companion compilation failed." }
if ($ExecutableOnly) { return }
& $InnoCompiler /Qp "/DBuildDir=$build" "/O$build" "$PSScriptRoot\installer.iss"
if ($LASTEXITCODE -ne 0) { throw "Companion installer compilation failed." }
