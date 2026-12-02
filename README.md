# Justin Smith's engineering portfolio

Cloud infrastructure, identity security, and automation projects. Each project includes setup instructions, reproducible tests, and the limits of what those tests verify.

| Project | What to review |
| --- | --- |
| [Secure artifact storage](projects/secure-artifact-storage/) | AWS S3 controls managed with Terraform. Mocked provider tests check bucket hardening and IAM policy scope. |
| [Identity access review](projects/identity-access-review/) | PowerShell compares directory snapshots and flags privileged access changes using synthetic fixtures. |
| [Log pressure monitor](projects/log-pressure-monitor/) | Python CLI captures local file metadata, assesses disk pressure, and detects when rotation invalidates an estimate. |
| [Human-reviewed identity triage](projects/identity-access-review/ai-triage/) | A local prototype validates a constrained model recommendation and records a human decision. Includes an offline demo and real local-model evaluation. |

[Portfolio website](https://jsmith505.github.io/Portfolio/) · [GitHub profile](https://github.com/jsmith505)
