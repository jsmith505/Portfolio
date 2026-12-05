"""Assess and rehearse a Caddy configuration change on an isolated instance."""

import argparse
from datetime import datetime, timezone
from difflib import unified_diff
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


OK, BLOCKED, RESTORED, ACTION_REQUIRED = 0, 1, 2, 3
LIMIT = 2 * 1024 * 1024
RECORD_LIMIT = 4 * LIMIT + 65536
TIMEOUT = 5
VALIDATION_TIMEOUT = 30


class RehearsalError(Exception):
    pass


class TransportError(RehearsalError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def reject_constant(_):
    raise ValueError("nonfinite JSON number")


def json_object(data, label):
    try:
        value = json.loads(data, object_pairs_hook=unique_keys, parse_constant=reject_constant)
        canonical(value)
    except (ValueError, OverflowError, RecursionError) as error:
        raise RehearsalError(f"{label} must be valid, unambiguous JSON") from error
    if not isinstance(value, dict):
        raise RehearsalError(f"{label} must contain a JSON object")
    return value


def read_object(path, label, limit=LIMIT):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise RehearsalError(f"{label} exceeds its size limit")
    return json_object(data, label)


def write_object(path, value):
    content = json.dumps(value, indent=2, allow_nan=False) + "\n"
    if len(content) > RECORD_LIMIT:
        raise RehearsalError("record exceeds its size limit")
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".write-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def local_url(value, *, admin=False):
    if not isinstance(value, str) or re.search(r"[^!-~]|[\\#]", value):
        raise RehearsalError("URLs must use printable ASCII without fragments")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError as error:
        raise RehearsalError("invalid URL") from error
    if (parts.scheme != "http" or not port or parts.netloc != f"127.0.0.1:{port}"):
        raise RehearsalError("URLs must use HTTP on 127.0.0.1 with an explicit port")
    if admin and value != f"http://{parts.netloc}":
        raise RehearsalError("the admin URL must be an origin without a path or query")
    return parts


def validate_manifest(manifest):
    if not isinstance(manifest, dict) or set(manifest) != {"admin", "checks"}:
        raise RehearsalError("manifest requires exactly admin and checks")
    admin = local_url(manifest["admin"], admin=True)
    checks = manifest["checks"]
    if not isinstance(checks, list) or not 1 <= len(checks) <= 20:
        raise RehearsalError("manifest requires between 1 and 20 checks")
    names = set()
    for check in checks:
        if not isinstance(check, dict) or set(check) != {"name", "url", "before", "after"}:
            raise RehearsalError("each check requires name, url, before and after")
        name = check["name"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name) or name in names:
            raise RehearsalError("check names must be unique and use 1 to 40 lowercase letters, digits or hyphens")
        names.add(name)
        if local_url(check["url"]).port == admin.port:
            raise RehearsalError("behavior checks must use a listener separate from the admin API")
        for phase in ("before", "after"):
            expected = check[phase]
            if (not isinstance(expected, dict) or set(expected) - {"status", "json"}
                    or type(expected.get("status")) is not int or not 200 <= expected["status"] <= 599):
                raise RehearsalError("each expectation requires an integer HTTP status between 200 and 599")
            if "json" in expected and (not isinstance(expected["json"], dict) or not expected["json"]):
                raise RehearsalError("the optional json expectation must be a nonempty object")


def validate_plan(plan):
    if set(plan) != {"version", "manifest", "before", "candidate"}:
        raise RehearsalError("plan requires exactly version, manifest, before and candidate")
    if type(plan["version"]) is not int or plan["version"] != 1:
        raise RehearsalError("unsupported plan format")
    manifest = plan["manifest"]
    validate_manifest(manifest)

    before, candidate = plan["before"], plan["candidate"]
    if not isinstance(before, dict) or not isinstance(candidate, dict):
        raise RehearsalError("baseline and candidate configurations must be JSON objects")
    admin = before.get("admin")
    expected_admin = urlsplit(manifest["admin"]).netloc
    if (not isinstance(admin, dict) or admin.get("listen") != expected_admin
            or admin.get("disabled", False) is not False
            or canonical(candidate.get("admin")) != canonical(admin)):
        raise RehearsalError("candidate must preserve the explicitly configured loopback admin endpoint and settings")
    if digest(before) == digest(candidate):
        raise RehearsalError("candidate is identical to the running configuration")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Caddy:
    def __init__(self, admin, binary="caddy"):
        self.admin = admin
        self.binary = binary
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, url, method="GET", data=None, headers=None):
        request = Request(url, data=data, headers=headers or {}, method=method)
        try:
            try:
                response = self.opener.open(request, timeout=TIMEOUT)
            except HTTPError as error:
                response = error
            with response:
                content = response.read(LIMIT + 1)
                if len(content) > LIMIT:
                    raise TransportError("HTTP response exceeds the size limit")
                return response.code, response.headers, content
        except (URLError, OSError, HTTPException, ValueError) as error:
            raise TransportError("HTTP request did not complete") from error

    def snapshot(self):
        status, headers, body = self.request(self.admin + "/config/")
        etag = headers.get("ETag")
        if status != 200 or not etag:
            raise RehearsalError(f"admin snapshot needs HTTP 200 and an ETag, got HTTP {status}")
        return json_object(body, "admin snapshot"), etag

    def replace(self, config, etag):
        status, _, _ = self.request(
            self.admin + "/config/", "PATCH", canonical(config),
            {"Content-Type": "application/json", "If-Match": etag},
        )
        return status

    def validate(self, config, directory):
        with tempfile.TemporaryDirectory(dir=directory) as temp:
            path = Path(temp) / "candidate.json"
            write_object(path, config)
            try:
                result = subprocess.run(
                    [self.binary, "validate", "--config", str(path.resolve())],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=VALIDATION_TIMEOUT, check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                raise RehearsalError("native Caddy validation could not run to completion") from error
            if result.returncode != 0:
                raise RehearsalError("native Caddy validation failed; run caddy validate locally for details")


def check_behavior(caddy, manifest, phase):
    observations = []
    for check in manifest["checks"]:
        expected = check[phase]
        result = {"check": check["name"], "expected_status": expected["status"]}
        try:
            status, _, body = caddy.request(check["url"])
        except TransportError:
            observations.append({**result, "result": "transport_error"})
            continue
        result["status"] = status
        if status != expected["status"]:
            result["result"] = "status_mismatch"
        elif "json" in expected:
            try:
                data = json_object(body, "probe body")
                subset = {key: data[key] for key in expected["json"]}
                result["result"] = "pass" if canonical(subset) == canonical(expected["json"]) else "body_mismatch"
            except (RehearsalError, KeyError):
                result["result"] = "body_mismatch"
        else:
            result["result"] = "pass"
        observations.append(result)
    return observations


def passed(observations):
    return all(item["result"] == "pass" for item in observations)


def assess(caddy, manifest, candidate, directory):
    validate_manifest(manifest)
    directory.mkdir(mode=0o700)
    before, tag = caddy.snapshot()
    plan = {"version": 1, "manifest": manifest, "before": before, "candidate": candidate}
    validate_plan(plan)
    caddy.validate(candidate, directory)
    observations = check_behavior(caddy, manifest, "before")
    write_object(directory / "assessment.json", {"baseline": observations})
    if not passed(observations) or caddy.snapshot()[1] != tag:
        raise RehearsalError("baseline verification failed or the configuration changed during assessment")
    write_object(directory / "plan.json", plan)
    return digest(plan)


def event(evidence, phase, **fields):
    evidence["events"].append({"phase": phase, **fields})


def restore(caddy, plan, evidence, *, uncertain=False):
    try:
        current, tag = caddy.snapshot()
        if digest(current) == digest(plan["candidate"]):
            status = caddy.replace(plan["before"], tag)
            event(evidence, "restore", status=status)
            if status != 200:
                return "restore_write_failed"
            current, tag = caddy.snapshot()
        elif uncertain and digest(current) == digest(plan["before"]):
            return "pending_write_unknown"
        else:
            event(evidence, "restore", write_needed=False)
        if digest(current) != digest(plan["before"]):
            return "unexpected_running_config"
        observations = check_behavior(caddy, plan["manifest"], "before")
        event(evidence, "restored_behavior", checks=observations)
        if passed(observations) and caddy.snapshot()[1] == tag:
            return "restored"
        return "restored_behavior_unverified"
    except RehearsalError as error:
        event(evidence, "restore_error", detail=str(error))
        return "restore_unverified"


def apply(caddy, plan, evidence):
    current, tag = caddy.snapshot()
    if digest(current) != digest(plan["before"]):
        return BLOCKED, "baseline_config_changed"
    observations = check_behavior(caddy, plan["manifest"], "before")
    event(evidence, "baseline", checks=observations)
    if not passed(observations):
        return BLOCKED, "baseline_behavior_failed"

    try:
        status = caddy.replace(plan["candidate"], tag)
    except TransportError:
        event(evidence, "apply", result="transport_error")
        outcome = restore(caddy, plan, evidence, uncertain=True)
        return (RESTORED if outcome == "restored" else ACTION_REQUIRED), outcome
    event(evidence, "apply", status=status)
    if status == 412:
        return BLOCKED, "conditional_write_rejected"
    if status == 200:
        try:
            observations = check_behavior(caddy, plan["manifest"], "after")
            event(evidence, "candidate_behavior", checks=observations)
            if passed(observations) and digest(caddy.snapshot()[0]) == digest(plan["candidate"]):
                return OK, "applied_and_verified"
        except RehearsalError as error:
            event(evidence, "candidate_error", detail=str(error))
    outcome = restore(caddy, plan, evidence)
    return (RESTORED if outcome == "restored" else ACTION_REQUIRED), outcome


def read_plan(directory, plan_id):
    plan = read_object(directory / "plan.json", "plan", RECORD_LIMIT)
    if not re.fullmatch(r"[0-9a-f]{64}", plan_id) or digest(plan) != plan_id:
        raise RehearsalError("plan does not match the reviewed SHA-256 ID")
    validate_plan(plan)
    return plan


def show_plan(plan):
    before = json.dumps(plan["before"], indent=2, sort_keys=True).splitlines(keepends=True)
    after = json.dumps(plan["candidate"], indent=2, sort_keys=True).splitlines(keepends=True)
    sys.stdout.writelines(unified_diff(before, after, fromfile="running", tofile="candidate"))
    print("\nChecks in the plan")
    print(json.dumps(plan["manifest"]["checks"], indent=2))


def execute(directory, plan_id, *, recover=False):
    plan = read_plan(directory, plan_id)
    caddy = Caddy(plan["manifest"]["admin"])
    attempt = directory / "attempt"
    if recover:
        if not attempt.is_dir():
            raise RehearsalError("this plan has no apply attempt to recover")
        record_dir = Path(tempfile.mkdtemp(prefix="recovery-", dir=attempt))
    else:
        attempt.mkdir(mode=0o700)
        record_dir = attempt
    path = record_dir / "result.json"
    evidence = {"tool": "change-rehearsal", "schema": 1,
                "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "plan_id": plan_id, "events": [], "outcome": "incomplete"}
    write_object(path, evidence)
    try:
        if recover:
            outcome = restore(caddy, plan, evidence)
            code = OK if outcome == "restored" else ACTION_REQUIRED
        else:
            code, outcome = apply(caddy, plan, evidence)
    except RehearsalError as error:
        event(evidence, "error", detail=str(error))
        code, outcome = ACTION_REQUIRED, "unverified"
    evidence["outcome"] = outcome
    evidence["exit_code"] = code
    try:
        write_object(path, evidence)
    except OSError:
        print("Could not save the result. The attempt remains incomplete on disk.", file=sys.stderr)
        print(json.dumps(evidence, indent=2), file=sys.stderr)
        return ACTION_REQUIRED
    print(json.dumps(evidence, indent=2))
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    assess_parser = commands.add_parser("assess", help="validate and record a reviewable plan")
    assess_parser.add_argument("--manifest", required=True, type=Path)
    assess_parser.add_argument("--candidate", required=True, type=Path)
    assess_parser.add_argument("--caddy", default="caddy")
    assess_parser.add_argument("--run", required=True, type=Path)
    for command in ("review", "apply", "recover"):
        operation = commands.add_parser(command)
        operation.add_argument("--run", required=True, type=Path)
        operation.add_argument("--approve", required=True, help="reviewed plan SHA-256 ID")
    args = parser.parse_args()
    try:
        if args.command == "assess":
            manifest = read_object(args.manifest, "manifest", 65536)
            validate_manifest(manifest)
            plan_id = assess(Caddy(manifest["admin"], args.caddy), manifest,
                             read_object(args.candidate, "candidate"), args.run)
            print(plan_id)
            return OK
        if args.command == "review":
            show_plan(read_plan(args.run, args.approve))
            return OK
        return execute(args.run, args.approve, recover=args.command == "recover")
    except (RehearsalError, OSError) as error:
        print(f"Rehearsal stopped: {error}", file=sys.stderr)
        return BLOCKED
    except KeyboardInterrupt:
        print("Interrupted. Inspect the attempt record and confirm the admin request has settled before recovery.",
              file=sys.stderr)
        return ACTION_REQUIRED


if __name__ == "__main__":
    sys.exit(main())
