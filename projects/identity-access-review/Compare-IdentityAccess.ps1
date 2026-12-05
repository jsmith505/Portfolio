#Requires -Version 7.6
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Baseline,
    [Parameter(Mandatory)][string]$Current,
    [Parameter(Mandatory)][string[]]$PrivilegedGroupId
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Read-Snapshot([string]$Path) {
    $snapshot = Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json -AsHashtable -NoEnumerate
    if ($snapshot -isnot [System.Collections.IDictionary] -or
        ($snapshot['schemaVersion'] -isnot [long] -and $snapshot['schemaVersion'] -isnot [int]) -or
        $snapshot['schemaVersion'] -ne 1 -or $snapshot['accounts'] -isnot [array]) {
        throw 'Expected a version 1 snapshot with an accounts array.'
    }

    $accountsById = @{}
    foreach ($account in $snapshot.accounts) {
        if ($account -isnot [System.Collections.IDictionary] -or
            $account['id'] -isnot [string] -or $account.id -notmatch '^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$' -or
            $account['enabled'] -isnot [bool] -or $account['groups'] -isnot [array]) {
            throw 'Invalid account record in snapshot.'
        }
        if ($accountsById.ContainsKey($account.id)) { throw 'Duplicate account ID in snapshot.' }

        foreach ($group in $account.groups) {
            if ($group -isnot [string] -or $group -notmatch '^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$') {
                throw 'Invalid group ID in snapshot.'
            }
        }
        $accountsById[$account.id] = @{
            enabled = $account.enabled
            groups = @($account.groups | ForEach-Object { $_.ToLowerInvariant() } | Sort-Object -Unique)
        }
    }

    return $accountsById
}

foreach ($group in $PrivilegedGroupId) {
    if ($group -notmatch '^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$') { throw 'Invalid privileged group ID.' }
}

$before = Read-Snapshot $Baseline
$after = Read-Snapshot $Current
$accountIds = @($before.Keys) + @($after.Keys)
$changes = foreach ($id in ($accountIds | ForEach-Object { $_.ToLowerInvariant() } | Sort-Object -Unique)) {
    $oldAccount = $before[$id]
    $newAccount = $after[$id]
    $oldGroups = @()
    $newGroups = @()
    if ($oldAccount) { $oldGroups = $oldAccount.groups }
    if ($newAccount) { $newGroups = $newAccount.groups }

    $added = @($newGroups | Where-Object { $_ -notin $oldGroups })
    $removed = @($oldGroups | Where-Object { $_ -notin $newGroups })
    $privileged = @($newGroups | Where-Object { $_ -in $PrivilegedGroupId })
    $newPrivilege = @($added | Where-Object { $_ -in $PrivilegedGroupId })

    $status = 'changed'
    if (-not $oldAccount) { $status = 'added' }
    elseif (-not $newAccount) { $status = 'removed' }
    elseif ($oldAccount.enabled -eq $newAccount.enabled -and !$added.Count -and !$removed.Count) { continue }

    $reasons = @()
    if ($newAccount -and !$newAccount.enabled -and $privileged.Count) {
        $reasons += 'disabled_account_has_privileged_membership'
    }
    if ($newAccount -and $newAccount.enabled -and $newPrivilege.Count) {
        $reasons += 'privileged_membership_added'
    }
    if ($oldAccount -and $newAccount -and !$oldAccount.enabled -and $newAccount.enabled -and $privileged.Count) {
        $reasons += 'privileged_account_reenabled'
    }

    [ordered]@{
        accountId = $id
        status = $status
        enabledBefore = if ($oldAccount) { $oldAccount.enabled }
        enabledAfter = if ($newAccount) { $newAccount.enabled }
        groupsAdded = $added
        groupsRemoved = $removed
        reviewReasons = $reasons
    }
}

[ordered]@{ schemaVersion = 1; changes = @($changes | Where-Object { $null -ne $_ }) } |
    ConvertTo-Json -Depth 6
