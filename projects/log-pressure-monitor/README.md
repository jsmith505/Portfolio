# Log pressure monitor

Detect rapid log growth before it exhausts disk space. This local Python utility applies the threshold-based monitoring approach from earlier CloudWatch experiments to a production failure pattern I handled with AWS Lambda. The example snapshots use synthetic data.

## Run it

Use Python 3.11 or newer. The standard library is the only dependency. From this project directory:

```sh
python log_pressure.py assess examples/before.json examples/after.json
python -m unittest -v
```

The sample reports `watch` and `projected_space_exhaustion`. In the synthetic snapshots, the file grew by 64 MiB in 60 seconds and the volume had 3,780 seconds of projected space remaining at that rate.

To evaluate a local log, capture two samples using the same file path on the same host. Wait at least one second between captures:

```sh
python log_pressure.py capture sample.log > sample-before.json
python log_pressure.py capture sample.log > sample-after.json
python log_pressure.py assess sample-before.json sample-after.json
```

## How it works

Capture returns file size, filesystem identity, timestamp, and volume free space. It reads file metadata only. Assess compares snapshots, uses observed growth to estimate time remaining, and reports disk headroom independently. The default thresholds are 1 GiB free for critical status and a four-hour projection for watch status. Override them with `--critical-free-bytes` and `--warning-seconds`.

A changed file identity or a smaller file invalidates the growth calculation. Sample the same path on the same host at consistent intervals. Intervals longer than 24 hours, identical timestamps, and backward clock changes are rejected. The tool can miss rotation or truncation followed by regrowth between samples, particularly when the file ID is reused. Activity elsewhere on the volume can make a projection stale.

## Interpret the result

- `watch` with `projected_space_exhaustion` means the observed pace would exhaust the remaining space within the warning window if growth and competing disk activity held steady. Check the cause of the growth, the rest of the volume, and the next sample.
- `unknown` with `new_baseline_required` means a change in the file invalidated the comparison. Use the newer sample as the next baseline and check for rotation or truncation.
- `critical` with `low_disk_space` reports measured free space at or below the critical threshold. It takes priority even when there is no valid growth estimate. `healthy` means the supplied samples crossed neither threshold.

## Schedule a local check

This Linux example uses cron and `flock` to collect a sample every five minutes. Choose an absolute state path, create it with mode `0700`, and use a service account with permission to collect the log's metadata. Adjust the interpreter, project, and log paths for your host.

Save this as `/absolute/path/check-log-pressure.sh` and make it executable.

```sh
#!/bin/sh
set -eu
umask 077
state=/absolute/path/private-log-samples
monitor=/absolute/path/log-pressure-monitor/log_pressure.py
next=$(mktemp "$state/next.XXXXXX")
trap 'rm -f -- "$next"' EXIT
/usr/bin/python3 "$monitor" capture /absolute/path/application.log > "$next"
status=0
if [ -f "$state/previous.json" ]; then
    /usr/bin/python3 "$monitor" assess "$state/previous.json" "$next" || status=$?
fi
mv -f -- "$next" "$state/previous.json"
exit "$status"
```

```cron
*/5 * * * * /usr/bin/flock -n /absolute/path/private-log-samples/lock /absolute/path/check-log-pressure.sh
```

The first run saves a baseline and later runs emit assessment JSON. A failed capture leaves the previous sample intact. An invalid interval still refreshes the baseline and returns the error. Send stdout and stderr to your monitoring system or configured cron mail. Alert on the JSON status and errors.

Outputs are JSON for an operator or a downstream integration. A completed assessment exits successfully regardless of status. Invalid inputs exit with status 2 and no success payload. The utility has no network access, credentials, automatic cleanup, scheduler, or notification delivery. Store operational snapshots according to your organization's policies. An integration would add process identity, consecutive observations, stale-sample detection, and a defined escalation path.

Tests cover the fixture and CLI, real local file metadata, critical headroom after rotation, truncation, stable files, invalid intervals, and invalid input.
