# Human-reviewed identity triage

This optional local prototype proposes which checks a reviewer should perform after the identity comparison flags a change. It passes only validated reason codes to the model. The model can choose from three review recommendations. The proposal shows both the model recommendation and the review required by deterministic rules. A person records the decision. A conflicting recommendation can be rejected, and the approval command blocks accepting it. The workflow has no directory credentials or mechanisms to apply account changes.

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

The approval command checks the proposal bytes against the hash supplied by the reviewer, derives the required review from the reason codes, and emits a receipt for a valid decision. It does not authenticate the reviewer or produce a signed audit trail. Store real reports only in approved locations.

The offline suite covers the report-to-proposal-to-receipt flow, proposal changes after review, and malformed or unsupported outputs. The deterministic mapping is sufficient for these flags. The model adapter shows how to evaluate recommendations and keep the required review outside the model.

## Evaluate a local model

With Ollama listening on loopback and cloud features disabled, pull a small local model that supports structured output. From the identity access review directory:

```powershell
ollama pull qwen2.5:1.5b
./ai-triage/Evaluate-IdentityTriage.ps1 -Model qwen2.5:1.5b
```

The evaluator runs four synthetic cases and checks the review focus against expected results. It reports each outcome as JSON and fails if a recommendation differs. Use the fixture tests for offline verification. The loopback adapter rejects cloud-tagged names and assumes the Ollama server is configured for local inference. See the [Ollama local settings](https://docs.ollama.com/faq) for disabling cloud features.

## Observed results

On Windows CPU with Ollama 0.40.19 and cloud features disabled, Qwen2.5 0.5B matched one of four cases and Qwen2.5 1.5B matched three. The larger model recommended a membership-only review when a new grant and a re-enabled account required both checks. The approval command rejected the attempted acceptance, and an explicit rejection produced a receipt. A separate correctly classified case produced an acceptance receipt. These four synthetic cases verify the model integration and approval boundary. They are too few to estimate broader model quality.
