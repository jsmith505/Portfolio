#Requires -Version 7.6
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot
$report = New-TemporaryFile
$proposal = New-TemporaryFile
$badFixture = New-TemporaryFile

function Assert-Rejected([scriptblock]$Operation, [string]$Message) {
    $rejected = $false
    try { $null = & $Operation }
    catch {
        if ($Message -and $_.Exception.Message -cne $Message) { throw }
        $rejected = $true
    }
    if (!$rejected) { throw 'Expected the request to be rejected.' }
}

try {
    $comparison = @{
        Baseline = "$project/examples/baseline.json"
        Current = "$project/examples/current.json"
        PrivilegedGroupId = 'backup-operators'
    }
    & "$project/Compare-IdentityAccess.ps1" @comparison |
        Set-Content -LiteralPath $report.FullName -Encoding utf8
    $parameters = @{ Report = $report.FullName; AccountId = 'acct-10' }
    & "$project/ai-triage/Propose-IdentityReview.ps1" @parameters -Fixture "$project/ai-triage/fixture-response.json" |
        Set-Content -LiteralPath $proposal.FullName -Encoding utf8
    $data = Get-Content -LiteralPath $proposal.FullName -Raw | ConvertFrom-Json
    if ($data.status -ne 'pending_human_review' -or $data.source -ne 'fixture' -or
        $data.suggestedReview -ne 'verify_membership') { throw 'Unexpected triage proposal.' }

    $digest = (Get-FileHash -LiteralPath $proposal.FullName).Hash
    $confirm = @{ Proposal = $proposal.FullName; Sha256 = $digest; Decision = 'accept' }
    $receipt = & "$project/ai-triage/Confirm-IdentityReview.ps1" @confirm | ConvertFrom-Json
    if ($receipt.proposalSha256 -ne $digest -or $receipt.decision -ne 'accept') {
        throw 'Unexpected review receipt.'
    }
    $validReport = Get-Content -LiteralPath $report.FullName -Raw
    $validProposal = Get-Content -LiteralPath $proposal.FullName -Raw
    foreach ($version in @('"1"', 'true', '1.0', 'null')) {
        $validReport -replace '"schemaVersion":\s*1', ('"schemaVersion":' + $version) |
            Set-Content -LiteralPath $report.FullName -Encoding utf8
        Assert-Rejected {
            & "$project/ai-triage/Propose-IdentityReview.ps1" @parameters -Fixture "$project/ai-triage/fixture-response.json"
        } 'Expected a version 1 identity access review report.'

        $validProposal -replace '"schemaVersion":\s*1', ('"schemaVersion":' + $version) |
            Set-Content -LiteralPath $proposal.FullName -Encoding utf8
        $confirm.Sha256 = (Get-FileHash -LiteralPath $proposal.FullName).Hash
        Assert-Rejected {
            & "$project/ai-triage/Confirm-IdentityReview.ps1" @confirm
        } 'Expected a pending identity review proposal.'
    }
    Set-Content -LiteralPath $report.FullName -Value $validReport -NoNewline -Encoding utf8
    Set-Content -LiteralPath $proposal.FullName -Value $validProposal -NoNewline -Encoding utf8
    $confirm.Sha256 = (Get-FileHash -LiteralPath $proposal.FullName).Hash
    Add-Content -LiteralPath $proposal.FullName -Value ' '
    Assert-Rejected {
        & "$project/ai-triage/Confirm-IdentityReview.ps1" @confirm
    } 'Proposal changed. Review it again before recording a decision.'

    '{"review":"verify_both"}' | Set-Content -LiteralPath $badFixture.FullName -Encoding utf8
    & "$project/ai-triage/Propose-IdentityReview.ps1" @parameters -Fixture $badFixture.FullName |
        Set-Content -LiteralPath $proposal.FullName -Encoding utf8
    $mismatch = Get-Content -LiteralPath $proposal.FullName -Raw | ConvertFrom-Json
    if ($mismatch.requiredReview -cne 'verify_membership' -or $mismatch.matchesRequiredReview) {
        throw 'Expected a schema-valid recommendation to conflict with the required review.'
    }
    $confirm.Sha256 = (Get-FileHash -LiteralPath $proposal.FullName).Hash
    Assert-Rejected { & "$project/ai-triage/Confirm-IdentityReview.ps1" @confirm } 'The recommendation conflicts with the required review. Record a rejection.'
    $confirm.Decision = 'reject'
    $rejection = & "$project/ai-triage/Confirm-IdentityReview.ps1" @confirm | ConvertFrom-Json
    if ($rejection.decision -cne 'reject' -or $rejection.requiredReview -cne 'verify_membership') {
        throw 'The decision receipt did not preserve the required review.'
    }

    foreach ($invalid in @(
        '{"review":"disable_account"}',
        '{"review":"verify_membership","command":"perform_change"}',
        '{"review":["verify_membership"]}',
        '[{"review":"verify_membership"}]',
        'not-json'
    )) {
        Set-Content -LiteralPath $badFixture.FullName -Value $invalid
        Assert-Rejected { & "$project/ai-triage/Propose-IdentityReview.ps1" @parameters -Fixture $badFixture.FullName }
    }
    Assert-Rejected {
        & "$project/ai-triage/Propose-IdentityReview.ps1" @parameters -Model 'example:cloud'
    } 'Use a local model rather than a cloud model.'

    $parameters.AccountId = 'acct-50'
    Assert-Rejected {
        & "$project/ai-triage/Propose-IdentityReview.ps1" @parameters -Fixture "$project/ai-triage/fixture-response.json"
    }

    $parameters.AccountId = 'duplicate-flags'
    '{"schemaVersion":1,"changes":[{"accountId":"duplicate-flags","reviewReasons":["privileged_membership_added","privileged_membership_added"]}]}' |
        Set-Content -LiteralPath $report.FullName -Encoding utf8
    Assert-Rejected {
        & "$project/ai-triage/Propose-IdentityReview.ps1" @parameters -Fixture "$project/ai-triage/fixture-response.json"
    } 'The selected record has no valid review reasons.'
}
finally {
    Remove-Item -LiteralPath $report.FullName, $proposal.FullName, $badFixture.FullName
}

