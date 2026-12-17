param(
    [string]$InnoCompiler,
    [switch]$SkipSmoke,
    [switch]$PreRelease,
    [switch]$AllowVisibleGui,
    [string]$BuildLabel,
    [string[]]$BaselineInventory = @(),
    [string[]]$BaselineInventorySha256 = @()
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
if ($PreRelease) {
    if ($BuildLabel -or $SkipSmoke -or -not $AllowVisibleGui -or
        $BaselineInventory.Count -or $BaselineInventorySha256.Count) {
        throw 'Use -PreRelease -AllowVisibleGui without a custom label, patches or SkipSmoke.'
    }
    $previewGuard = Join-Path $PSScriptRoot 'assert_installer_preview.ps1'
    $sourceCommit = & $previewGuard
    $BuildLabel = "preview-" + $sourceCommit.Substring(0, 12)
} else {
    $sourceCommit = & (Join-Path $PSScriptRoot 'assert_installer_main.ps1')
}
. (Join-Path $PSScriptRoot "script_helpers.ps1")
. (Join-Path $PSScriptRoot "build_paths.ps1")
$BuildPaths = Get-PackagingBuildPaths -RepoRoot $RepoRoot -BuildLabel $BuildLabel
$bundleReceiptName = if ($PreRelease) { 'preview-bundle-source.json' } else { 'studio-bundle-source.json' }
$bundleReceipt = Join-Path $BuildPaths.WorkRoot $bundleReceiptName
$Python = Resolve-RepoPython -RepoRoot $RepoRoot
$SpecPath = Join-Path $RepoRoot "packaging\inno\fpvs_studio.iss"
$BundleRoot = $BuildPaths.BundleRoot
$BundleExePath = Join-Path $BundleRoot "FPVS Studio.exe"
$BundleInternalPath = Join-Path $BundleRoot "_internal"
$InstallerOutputDir = $BuildPaths.InstallerRoot
$SmokePackagedAppScript = Join-Path $PSScriptRoot "smoke_packaged_app.ps1"
$BuildUpdaterScript = Join-Path $PSScriptRoot "build_updater.ps1"
$InventoryScript = Join-Path $PSScriptRoot "build_installer_inventory.py"
$LegacyInventoryPath = Join-Path $RepoRoot "packaging\inventory\published-legacy-inventory.json"
$InventoryOutputDir = $BuildPaths.InventoryRoot
$DllAuditArguments = @(
    (Join-Path $PSScriptRoot "check_build_dll_origins.py"),
    "--studio-toc", $BuildPaths.StudioDllToc,
    "--updater-toc", $BuildPaths.UpdaterDllToc
)

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)]
        [string]$File,
        [string[]]$Arguments
    )

    & $File @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed with exit code ${LASTEXITCODE}: $File $($Arguments -join ' ')"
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

function Assert-BundleInput {
    if (-not (Test-Path -LiteralPath $BundleExePath)) {
        throw "Expected PyInstaller bundle was not found: $BundleExePath. Run .\scripts\build_exe.ps1 with the same BuildLabel first."
    }
    if (-not (Test-Path -LiteralPath $BundleInternalPath)) {
        throw "Expected PyInstaller bundle internals were not found: $BundleInternalPath"
    }

    $metadataDirs = @(
        Get-ChildItem -Path $BundleInternalPath -Directory -Filter "fpvs_studio-*.dist-info"
    )
    if ($metadataDirs.Count -ne 1) {
        throw "Expected exactly one bundled fpvs-studio dist-info directory; found $($metadataDirs.Count)."
    }

    $metadataPath = Join-Path $metadataDirs[0].FullName "METADATA"
    if (-not (Test-Path -LiteralPath $metadataPath)) {
        throw "Bundled fpvs-studio metadata was missing: $metadataPath"
    }
    $metadataVersion = Select-String -LiteralPath $metadataPath -Pattern '^Version: (.+)$' |
        Select-Object -First 1
    if ($null -eq $metadataVersion -or
        $metadataVersion.Matches[0].Groups[1].Value.Trim() -ne (Get-AppVersion)) {
        throw "The Studio bundle version does not match pyproject.toml; rebuild it before adding the updater."
    }
}

