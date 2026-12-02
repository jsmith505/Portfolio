# Human-reviewed identity triage

This optional local prototype proposes which checks a reviewer should perform after the identity comparison flags a change. It passes only validated reason codes to the model. The model can choose from three review recommendations. A person records the decision. The workflow has no directory credentials or mechanisms to apply account changes.

## Run the offline example

Start in the identity access review project directory. Use PowerShell 7.2 or newer.

```powershell
./Compare-IdentityAccess.ps1 -Baseline ./examples/baseline.json -Current ./examples/current.json -PrivilegedGroupId backup-operators |
    Set-Content ./report.json -Encoding utf8
./ai-triage/Propose-IdentityReview.ps1 -Report ./report.json -AccountId acct-10 -Fixture ./ai-triage/fixture-response.json |
    Set-Content ./proposal.json -Encoding utf8

$reviewedHash = (Get-FileHash ./proposal.json).Hash
Get-Content ./proposal.json
# Inspect the proposal before recording a decision.
./ai-triage/Confirm-IdentityReview.ps1 -Proposal ./proposal.json -Sha256 $reviewedHash -Decision accept
./tests/Test-IdentityTriage.ps1
```

The fixture simulates a model response. With a running local Ollama instance and a model installed that supports structured output, substitute `-Model <local-model-name>` for the fixture argument. The model call uses a fixed loopback address with no redirects and a timeout. A malformed response or connection failure stops proposal creation. The original report remains available for manual review. The proposal records the response source, model name when applicable and individual runtime.

The approval command checks the proposal bytes against the hash supplied by the reviewer and emits a receipt. It does not authenticate the reviewer or produce a signed audit trail. Store real reports only in approved locations.

The offline suite covers the report-to-proposal-to-receipt flow, proposal changes after review, and malformed or unsupported outputs. The optional Ollama path needs a separate integration check against a real model. For the sample rules, a deterministic mapping would be simpler to validate. The model adapter explores permission and validation boundaries for workflows with more inputs.
