# Human-reviewed identity triage

This optional local prototype proposes which checks a reviewer should perform after the identity comparison flags a change. It passes only validated reason codes to the model. The model can choose from three review recommendations. The proposal shows both the model recommendation and the review required by deterministic rules. A person records the decision. A conflicting recommendation can be rejected, and the approval command blocks accepting it. The workflow has no directory credentials or mechanisms to apply account changes.

## Run the offline example

Use a supported PowerShell 7.6 LTS release. This example runs without Ollama or directory credentials. Start in the identity access review project directory.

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

The fixture simulates a model response. With a local Ollama server and a downloaded model that supports structured output, substitute `-Model <local-model-name>` for the fixture argument. The adapter sends reason codes to a fixed loopback address, bypasses proxies, disables redirects, and sets a timeout. A malformed response or failed request stops proposal creation. The original report remains available for manual review. The proposal records its source, model name when applicable, and individual runtime.

The approval command compares the proposal bytes with the hash captured for the reviewed copy. This detects changes since the hash was captured. It does not establish the proposal's origin, the report's completeness, or who reviewed it. The reviewer inspects the report and proposal and records acceptance or rejection. The command independently derives the required check from the proposal's reason codes. The unsigned receipt grants no directory permissions. Changes would require a separate workflow with authenticated reviewers, authorization checks, and controlled audit records.

The offline suite covers the report-to-proposal-to-receipt flow, proposal changes after review, numeric schema versions, malformed model output, and an interrupted evaluation. The deterministic mapping is sufficient for these flags. The model adapter demonstrates how to evaluate suggestions while keeping required checks outside the model.

## Evaluate a local model

Configure the Ollama server to bind to `127.0.0.1:11434`. Set `OLLAMA_NO_CLOUD=1` in the server process environment, or set `disable_ollama_cloud` to `true` in the server configuration. Restart Ollama and confirm its logs show cloud features are disabled. Use a downloaded model with structured output. The loopback address confines the client connection. The server configuration and model selection determine whether inference stays local. See the [Ollama local settings](https://docs.ollama.com/faq).

Download the model once if needed, then evaluate it using synthetic cases. From the identity access review directory, run:

```powershell
ollama pull qwen2.5:1.5b
./ai-triage/Evaluate-IdentityTriage.ps1 -Model qwen2.5:1.5b
```

The evaluator writes JSON with totals and one status per case. A `mismatch` means the model gave a valid recommendation that differed from the expected check. A `transport_error` means the local request failed, so there was no recommendation to score. The evaluator continues after an individual request failure. Mismatches or request failures produce a nonzero exit status after the summary. A malformed model response or an inconsistency in the deterministic policy stops the run. The fixture tests run without a local model server.

## Observed results

On Windows CPU with Ollama 0.40.19 and cloud features disabled, Qwen2.5 0.5B matched one of four cases and Qwen2.5 1.5B matched three. The larger model recommended a membership-only review when a new grant and a re-enabled account required both checks. The approval command rejected the attempted acceptance, and an explicit rejection produced a receipt. A separate correctly classified case produced an acceptance receipt. These four synthetic cases verify the model integration and approval boundary. They are too few to estimate broader model quality.
