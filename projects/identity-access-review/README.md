# Identity access review

A local PowerShell lab for reviewing account and privilege changes between two directory snapshots. It extends the earlier [Active Directory group reporting script](https://github.com/jsmith505/Portfolio/blob/jsmith505-touchstone/Scripts/ad-user-permissions.ps1), which exported group membership to Excel for comparison.

## Run the example

PowerShell 7.2 or newer is the only dependency. From this directory:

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

## Scope

This lab compares supplied membership data. A live collector needs read-only directory permissions, pagination, stable IDs, proof that both collections completed, and secure storage for the snapshots. Nested groups, privileged role activation and time-based access need separate resolution. Review flags apply to changed records. A full audit would also inventory existing privileges on unchanged accounts. Confirm apparent removals against the source before taking action.

The [human-reviewed triage prototype](ai-triage/) adds a constrained model recommendation and a separate human decision using the same report.
