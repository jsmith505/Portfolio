"""Capture local log size and estimate whether its growth warrants a review."""

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import shutil
import stat
import sys
import time

MAX_INTERVAL_SECONDS = 86_400
DEFAULT_CRITICAL_FREE_BYTES = 2**30
DEFAULT_WARNING_SECONDS = 4 * 3600


@dataclass(frozen=True)
class Snapshot:
    captured_at: int
    device: int
    inode: int
    size_bytes: int
    free_bytes: int

    def __post_init__(self):
        if any(type(value) is not int or value < 0 for value in asdict(self).values()):
            raise ValueError("Snapshot fields must be nonnegative integers.")
        if not self.inode:
            raise ValueError("The filesystem did not supply a stable file identifier.")


def capture(path: Path) -> Snapshot:
    resolved = path.resolve(strict=True)
    entry = resolved.stat()
    if not stat.S_ISREG(entry.st_mode):
        raise ValueError("Capture requires a regular file.")
    return Snapshot(int(time.time()), entry.st_dev, entry.st_ino, entry.st_size,
                    shutil.disk_usage(resolved).free)


def assess(before: Snapshot, after: Snapshot, critical_free: int, warning_seconds: int) -> dict:
    if critical_free <= 0 or warning_seconds <= 0:
        raise ValueError("Thresholds must be positive.")
    elapsed = after.captured_at - before.captured_at
    if not 0 < elapsed <= MAX_INTERVAL_SECONDS:
        raise ValueError("Snapshots must be in chronological order, at most 24 hours apart.")

    observation = "comparable"
    growth = None
    seconds_remaining = None
    same_file = (before.device, before.inode) == (after.device, after.inode)
    if not same_file or after.size_bytes < before.size_bytes:
        observation = "log_changed"
    else:
        growth = after.size_bytes - before.size_bytes
        if growth:
            seconds_remaining = after.free_bytes * elapsed // growth

    if after.free_bytes <= critical_free:
        status, reason = "critical", "low_disk_space"
    elif observation == "log_changed":
        status, reason = "unknown", "new_baseline_required"
    elif seconds_remaining is not None and seconds_remaining <= warning_seconds:
        status, reason = "watch", "projected_space_exhaustion"
    else:
        status, reason = "healthy", "thresholds_not_reached"

    return {
        "status": status,
        "reason": reason,
        "observation": observation,
        "sample_interval_seconds": elapsed,
        "free_bytes": after.free_bytes,
        "log_growth_bytes": growth,
        "projected_seconds_remaining": seconds_remaining,
    }


def load_snapshot(path: Path) -> Snapshot:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("Snapshot must contain a JSON object.")
        return Snapshot(**data)
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid snapshot schema or values.") from exc


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("capture", help="capture a file and its volume's free bytes")
    collect.add_argument("log", type=Path)
    compare = commands.add_parser("assess", help="evaluate two saved snapshots")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path)
    compare.add_argument("--critical-free-bytes", type=int, default=DEFAULT_CRITICAL_FREE_BYTES)
    compare.add_argument("--warning-seconds", type=int, default=DEFAULT_WARNING_SECONDS)
    args = parser.parse_args(argv)

    try:
        if args.command == "capture":
            result = asdict(capture(args.log))
        else:
            result = assess(load_snapshot(args.before), load_snapshot(args.after),
                            args.critical_free_bytes, args.warning_seconds)
    except OSError as exc:
        parser.error(f"Could not access the requested file or volume ({exc.strerror or type(exc).__name__}).")
    except (RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
