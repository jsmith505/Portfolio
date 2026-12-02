#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}$')][string]$Model
)

$ErrorActionPreference = 'Stop'
$cases = @(
    @{ id = 'new-membership'; flags = @('privileged_membership_added'); expected = 'verify_membership' }
    @{ id = 'disabled-account'; flags = @('disabled_account_has_privileged_membership'); expected = 'verify_account_lifecycle' }
    @{ id = 'reenabled-account'; flags = @('privileged_account_reenabled'); expected = 'verify_account_lifecycle' }
    @{ id = 'reenabled-with-grant'; flags = @('privileged_membership_added', 'privileged_account_reenabled'); expected = 'verify_both' }
)

$report = New-TemporaryFile
try {
    @{
        schemaVersion = 1
        changes = @($cases | ForEach-Object { @{ accountId = $_.id; reviewReasons = $_.flags } })
    } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $report.FullName -Encoding utf8

    $results = foreach ($scenario in $cases) {
        $proposal = & "$PSScriptRoot/Propose-IdentityReview.ps1" -Report $report.FullName -AccountId $scenario.id -Model $Model |
            ConvertFrom-Json
        if ($proposal.requiredReview -cne $scenario.expected -or
            $proposal.matchesRequiredReview -ne ($proposal.suggestedReview -ceq $scenario.expected)) {
            throw "Review policy outcome differed from the case definition: $($scenario.id)"
        }
        [ordered]@{
            case = $scenario.id
            expected = $scenario.expected
            actual = $proposal.suggestedReview
            matched = $proposal.status -ceq 'pending_human_review' -and $proposal.suggestedReview -ceq $scenario.expected
        }
    }
}
finally {
    Remove-Item -LiteralPath $report.FullName
}

$matched = @($results | Where-Object { $_.matched }).Count
[ordered]@{ model = $Model; matched = $matched; total = $cases.Count; cases = @($results) } |
    ConvertTo-Json -Depth 5
if ($matched -ne $cases.Count) {
    throw 'At least one model recommendation differed from the expected review.'
}
