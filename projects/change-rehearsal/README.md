# Infrastructure change rehearsal

Review and test a Caddy proxy change on an isolated instance before promoting the same configuration through a team's release process.

An operator can validate a proxy configuration and get a clean readiness response while an application route has stopped working. This tool gives the operator a reviewable diff, checks the expected behavior before and after the change, and verifies recovery against the original behavior if the candidate fails.

[CLI source](rehearsal.py) · [Demo fixture](demo.py) · [Unit tests](test_rehearsal.py) · [Recorded demo](evidence/demo-report.json)

## Run the demo

Use standard Python 3.11 or newer and a Caddy 2 executable on PATH. No package installation, cloud account or privileged ports are required. The recorded live run used Python 3.13.9 and Caddy 2.11.9 on Windows. Download Caddy from its official release and verify the archive against the accompanying checksum file. The recorded Windows x64 archive matched its published SHA-512 checksum.

```text
python demo.py --output demo-run
python -m unittest -v
```

Choose a new output directory each time. To use an explicit executable, add `--caddy /path/to/caddy` to the demo. The demo starts Caddy and two small inventory backends on loopback and stops them when it finishes. It writes the candidate, reviewed diff, run records and Caddy logs inside the output directory.

| Scenario | Verified result |
| --- | --- |
| Route typo | Native validation and the conditional config update succeeded. Readiness returned 200, the inventory endpoint returned 404, and reloading the original configuration restored the expected response. |
| Healthy upstream switch | The inventory endpoint returned the new backend's revision. An explicit recovery restored the original revision. |
| Intervening change | The tool refused a stale review. A separate native update with a stale ETag returned HTTP 412. |

Inspect `demo-run/demo-report.json` for observed statuses and `demo-run/wrong-route-review.txt` for the configuration diff. Keep real configuration records private.

The recorded demo ran with the corrected plan validation. All 21 unit tests passed, including checks that a malformed plan or an altered admin configuration is rejected even when the supplied digest matches.

## Use it on another staging proxy

1. Start or identify a disposable Caddy instance with an explicit IPv4 loopback admin listener. Use the same Caddy build, modules, file paths and permissions as the instance where you rehearse. Take a separate backup and keep the instance's normal operating procedure available.
2. Prepare a complete native JSON config. If you normally edit a Caddyfile, use `caddy adapt --config Caddyfile --adapter caddyfile --pretty --validate` and save the JSON output as UTF-8. Keep the running admin settings exactly as they are. Use absolute paths for external assets.
3. Pick safe read-only HTTP routes on loopback. Include an application request whose response proves a behavior users rely on. Keep backends or test data stable while the check runs. Use a restricted directory for the plan, and avoid recording privileged data in probe URLs or expectation values.

Example manifest for an upstream switch. Adjust ports and expectations for your service.

```json
{
  "admin": "http://127.0.0.1:2019",
  "checks": [
    {
      "name": "readiness",
      "url": "http://127.0.0.1:8080/ready",
      "before": {"status": 200},
      "after": {"status": 200}
    },
    {
      "name": "inventory-message",
      "url": "http://127.0.0.1:8080/api/message",
      "before": {"status": 200, "json": {"revision": "v1"}},
      "after": {"status": 200, "json": {"revision": "v2"}}
    }
  ]
}
```

Run assessment, review the diff and checks, and pass the printed plan ID to the write command. Replace `REVIEWED_ID` with that hash in the following commands.

```text
python rehearsal.py assess --manifest checks.json --candidate candidate.json --run review-001
python rehearsal.py review --run review-001 --approve REVIEWED_ID
python rehearsal.py apply --run review-001 --approve REVIEWED_ID
```

Assessment leaves the service configuration intact. An apply attempt is single-use. If the baseline changed, assess again in a new directory. The apply result is saved to `review-001/attempt/result.json`.

| Exit | Meaning |
| --- | --- |
| 0 | The requested operation verified successfully. On apply, Caddy retained the candidate and passed the candidate checks. |
| 1 | An input or precondition blocked the operation, including an HTTP 412 conditional rejection. |
| 2 | The candidate failed or its write result was uncertain. The baseline configuration and behavior were verified. |
| 3 | A write or verification may be incomplete. Inspect Caddy and the attempt record. |

For a manual revert after a verified change, or to verify recovery after an interrupted run, first stop other changes and confirm that the original request has finished. Then run the recovery command.

```text
python rehearsal.py recover --run review-001 --approve REVIEWED_ID
```

This uses the saved baseline only if the running config matches the reviewed candidate. If the baseline is already present, it checks its behavior. A different config requires operator review. If the admin API is unreachable, use the service's normal recovery process and independently verify the affected behavior. Recovery attempts get separate records inside the attempt directory.

## Design decisions

- **Use the existing control plane.** Caddy provisions the candidate for native validation and exposes the active config through its admin API. The tool uses `PATCH /config/` with `If-Match` for both writes. Caddy rejects a stale ETag rather than overwriting an intervening change.
- **Bind the review to the write.** The plan ID covers the baseline, full candidate and before/after checks. Its digest detects changed inputs between review and execution. Review, apply and recovery also validate the plan's structure and require both configurations to preserve the same explicit loopback admin settings. Team authorization still belongs in the change process.
- **Verify recovery separately.** The restored config must match the snapshot and pass the original application checks. If a write times out with the baseline still visible, the tool reports uncertainty because the pending write could still finish. It records check names, status codes and outcomes without response bodies.
- **Keep the rehearsal reusable.** Probe expectations accept an exact HTTP status and optional exact values for named top-level JSON fields. Different routes, expected revisions and candidate configs use the same code. The demo is an independent fixture.

## Operating limits and maintenance

- Run against a trusted Caddy instance in an isolated staging environment. Caddy's loopback admin API has no authentication by default. The tool uses IPv4 loopback URLs, bypasses HTTP proxies, and does not follow redirects. This is a client boundary. The operator must review the candidate for non-loopback listeners, outbound activity, unsafe modules and file access. Caddy validation provisions modules and can have side effects.
- Coordinate a single change window. ETags guard each write. Probes and config changes are separate requests, so the run cannot establish transaction-wide isolation or detect a config that changes and returns to identical contents.
- Use deterministic GET probes. Body assertions support JSON objects and responses up to 2 MiB. Each HTTP operation uses a five-second socket timeout, and each check runs once. Include environment-specific readiness needs in the operator runbook. This does not measure load, asynchronous health or all user journeys.
- Recovery covers the Caddy config and checked HTTP behavior. External state, files and data require separate rollback procedures. Plan files include complete configs and probe expectations. Restrict their storage and retention under your own ACLs, especially on Windows where file permissions are inherited.
- After upgrading Caddy or Python, run the unit suite and the complete disposable demo. Recheck any differences in API status, ETags and configuration provisioning before using the tool on another instance.

## References

- Caddy native validation, adaptation and deployment APIs. [Command line](https://caddyserver.com/docs/command-line#caddy-validate) · [Conditional updates](https://caddyserver.com/docs/api#concurrent-config-changes) · [Tested release](https://github.com/caddyserver/caddy/releases/tag/v2.11.9)
- Progressive delivery checks and rollback policies for teams already deploying on Kubernetes. [Argo Rollouts analysis](https://argo-rollouts.readthedocs.io/en/stable/features/analysis/)
- Release engineering practices on repeatability, review and controlled deployment. [Google SRE](https://sre.google/sre-book/release-engineering/)
