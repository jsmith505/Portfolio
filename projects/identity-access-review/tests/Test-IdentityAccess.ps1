#Requires -Version 7.2
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot
$script = Join-Path $project 'Compare-IdentityAccess.ps1'
$baseline = Join-Path $project 'examples/baseline.json'
$current = Join-Path $project 'examples/current.json'

function Assert-Equal($Actual, $Expected, [string]$Name) {
    if ($Actual -cne $Expected) { throw "$Name failed. Expected $Expected, got $Actual." }
}

$report = & $script -Baseline $baseline -Current $current -PrivilegedGroupId backup-operators | ConvertFrom-Json
Assert-Equal $report.schemaVersion 1 'Report version'
Assert-Equal $report.changes.Count 5 'Change count'
Assert-Equal ($report.changes.accountId -join ',') 'acct-10,acct-20,acct-30,acct-40,acct-50' 'Stable order and IDs'
Assert-Equal ($report.changes[0].groupsAdded -join ',') 'backup-operators' 'Set difference'
Assert-Equal ($report.changes[0].reviewReasons -join ',') 'privileged_membership_added' 'Privilege grant'
Assert-Equal ($report.changes[1].reviewReasons -join ',') 'disabled_account_has_privileged_membership' 'Disabled privilege'
Assert-Equal $report.changes[2].status 'removed' 'Removed account'
Assert-Equal ($report.changes[2].groupsRemoved -join ',') 'staff' 'Removed groups'
Assert-Equal ($report.changes[3].reviewReasons -join ',') 'privileged_account_reenabled' 'Reenabled privilege'
Assert-Equal $report.changes[4].status 'added' 'Added account'
$unchanged = & $script -Baseline $current -Current $current -PrivilegedGroupId backup-operators | ConvertFrom-Json
Assert-Equal $unchanged.changes.Count 0 'Unchanged snapshot'

$invalid = New-TemporaryFile
try {
    foreach ($badSnapshot in @(
        '{"schemaVersion":1,"accounts":[{"id":"acct-1","enabled":true,"groups":[]},{"id":"ACCT-1","enabled":false,"groups":[]}]}',
        '{"schemaVersion":1,"accounts":[{"id":"acct-1","enabled":"false","groups":[]}]}',
        '{"schemaVersion":1,"accounts":{}}',
        '{"schemaVersion":1,"accounts":[{"id":"acct-1","enabled":true,"groups":[null]}]}',
        '{"schemaVersion":1.5,"accounts":[]}',
        '{"schemaVersion":"1","accounts":[]}',
        '['
    )) {
        Set-Content -LiteralPath $invalid.FullName -Value $badSnapshot
        $rejected = $false
        try { $null = & $script -Baseline $baseline -Current $invalid.FullName -PrivilegedGroupId backup-operators }
        catch { $rejected = $true }
        Assert-Equal $rejected $true 'Invalid snapshot rejected'
    }
}
finally { Remove-Item -LiteralPath $invalid.FullName }

'Identity access review checks passed.'