$requestCount = [ref]0
$transportFixture = {
    $requestCount.Value++
    switch ($requestCount.Value) {
        1 { @{ done = $true; response = '{"review":"verify_membership"}' } }
        2 { throw [System.Net.Http.HttpRequestException]::new('Fixture connection failure.') }
        3 { @{ done = $true; response = '{"review":"verify_account_lifecycle"}' } }
        4 { @{ done = $true; response = '{"review":"verify_membership"}' } }
        default { throw 'Unexpected extra model request.' }
    }
}.GetNewClosure()
Set-Item -Path function:Invoke-RestMethod -Value $transportFixture

$evaluationOutput = [Collections.Generic.List[string]]::new()
Assert-Rejected {
    & "$project/ai-triage/Evaluate-IdentityTriage.ps1" -Model 'fixture-local' |
        ForEach-Object { $evaluationOutput.Add($_) }
} 'At least one local model request failed. Review the per-case results.'
$evaluation = ($evaluationOutput -join "`n") | ConvertFrom-Json
if ($requestCount.Value -ne 4 -or $evaluation.matched -ne 2 -or $evaluation.total -ne 4 -or
    $evaluation.transportFailures -ne 1 -or ($evaluation.cases.status -join ',') -cne 'matched,transport_error,matched,mismatch' -or
    $null -ne $evaluation.cases[1].actual -or $evaluation.cases[1].message -match 'Fixture connection failure') {
    throw "Unexpected evaluation after a transport failure. Requests: $($requestCount.Value). Output: $evaluationOutput"
}

'Identity triage checks passed.'
