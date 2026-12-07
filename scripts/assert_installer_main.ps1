# Print the authorized source SHA for installer builds; no checkout or fetch.
param([string]$ExpectedSourceCommit)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'build_paths.ps1')
$branch = & git -C $repo symbolic-ref --quiet HEAD
if ($LASTEXITCODE -ne 0 -or $branch -cne 'refs/heads/main') {
    throw 'Build installers from an attached main checkout. Use build_exe.ps1 for development builds.'
}
$source = Get-CleanPackagingCommit -RepoRoot $repo
if (-not $source) {
    throw 'Installer builds require a clean working tree and index, including untracked source files.'
}
if ($ExpectedSourceCommit -and $source -cne $ExpectedSourceCommit) {
    throw 'The checked out source differs from the verified installer build commit.'
}
$origin = @(& git -C $repo remote get-url --all origin)
$canonical = '\A(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)zcm58/FPVS-Studio-2\.0(?:\.git)?/?\z'
if ($LASTEXITCODE -ne 0 -or $origin.Count -ne 1 -or $origin[0] -notmatch $canonical) {
    throw 'Installer builds require origin to identify github.com/zcm58/FPVS-Studio-2.0.'
}
if ($env:GITHUB_ACTIONS -or $env:GITHUB_REF) {
    if ($env:GITHUB_REPOSITORY -ine 'zcm58/FPVS-Studio-2.0' -or
        $env:GITHUB_REF -cne 'refs/heads/main' -or $env:GITHUB_SHA -cne $source) {
        throw 'GitHub Actions installer builds require the canonical main workflow ref and exact checkout SHA.'
    }
}
$tip = @(& git -C $repo ls-remote --exit-code --refs origin refs/heads/main)
if ($LASTEXITCODE -ne 0 -or $tip.Count -ne 1 -or $tip[0] -cne "$source`trefs/heads/main") {
    throw 'Installer source must match the current GitHub origin/main tip. Verify connectivity and update main.'
}
$source
