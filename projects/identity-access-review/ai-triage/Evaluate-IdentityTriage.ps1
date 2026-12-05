#Requires -Version 7.6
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
        try {
            $proposal = & "$PSScriptRoot/Propose-IdentityReview.ps1" -Report $report.FullName -AccountId $scenario.id -Model $Model |
                ConvertFrom-Json
        }
        catch {
            if (($_.FullyQualifiedErrorId -split ',', 2)[0] -ne 'LocalModelTransportError') { throw }
            [ordered]@{
                case = $scenario.id
                expected = $scenario.expected
                actual = $null
                matched = $false
                status = 'transport_error'
                message = $_.Exception.Message
            }
            continue
        }
        if ($proposal.requiredReview -cne $scenario.expected -or
            $proposal.matchesRequiredReview -ne ($proposal.suggestedReview -ceq $scenario.expected)) {
            throw "Review policy outcome differed from the case definition: $($scenario.id)"
        }
        $matchesExpected = $proposal.status -ceq 'pending_human_review' -and $proposal.suggestedReview -ceq $scenario.expected
        [ordered]@{
            case = $scenario.id
            expected = $scenario.expected
            actual = $proposal.suggestedReview
            matched = $matchesExpected
            status = if ($matchesExpected) { 'matched' } else { 'mismatch' }
        }
    }
}
finally {
    Remove-Item -LiteralPath $report.FullName
}

$matched = @($results | Where-Object { $_.matched }).Count
$transportFailures = @($results | Where-Object { $_.status -eq 'transport_error' }).Count
[ordered]@{
    model = $Model
    matched = $matched
    total = $cases.Count
    transportFailures = $transportFailures
    cases = @($results)
} |
    ConvertTo-Json -Depth 5
if ($transportFailures) {
    throw 'At least one local model request failed. Review the per-case results.'
}
if ($matched -ne $cases.Count) {
    throw 'At least one model recommendation differed from the expected review.'
}
