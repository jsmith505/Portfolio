#Requires -Version 7.6
[CmdletBinding(DefaultParameterSetName = 'LocalModel')]
param(
    [Parameter(Mandatory)][string]$Report,
    [Parameter(Mandatory)][string]$AccountId,
    [Parameter(Mandatory, ParameterSetName = 'LocalModel')]
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}$')][string]$Model,
    [Parameter(Mandatory, ParameterSetName = 'Fixture')][string]$Fixture
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

. "$PSScriptRoot/ReviewPolicy.ps1"
$choices = @('verify_membership', 'verify_account_lifecycle', 'verify_both')
$inputReport = Get-Content -LiteralPath $Report -Raw | ConvertFrom-Json -AsHashtable -NoEnumerate
if ($inputReport -isnot [System.Collections.IDictionary] -or
    ($inputReport['schemaVersion'] -isnot [int] -and $inputReport['schemaVersion'] -isnot [long]) -or
    $inputReport['schemaVersion'] -ne 1 -or $inputReport['changes'] -isnot [array]) {
    throw 'Expected a version 1 identity access review report.'
}
$records = @($inputReport.changes | Where-Object {
    $_ -is [System.Collections.IDictionary] -and $_['accountId'] -eq $AccountId
})
if ($records.Count -ne 1) { throw 'Expected one matching change record.' }
$reasons = $records[0]['reviewReasons']
$requiredReview = Get-RequiredIdentityReview $reasons

$watch = [Diagnostics.Stopwatch]::StartNew()
if ($PSCmdlet.ParameterSetName -eq 'Fixture') {
    $mode = 'fixture'
    $answer = Get-Content -LiteralPath $Fixture -Raw
}
else {
    $mode = 'ollama'
    if ($Model -match '(^|[-:])cloud$') { throw 'Use a local model rather than a cloud model.' }
    $request = @{
        model = $Model
        stream = $false
        format = @{
            type = 'object'
            properties = @{ review = @{ type = 'string'; enum = $choices } }
            required = @('review')
            additionalProperties = $false
        }
        options = @{ temperature = 0; num_predict = 48 }
        prompt = @"
Suggest a human review focus for these identity review flags.
A privileged_membership_added flag calls for a membership check.
A disabled_account_has_privileged_membership or privileged_account_reenabled flag calls for a lifecycle check.
When both checks apply, choose verify_both. When only one applies, choose verify_membership
or verify_account_lifecycle respectively. Return only the requested JSON.
Flags: $($reasons -join ', ')
"@
    }
    $http = @{
        Uri = 'http://127.0.0.1:11434/api/generate'
        Method = 'Post'
        NoProxy = $true
        MaximumRedirection = 0
        TimeoutSec = 45
        ContentType = 'application/json'
        Body = $request | ConvertTo-Json -Depth 7 -Compress
    }
    try {
        $response = Invoke-RestMethod @http
    }
    catch {
        $PSCmdlet.ThrowTerminatingError([System.Management.Automation.ErrorRecord]::new(
            [System.InvalidOperationException]::new('Local Ollama request failed. Use the original access review or retry when Ollama is available.'),
            'LocalModelTransportError', [System.Management.Automation.ErrorCategory]::ConnectionError, $null
        ))
    }
    if ($response.done -ne $true) { throw 'The local model response was incomplete. Use the original access review.' }
    $answer = $response.response
}
$watch.Stop()
if ($answer -isnot [string] -or $answer.Length -gt 256) { throw 'Invalid recommendation response.' }
$result = $answer | ConvertFrom-Json -AsHashtable -NoEnumerate
if ($result -isnot [System.Collections.IDictionary] -or $result.Count -ne 1 -or
    $result['review'] -isnot [string] -or $result['review'] -cnotin $choices) {
    throw 'Model output did not satisfy the recommendation schema.'
}

[ordered]@{
    schemaVersion = 1
    accountId = $records[0]['accountId']
    reviewReasons = $reasons
    suggestedReview = $result.review
    requiredReview = $requiredReview
    matchesRequiredReview = $result.review -ceq $requiredReview
    status = 'pending_human_review'
    source = $mode
    model = if ($mode -eq 'ollama') { $Model }
    elapsedMilliseconds = $watch.ElapsedMilliseconds
} | ConvertTo-Json -Depth 4
