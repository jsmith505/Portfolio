#Requires -Version 7.6
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Proposal,
    [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$Sha256,
    [Parameter(Mandatory)][ValidateSet('accept', 'reject')][string]$Decision
)
$ErrorActionPreference = 'Stop'
$bytes = [IO.File]::ReadAllBytes((Convert-Path -LiteralPath $Proposal))
$actual = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes))
if ($actual -ne $Sha256) { throw 'Proposal changed. Review it again before recording a decision.' }
$document = [Text.Encoding]::UTF8.GetString($bytes).TrimStart([char]0xFEFF) |
    ConvertFrom-Json -AsHashtable -NoEnumerate
if ($document -isnot [System.Collections.IDictionary] -or
    ($document['schemaVersion'] -isnot [int] -and $document['schemaVersion'] -isnot [long]) -or
    $document['schemaVersion'] -ne 1 -or
    $document['status'] -cne 'pending_human_review' -or
    $document['suggestedReview'] -isnot [string] -or
    $document['suggestedReview'] -cnotin @('verify_membership', 'verify_account_lifecycle', 'verify_both')) {
    throw 'Expected a pending identity review proposal.'
}

. "$PSScriptRoot/ReviewPolicy.ps1"
$requiredReview = Get-RequiredIdentityReview $document.reviewReasons
if ($Decision -eq 'accept' -and $document.suggestedReview -cne $requiredReview) {
    throw 'The recommendation conflicts with the required review. Record a rejection.'
}

[ordered]@{
    schemaVersion = 1
    proposalSha256 = $actual.ToLowerInvariant()
    suggestedReview = $document.suggestedReview
    requiredReview = $requiredReview
    decision = $Decision.ToLowerInvariant()
    recordedAtUtc = [DateTimeOffset]::UtcNow.ToString('o')
} | ConvertTo-Json
