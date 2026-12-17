param(
    [switch]$SkipInstall,
    [switch]$PreRelease,
    [string]$BuildLabel
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "script_helpers.ps1")
. (Join-Path $PSScriptRoot "build_paths.ps1")
. (Join-Path $PSScriptRoot "build_environment.ps1")
$sourceCommit = $null
$specOptions = @()
if ($PreRelease) {
    if ($BuildLabel) { throw 'Preview output is labeled automatically by commit.' }
    $sourceCommit = & (Join-Path $PSScriptRoot 'assert_installer_preview.ps1')
    $BuildLabel = "preview-" + $sourceCommit.Substring(0, 12)
    $specOptions = @('--', '--studio-preview')
}
$BuildPaths = Get-PackagingBuildPaths -RepoRoot $RepoRoot -BuildLabel $BuildLabel
$bundleReceiptName = if ($PreRelease) { 'preview-bundle-source.json' } else { 'studio-bundle-source.json' }
$bundleReceipt = Join-Path $BuildPaths.WorkRoot $bundleReceiptName
Clear-PackagingSourceReceipt -RepoRoot $RepoRoot -Directory $BuildPaths.WorkRoot -Name $bundleReceiptName
$Python = Resolve-RepoPython -RepoRoot $RepoRoot
# Development builds do not need a release inventory or a remote connection.
if (-not $PreRelease -and (Get-Command git -ErrorAction SilentlyContinue)) {
    $branch = & git -C $RepoRoot symbolic-ref --quiet HEAD
    if ($LASTEXITCODE -eq 0 -and $branch -ceq 'refs/heads/main') {
        $sourceCommit = Get-CleanPackagingCommit -RepoRoot $RepoRoot
    }
}

function Get-AppVersion {
    $pyprojectPath = Join-Path $RepoRoot "pyproject.toml"
    $versionLine = Select-String -Path $pyprojectPath -Pattern '^version = "([^"]+)"$' |
        Select-Object -First 1
    if ($null -eq $versionLine) {
        throw "Could not find [project] version in pyproject.toml."
    }
    return $versionLine.Matches[0].Groups[1].Value
}

function Assert-PackageMetadataVersion {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ExpectedVersion
    )

    $versionOutput = Invoke-NativeOutputChecked -File $Python -Arguments @(
        "-c",
        "import importlib.metadata as m, sys, fpvs_studio; sys.stdout.write(fpvs_studio.__version__ + '\n' + m.version('fpvs-studio') + '\n')"
    )
    $versions = @($versionOutput)
    if ($versions.Count -lt 2) {
        throw "Package metadata verification did not return both source and installed versions."
    }
    $sourceVersion = $versions[0].Trim()
    $metadataVersion = $versions[1].Trim()
    if ($sourceVersion -ne $ExpectedVersion -or $metadataVersion -ne $ExpectedVersion) {
        throw (
            "Package version drift before PyInstaller build. " +
            "pyproject.toml=$ExpectedVersion, fpvs_studio.__version__=$sourceVersion, " +
            "installed metadata=$metadataVersion. Re-run without -SkipInstall or refresh the environment."
        )
    }
}

function Assert-BundledPackageMetadataVersion {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ExpectedVersion
    )

    $bundleRoot = $BuildPaths.BundleRoot
    $metadataDirs = @(
        Get-ChildItem -Path $bundleRoot -Recurse -Directory -Filter "fpvs_studio-*.dist-info"
    )
    if ($metadataDirs.Count -ne 1) {
        throw "Expected exactly one bundled fpvs-studio dist-info directory; found $($metadataDirs.Count)."
    }
    $metadataPath = Join-Path $metadataDirs[0].FullName "METADATA"
    $versionLine = Select-String -Path $metadataPath -Pattern '^Version: (.+)$' |
        Select-Object -First 1
    if ($null -eq $versionLine) {
        throw "Bundled fpvs-studio metadata has no Version field: $metadataPath"
    }
    $metadataVersion = $versionLine.Matches[0].Groups[1].Value.Trim()
    if ($metadataVersion -ne $ExpectedVersion) {
        throw (
            "Bundled fpvs-studio metadata version drift. " +
            "pyproject.toml=$ExpectedVersion, bundled metadata=$metadataVersion."
        )
    }
}

Push-Location $RepoRoot
try {
    if (-not $SkipInstall) {
        Invoke-NativeChecked -File $Python -Arguments @(
            "-m",
            "pip",
            "install",
            "-e",
            ".[engine,packaging]"
        )
    }

    $appVersion = Get-AppVersion
    Assert-PackageMetadataVersion -ExpectedVersion $appVersion

    Remove-PackagingOutput -RepoRoot $RepoRoot -TargetPath $BuildPaths.WorkRoot
    Remove-PackagingOutput -RepoRoot $RepoRoot -TargetPath $BuildPaths.BundleRoot

    Invoke-PackagingPyInstaller -Python $Python -Arguments (@(
        "--noconfirm",
        "--clean",
        "--workpath",
        $BuildPaths.WorkRoot,
        "--distpath",
        $BuildPaths.DistRoot,
        "packaging\pyinstaller\fpvs_studio.spec"
    ) + $specOptions)

    $exePath = Join-Path $BuildPaths.BundleRoot "FPVS Studio.exe"
    if (-not (Test-Path -LiteralPath $exePath)) {
        throw "Expected packaged executable was not created: $exePath"
    }
    if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
        Invoke-NativeChecked -File $Python -Arguments @(
            (Join-Path $PSScriptRoot "check_build_dll_origins.py"),
            "--studio-toc", $BuildPaths.StudioDllToc
        )
    }
    Assert-BundledPackageMetadataVersion -ExpectedVersion $appVersion
    if ($PreRelease) {
        $null = & (Join-Path $PSScriptRoot 'assert_installer_preview.ps1') -ExpectedSourceCommit $sourceCommit
    }
    if ($sourceCommit -and $sourceCommit -ceq (Get-CleanPackagingCommit -RepoRoot $RepoRoot)) {
        Invoke-NativeChecked -File $Python -Arguments @(
            (Join-Path $PSScriptRoot 'installer_build_source.py'), 'record-bundle',
            $bundleReceipt, $sourceCommit, $appVersion, $BuildPaths.BundleRoot
        )
    }

    Write-Output ""
    Write-Output "FPVS Studio executable built successfully:"
    Write-Output "  $exePath"
}
finally {
    Pop-Location
}
