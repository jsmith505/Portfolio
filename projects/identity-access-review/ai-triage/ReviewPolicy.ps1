function Get-RequiredIdentityReview($Reasons) {
    $membershipFlag = 'privileged_membership_added'
    $lifecycleFlags = @('disabled_account_has_privileged_membership', 'privileged_account_reenabled')
    $knownReasons = @($membershipFlag) + $lifecycleFlags
    if ($Reasons -isnot [array] -or $Reasons.Count -eq 0 -or $Reasons.Count -gt $knownReasons.Count -or
        @($Reasons | Select-Object -Unique).Count -ne $Reasons.Count -or
        @($Reasons | Where-Object { $_ -isnot [string] -or $_ -cnotin $knownReasons }).Count -gt 0) {
        throw 'The selected record has no valid review reasons.'
    }

    $membership = $Reasons -ccontains $membershipFlag
    $lifecycle = @($Reasons | Where-Object { $_ -cin $lifecycleFlags }).Count -gt 0
    if ($membership -and $lifecycle) { return 'verify_both' }
    if ($membership) { return 'verify_membership' }
    return 'verify_account_lifecycle'
}
