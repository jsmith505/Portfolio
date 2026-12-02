#Requires -Version 7.2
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
if ($document -isnot [System.Collections.IDictionary] -or $document['schemaVersion'] -ne 1 -or
    $document['status'] -cne 'pending_human_review' -or
    $document['suggestedReview'] -isnot [string] -or
    $document['suggestedReview'] -cnotin @('verify_membership', 'verify_account_lifecycle', 'verify_both')) {
    throw 'Expected a pending identity review proposal.'
}

[ordered]@{
    schemaVersion = 1
    proposalSha256 = $actual.ToLowerInvariant()
    suggestedReview = $document.suggestedReview
    decision = $Decision.ToLowerInvariant()
    recordedAtUtc = [DateTimeOffset]::UtcNow.ToString('o')
} | ConvertTo-Json
