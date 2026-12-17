# Local qualification only. Production builds always use assert_installer_main.ps1.
param([string]$ExpectedSourceCommit)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'build_paths.ps1')
$branch = & git -C $repo symbolic-ref --quiet HEAD
if ($LASTEXITCODE -ne 0 -or $branch -cne 'refs/heads/codex/studio-4-integration' -or
    $env:GITHUB_ACTIONS -or $env:GITHUB_REF) {
    throw 'Preview builds require the local codex/studio-4-integration branch.'
}
$source = Get-CleanPackagingCommit -RepoRoot $repo
if (-not $source -or ($ExpectedSourceCommit -and $source -cne $ExpectedSourceCommit)) {
    throw 'Preview builds require a clean, unchanged integration commit.'
}
$source