function Invoke-PackagedSmoke {
    if (-not (Test-Path -LiteralPath $SmokePackagedAppScript)) {
        throw "Packaged app smoke script was not found: $SmokePackagedAppScript"
    }
    & $SmokePackagedAppScript -ExePath $BundleExePath -AllowVisibleGui:$AllowVisibleGui
}

function Resolve-InnoCompiler {
    param([string]$ConfiguredPath)

    if ($ConfiguredPath) {
        if (-not (Test-Path -LiteralPath $ConfiguredPath)) {
            throw "Inno Setup compiler was not found at: $ConfiguredPath"
        }
        return (Resolve-Path -LiteralPath $ConfiguredPath).Path
    }

    if ($env:ISCC_EXE) {
        if (-not (Test-Path -LiteralPath $env:ISCC_EXE)) {
            throw "ISCC_EXE points to a missing file: $env:ISCC_EXE"
        }
        return (Resolve-Path -LiteralPath $env:ISCC_EXE).Path
    }

    $command = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
    if ($null -ne $command) {
        return $command.Source
    }

    $candidatePaths = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
        "${env:LOCALAPPDATA}\Programs\Inno Setup 6\ISCC.exe"
    )
    foreach ($candidatePath in $candidatePaths) {
        if ($candidatePath -and (Test-Path -LiteralPath $candidatePath)) {
            return (Resolve-Path -LiteralPath $candidatePath).Path
        }
    }

    $registryPaths = @(
        "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1",
        "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1",
        "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1"
    )
    foreach ($registryPath in $registryPaths) {
        $registration = Get-ItemProperty -LiteralPath $registryPath -ErrorAction SilentlyContinue
        if ($registration -and $registration.InstallLocation) {
            $candidatePath = Join-Path $registration.InstallLocation "ISCC.exe"
            if (Test-Path -LiteralPath $candidatePath) {
                return (Resolve-Path -LiteralPath $candidatePath).Path
            }
        }
    }

    throw (
        "Inno Setup compiler was not found. Install Inno Setup 6, add ISCC.exe to PATH, " +
        "set ISCC_EXE, or pass -InnoCompiler with the full ISCC.exe path."
    )
}

