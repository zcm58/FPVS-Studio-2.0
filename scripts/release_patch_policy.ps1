# Called after validating both stable version strings in the draft manifest.
function Test-StudioPatchRoute(
    [version]$Source,
    [version]$Target,
    [string]$InventorySha256
) {
    # Only the exact published 3.1.8 inventory is eligible across this boundary.
    if ($Source -eq [version]'3.1.8' -and $Target -eq [version]'3.2.2') {
        return $InventorySha256 -ceq '1309d1d56c9c0989025e7ae06ecfc549c060a557861e568cfc6dbabb05f20472'
    }
    $distance = $Target.Build - $Source.Build
    return ($Source.Major -eq $Target.Major -and $Source.Minor -eq $Target.Minor -and
        $distance -ge 1 -and $distance -le 5)
}
