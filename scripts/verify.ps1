param(
    [string]$Scope,
    [ValidateSet("focused", "precommit", "full")]
    [string]$Tier = "focused",
    [ValidateRange(1, 2147483647)]
    [int]$Workers = 1,
    [ValidateRange(0, 2147483647)]
    [int]$Durations = 20,
    [switch]$List,
    [switch]$CheckConfig,
    [string[]]$QtFile,
    [string]$Match
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "script_helpers.ps1")
$Python = Resolve-RepoPython -RepoRoot $RepoRoot
if ($QtFile) {
    if ($CheckConfig -or $Scope -or $PSBoundParameters.ContainsKey("Tier") -or
        $PSBoundParameters.ContainsKey("Workers")) {
        throw "-QtFile selects a brief visible check. Use it separately from scope and tier checks."
    }
    $registry = Get-Content -LiteralPath (Join-Path $RepoRoot "tests/qt_test_files.txt")
    $files = foreach ($file in $QtFile) {
        $relative = $file.Replace([char]92, [char]47) -replace '^\./', ''
        if ($relative -cnotin $registry) {
            throw "Choose a registered Qt test module from tests/qt_test_files.txt: $file"
        }
        $relative
    }
    $qtArgs = @("-m", "pytest", "--allow-qt-tests", "-q", "--durations", $Durations.ToString())
    if ($Match) { $qtArgs += @("-k", $Match) }
    if ($List) { $qtArgs += "--collect-only" }
    if ($env:QT_QPA_PLATFORM -in @("offscreen", "minimal")) {
        throw "Run focused Qt checks on a visible desktop."
    }
    Push-Location $RepoRoot
    try {
        Invoke-NativeChecked -File $Python -Arguments ($qtArgs + @($files))
    }
    finally {
        Pop-Location
    }
    return
}
if ($Match) { throw "-Match requires -QtFile." }

$VerifyArgs = @((Join-Path $RepoRoot ".agents/scripts/verify.py"))
$VerifyArgs += @("--workers", $Workers.ToString(), "--durations", $Durations.ToString())

if ($CheckConfig -and ($List -or -not [string]::IsNullOrWhiteSpace($Scope))) {
    throw "-CheckConfig cannot be combined with -List or -Scope."
}
if ($CheckConfig) {
    $VerifyArgs += "--check-config"
}
elseif ($List -and [string]::IsNullOrWhiteSpace($Scope)) {
    $VerifyArgs += "--list"
}
else {
    if ([string]::IsNullOrWhiteSpace($Scope)) {
        throw "-Scope is required unless -CheckConfig is used."
    }
    $VerifyArgs += @("--scope", $Scope, "--tier", $Tier)
}
if ($List -and -not [string]::IsNullOrWhiteSpace($Scope)) {
    $VerifyArgs += "--list"
}

Push-Location $RepoRoot
try {
    Invoke-NativeChecked -File $Python -Arguments $VerifyArgs
}
finally {
    Pop-Location
}
