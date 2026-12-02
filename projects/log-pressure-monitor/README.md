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

A changed file identity or a smaller file invalidates the growth calculation. Low free space still reports critical because that observation remains valid. Take a fresh baseline after rotation or truncation. Estimate quality depends on future growth and competing disk activity. Rotation followed by growth past the previous size between samples can go undetected if the underlying file identity is reused.

Outputs are JSON for an operator or a downstream integration. A completed assessment exits successfully regardless of status. Invalid inputs exit with status 2 and no success payload. The utility has no network access, credentials, automatic cleanup, scheduler, or notification delivery. Store operational snapshots according to your organization's policies. An integration would add process identity, consecutive observations, stale-sample detection, and a defined escalation path.

Tests cover the fixture and CLI, real local file metadata, critical headroom after rotation, truncation, stable files, invalid intervals, and invalid input.
