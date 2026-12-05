# Identity access review

A local PowerShell lab for reviewing account and privilege changes between two directory snapshots. The idea came from an earlier PowerShell workflow that exported Active Directory group memberships to Excel for comparison. This version uses synthetic JSON fixtures and a repeatable, read-only comparison.

## Run the example

Use a supported PowerShell 7.6 LTS release. CI pins 7.6.10. No modules or directory connection are required. From this directory, run:

```powershell
pwsh -NoProfile -File ./Compare-IdentityAccess.ps1 -Baseline ./examples/baseline.json -Current ./examples/current.json -PrivilegedGroupId backup-operators
pwsh -NoProfile -File ./tests/Test-IdentityAccess.ps1
```

The examples use made-up account and group IDs. The current snapshot adds one account, removes another, disables an account that retains privileged membership, adds a privileged membership and re-enables a previously privileged account. The first finding includes:

```json
{
  "accountId": "acct-10",
  "status": "changed",
  "enabledBefore": true,
  "enabledAfter": true,
  "groupsAdded": ["backup-operators"],
  "groupsRemoved": [],
  "reviewReasons": ["privileged_membership_added"]
}
```

## Design and operation

Two versioned JSON snapshots enter a read-only comparison. Use stable account and group IDs from the same directory and collection scope. The script normalizes case, treats group memberships as sets and emits sorted JSON changes for human review or a downstream report. Supplying privileged group IDs explicitly makes that decision visible and testable. The script rejects malformed records or duplicate account IDs before emitting a report. Fix or recollect the input and rerun the comparison. It keeps no state and makes no network calls.

## Verify the exports

Use read-only access to run the same query for both exports. Collect every page and membership record. Treat access errors, throttling, skipped records, and pagination failures as incomplete collection. Keep separate export records with the UTC times, directory, collection scope, query or collector version, record counts, and completion status. Preserve the privileged group list used for the comparison. Valid JSON alone gives no evidence that collection completed.

## Scope

A partial snapshot can turn missing records into apparent removals or hide new privileges. Compare only complete exports from matching scopes, and confirm apparent removals at the source before taking action. The script compares supplied memberships. Resolving nested groups, effective access through role activation, or grants that expire between samples requires additional directory data. A full audit would also inventory privileges on unchanged accounts. Keep real exports and results in approved, restricted storage.

The [human-reviewed triage prototype](ai-triage/) adds a constrained model recommendation and a separate human decision using the same report.