Push-Location $RepoRoot
try {
    if ($BaselineInventory.Count -ne $BaselineInventorySha256.Count) {
        throw "Supply one authenticated BaselineInventorySha256 for every BaselineInventory."
    }
    if (-not (Test-Path -LiteralPath $SpecPath)) {
        throw "Inno Setup script was not found: $SpecPath"
    }
    if (Test-Path -LiteralPath $BuildPaths.DllAuditReceipt -PathType Leaf) {
        Remove-Item -LiteralPath $BuildPaths.DllAuditReceipt -Force
    }
    Assert-BundleInput
    $receiptName = if ($PreRelease) { 'preview-source.json' } else { 'installer-source.json' }
    $sourceReceipt = Join-Path $InventoryOutputDir $receiptName
    Clear-PackagingSourceReceipt -RepoRoot $RepoRoot -Directory $InventoryOutputDir -Name $receiptName
    if (-not (Test-Path -LiteralPath $bundleReceipt -PathType Leaf) -or
        (Get-Content -Raw -LiteralPath $bundleReceipt | ConvertFrom-Json).source_commit -cne $sourceCommit) {
        if ($PreRelease) { throw 'Rebuild with build_exe.ps1 -PreRelease at this commit.' }
        throw 'Rebuild the Studio executable on clean main with build_exe.ps1 and the same BuildLabel.'
    }
    Write-Output "Building the independent FPVS Studio updater before final bundle inventory..."
    if ($PreRelease -and (Test-Path -LiteralPath (Join-Path $BundleRoot 'Updater'))) {
        throw 'Unexpected production updater in preview bundle. Rebuild the preview executable.'
    }
    & $BuildUpdaterScript -BuildLabel $BuildLabel -AllowVisibleGui:$AllowVisibleGui -AuditOnly:$PreRelease
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed with exit code ${LASTEXITCODE}: $BuildUpdaterScript"
    }
    Invoke-Native -File $Python -Arguments $DllAuditArguments
    $dllTocPaths = @($BuildPaths.StudioDllToc, $BuildPaths.UpdaterDllToc)
    $auditedTocHashes = @(Get-FileHash -LiteralPath $dllTocPaths -Algorithm SHA256)
    if (-not $SkipSmoke) {
        Write-Output "Running packaged app smoke check before installer build..."
        Invoke-PackagedSmoke
        if ($PreRelease) {
            $report = Get-Content -Raw -LiteralPath (Join-Path $RepoRoot '.tmp\packaged-smoke-report.json') | ConvertFrom-Json
            if ($report.preview -ne $true -or $report.ok -ne $true -or $report.app_version -cne (Get-AppVersion)) {
                throw 'Expected a verified Preview executable for this version.'
            }
        }
    }

    $appVersion = Get-AppVersion
    Invoke-Native -File $Python -Arguments @(
        $InventoryScript,
        "--bundle-root", $BundleRoot,
        "--app-version", $appVersion,
        "--legacy-inventory", $LegacyInventoryPath,
        "--output-dir", $InventoryOutputDir
    )
    $sourceTool = Join-Path $PSScriptRoot 'installer_build_source.py'
    $targetManifest = Join-Path $InventoryOutputDir 'current-owned-files.txt'
    Invoke-Native -File $Python -Arguments @(
        $sourceTool, 'verify-bundle', $bundleReceipt, $sourceCommit, $appVersion, $targetManifest
    )
    $isccPath = Resolve-InnoCompiler -ConfiguredPath $InnoCompiler
    Remove-PackagingOutput -RepoRoot $RepoRoot -TargetPath $InstallerOutputDir
    New-Item -ItemType Directory -Force -Path $InstallerOutputDir | Out-Null

    if ($PreRelease) {
        $previewName = "FPVS-Studio-Preview-$appVersion-" + $sourceCommit.Substring(0, 12)
        $previewExe = Join-Path $InstallerOutputDir "$previewName.exe"
        Invoke-Native -File $isccPath -Arguments @(
            "/DStudioPreview=1", "/DInstallerSourceCommit=$sourceCommit",
            "/DAppVersion=$appVersion", "/DBundleRoot=$BundleRoot",
            "/DOwnedInventoryRoot=$InventoryOutputDir",
            "/O$InstallerOutputDir", "/F$previewName", $SpecPath
        )
        $finalTocHashes = @(Get-FileHash -LiteralPath $dllTocPaths -Algorithm SHA256)
        if (Compare-Object $auditedTocHashes $finalTocHashes -Property Path,Hash) {
            throw 'Native audit inputs changed during preview compilation.'
        }
        Invoke-Native -File $Python -Arguments $DllAuditArguments
        $null = & $previewGuard -ExpectedSourceCommit $sourceCommit
        # No release manifest, patch, production build receipt or publishable setup name.
        $digest = (Get-FileHash -LiteralPath $previewExe -Algorithm SHA256).Hash.ToLowerInvariant()
        "$digest  $previewName.exe" | Set-Content -LiteralPath "$previewExe.sha256" -Encoding ASCII
        [ordered]@{
            channel = 'preview'
            version = $appVersion
            source_commit = $sourceCommit
            setup_sha256 = $digest
            target_inventory_sha256 = (Get-FileHash -LiteralPath $targetManifest -Algorithm SHA256).Hash
            studio_toc_sha256 = $auditedTocHashes[0].Hash
            updater_toc_sha256 = $auditedTocHashes[1].Hash
        } | ConvertTo-Json | Set-Content -LiteralPath $sourceReceipt -Encoding ASCII
        Write-Output "FPVS Studio Preview installer built successfully: $previewExe"
        return
    }

    Invoke-Native -File $isccPath -Arguments @(
        "/DInstallerSourceCommit=$sourceCommit",
        "/DAppVersion=$appVersion",
        "/DBundleRoot=$BundleRoot",
        "/DOwnedInventoryRoot=$InventoryOutputDir",
        "/O$InstallerOutputDir",
        "/FFPVS-Studio-Setup-$appVersion",
        $SpecPath
    )

    $installerPath = Join-Path $InstallerOutputDir "FPVS-Studio-Setup-$appVersion.exe"
    if (-not (Test-Path -LiteralPath $installerPath)) {
        throw "Expected installer was not created: $installerPath"
    }

    $patchScript = Join-Path $PSScriptRoot "build_patch.py"
    $patchBuilds = @()
    for ($index = 0; $index -lt $BaselineInventory.Count; $index++) {
        $patchRoot = Join-Path $InventoryOutputDir "patch-$index"
        Remove-PackagingOutput -RepoRoot $RepoRoot -TargetPath $patchRoot
        Invoke-Native -File $Python -Arguments @(
            $patchScript, "prepare",
            "--baseline-inventory", ([System.IO.Path]::GetFullPath($BaselineInventory[$index])),
            "--source-inventory-sha256", $BaselineInventorySha256[$index],
            "--bundle-root", $BundleRoot,
            "--target-inventory", (Join-Path $InventoryOutputDir "current-owned-files.txt"),
            "--target-version", $appVersion,
            "--output-dir", $patchRoot
        )
        $patchBuild = Join-Path $patchRoot "patch-build.json"
        $patch = Get-Content -LiteralPath $patchBuild -Raw | ConvertFrom-Json
        Invoke-Native -File $isccPath -Arguments @(
            "/DInstallerSourceCommit=$sourceCommit",
            "/DAppVersion=$appVersion",
            "/DBundleRoot=$BundleRoot",
            "/DOwnedInventoryRoot=$InventoryOutputDir",
            "/DPatchFromVersion=$($patch.from_version)",
            "/DPatchRoot=$patchRoot",
            "/DPatchSourceSHA256=$($patch.source_inventory_sha256)",
            "/DPatchTargetSHA256=$($patch.target_inventory_sha256)",
            "/DPatchTransactionSHA256=$($patch.transaction_sha256)",
            "/O$InstallerOutputDir",
            "/F$([System.IO.Path]::GetFileNameWithoutExtension($patch.asset_name))",
            $SpecPath
        )
        $patchBuilds += $patchBuild
    }
    $manifestArguments = @(
        $patchScript, "manifest", "--target-version", $appVersion,
        "--installer-dir", $InstallerOutputDir
    )
    foreach ($patchBuild in $patchBuilds) {
        $manifestArguments += @("--patch-build", $patchBuild)
    }
    Invoke-Native -File $Python -Arguments $manifestArguments
    $finalTocHashes = @(Get-FileHash -LiteralPath $dllTocPaths -Algorithm SHA256)
    if (Compare-Object $auditedTocHashes $finalTocHashes -Property Path,Hash) {
        throw "PyInstaller native origin tables changed during installer compilation. Rebuild the installer."
    }
    Invoke-Native -File $Python -Arguments ($DllAuditArguments + @(
        "--installer-dir", $InstallerOutputDir,
        "--write-receipt", $BuildPaths.DllAuditReceipt
    ))
    if ((& (Join-Path $PSScriptRoot 'assert_installer_main.ps1')) -cne $sourceCommit) {
        throw 'Installer source changed during compilation. Rebuild from clean main.'
    }
    Invoke-Native -File $Python -Arguments @(
        $sourceTool, 'record-installer', $sourceReceipt, $sourceCommit, $appVersion,
        $targetManifest, $BuildPaths.DllAuditReceipt
    )

    Write-Output ""
    Write-Output "FPVS Studio installer built successfully:"
    Write-Output "  $installerPath"
}
finally {
    Pop-Location
}
