#Requires -Version 7.2
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot
$report = New-TemporaryFile
$proposal = New-TemporaryFile
$badFixture = New-TemporaryFile

function Assert-Rejected([scriptblock]$Operation) {
    $rejected = $false
    try { $null = & $Operation } catch { $rejected = $true }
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
    Add-Content -LiteralPath $proposal.FullName -Value ' '
    Assert-Rejected { & "$project/ai-triage/Confirm-IdentityReview.ps1" @confirm }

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
    $parameters.AccountId = 'acct-50'
    Assert-Rejected {
        & "$project/ai-triage/Propose-IdentityReview.ps1" @parameters -Fixture "$project/ai-triage/fixture-response.json"
    }
}
finally {
    Remove-Item -LiteralPath $report.FullName, $proposal.FullName, $badFixture.FullName
}

'Identity triage checks passed.'
