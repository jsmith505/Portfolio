import copy
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rehearsal import (
    ACTION_REQUIRED, BLOCKED, OK, RESTORED, Caddy, RehearsalError, TransportError,
    apply, assess, check_behavior, digest, execute, json_object, read_object, read_plan, restore,
    validate_manifest, write_object,
)


ADMIN = "http://127.0.0.1:2019"
BASE = {"admin": {"listen": "127.0.0.1:2019"}, "apps": {}}
NEXT = {**BASE, "apps": {"http": {"servers": {}}}}
DRIFT = {**BASE, "logging": {}}
SERVICE = "http://127.0.0.1:8080"
MANIFEST = {"admin": ADMIN, "checks": [
    {"name": "readiness", "url": SERVICE + "/ready",
     "before": {"status": 200}, "after": {"status": 200}},
    {"name": "inventory", "url": SERVICE + "/message",
     "before": {"status": 200, "json": {"revision": 1}},
     "after": {"status": 200, "json": {"revision": 2}}},
]}
PLAN = {"version": 1, "manifest": MANIFEST, "before": BASE, "candidate": NEXT}


class FakeCaddy:
    def __init__(self):
        self.current = BASE
        self.writes = []
        self.responses = {
            SERVICE + "/ready": (200, b"ready"),
            SERVICE + "/message": (200, b'{"revision":1}'),
        }
        self.next_message = (200, b'{"revision":2}')
        self.restore_message = (200, b'{"revision":1}')

    def snapshot(self):
        return self.current, digest(self.current)

    def validate(self, _config, _directory):
        pass

    def replace(self, config, tag):
        self.writes.append(config)
        if tag != digest(self.current):
            return 412
        self.current = config
        self.responses[SERVICE + "/message"] = self.next_message if config == NEXT else self.restore_message
        return 200

    def request(self, url):
        response = self.responses[url]
        if isinstance(response, Exception):
            raise response
        status, body = response
        return status, {}, body


class RehearsalTests(unittest.TestCase):
    def setUp(self):
        self.caddy = FakeCaddy()
        self.evidence = {"events": []}

    def test_rejects_dns_userinfo_and_admin_probes(self):
        for url in ("http://localhost:8080/ready", "http://name@127.0.0.1:8080/",
                    "http://127.0.0.1:2019/config/", "http://127.0.0.1:8080/a\n"):
            with self.subTest(url=url), self.assertRaises(RehearsalError):
                manifest = copy.deepcopy(MANIFEST)
                manifest["checks"][0]["url"] = url
                validate_manifest(manifest)

    def test_rejects_duplicate_json_keys(self):
        with self.assertRaises(RehearsalError):
            json_object(b'{"x":1,"x":2}', "test")

    def test_rejects_nonfinite_json(self):
        for data in (b'{"x":NaN}', b'{"x":1e999}'):
            with self.subTest(data=data), self.assertRaises(RehearsalError):
                json_object(data, "test")

    def test_json_boolean_does_not_match_expected_number(self):
        self.caddy.responses[SERVICE + "/message"] = (200, b'{"revision":true}')
        observed = check_behavior(self.caddy, MANIFEST, "before")
        self.assertEqual(observed[1]["result"], "body_mismatch")
        self.assertNotIn("revision", repr(observed))

    def test_gates_candidate_when_baseline_fails(self):
        self.caddy.responses[SERVICE + "/message"] = (503, b"")
        self.assertEqual(apply(self.caddy, PLAN, self.evidence), (BLOCKED, "baseline_behavior_failed"))
        self.assertEqual(self.caddy.writes, [])

    def test_blocks_drift_before_apply(self):
        self.caddy.current = DRIFT
        self.assertEqual(apply(self.caddy, PLAN, self.evidence), (BLOCKED, "baseline_config_changed"))
        self.assertEqual(self.caddy.writes, [])

    def test_blocks_drift_during_probes_with_native_precondition(self):
        def request_then_drift(url):
            status, body = self.caddy.responses[url]
            self.caddy.current = DRIFT
            return status, {}, body

        self.caddy.request = request_then_drift
        self.assertEqual(apply(self.caddy, PLAN, self.evidence), (BLOCKED, "conditional_write_rejected"))
        self.assertEqual(self.caddy.current, DRIFT)

    def test_accepts_verified_candidate(self):
        self.assertEqual(apply(self.caddy, PLAN, self.evidence), (OK, "applied_and_verified"))
        self.assertEqual(self.caddy.current, NEXT)

    def test_restores_and_rechecks_after_wrong_body(self):
        self.caddy.next_message = (200, b'{"revision":3}')
        self.assertEqual(apply(self.caddy, PLAN, self.evidence), (RESTORED, "restored"))
        self.assertEqual(self.caddy.writes, [NEXT, BASE])
        self.assertEqual(self.evidence["events"][-1]["phase"], "restored_behavior")

    def test_transport_fault_in_probe_fails_candidate(self):
        self.caddy.next_message = TransportError("fixture transport failure")
        self.assertEqual(apply(self.caddy, PLAN, self.evidence), (RESTORED, "restored"))
        phase = next(item for item in self.evidence["events"] if item["phase"] == "candidate_behavior")
        self.assertEqual(phase["checks"][1]["result"], "transport_error")

    def test_recovery_rejects_unrelated_config(self):
        self.caddy.current = DRIFT
        self.assertEqual(restore(self.caddy, PLAN, self.evidence), "unexpected_running_config")
        self.assertEqual(self.caddy.writes, [])

    def test_restore_race_is_rejected_by_etag(self):
        self.caddy.current = NEXT
        replace = self.caddy.replace

        def move_then_replace(config, tag):
            self.caddy.current = DRIFT
            return replace(config, tag)

        self.caddy.replace = move_then_replace
        self.assertEqual(restore(self.caddy, PLAN, self.evidence), "restore_write_failed")
        self.assertEqual(self.caddy.current, DRIFT)

    def test_restore_with_failed_behavior_requires_operator(self):
        self.caddy.next_message = (404, b"")
        self.caddy.restore_message = (503, b"")
        self.assertEqual(apply(self.caddy, PLAN, self.evidence), (ACTION_REQUIRED, "restored_behavior_unverified"))
        self.assertEqual(self.caddy.current, BASE)

    def test_timeout_with_baseline_still_visible_is_uncertain(self):
        def timeout(_config, _tag):
            raise TransportError("possible pending write")

        self.caddy.replace = timeout
        self.assertEqual(apply(self.caddy, PLAN, self.evidence), (ACTION_REQUIRED, "pending_write_unknown"))
        self.assertEqual(self.caddy.current, BASE)

    def test_timeout_after_candidate_loaded_can_restore(self):
        replace = self.caddy.replace

        def timeout_after_apply(config, tag):
            status = replace(config, tag)
            if config == NEXT:
                raise TransportError("lost answer")
            return status

        self.caddy.replace = timeout_after_apply
        self.assertEqual(apply(self.caddy, PLAN, self.evidence), (RESTORED, "restored"))

    def test_assessment_rejects_admin_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(RehearsalError, "preserve"):
                assess(self.caddy, MANIFEST, {**NEXT, "admin": {"disabled": True}}, Path(temp) / "plan")

    def test_reviewed_id_detects_edited_plan_before_attempt(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            write_object(directory / "plan.json", {**PLAN, "candidate": DRIFT})
            with self.assertRaisesRegex(RehearsalError, "SHA-256"):
                execute(directory, digest(PLAN))
            self.assertFalse((directory / "attempt").exists())

    def test_read_plan_rejects_invalid_structure_even_with_matching_digest(self):
        invalid = [
            ({key: value for key, value in PLAN.items() if key != "manifest"}, "requires exactly"),
            ({**PLAN, "unexpected": {}}, "requires exactly"),
            ({**PLAN, "manifest": None}, "manifest requires"),
            ({**PLAN, "version": True}, "unsupported plan format"),
            ({**PLAN, "version": 1.0}, "unsupported plan format"),
            ({**PLAN, "before": []}, "must be JSON objects"),
            ({**PLAN, "candidate": []}, "must be JSON objects"),
            ({**PLAN, "candidate": BASE}, "identical"),
        ]
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for plan, message in invalid:
                with self.subTest(plan=plan), self.assertRaisesRegex(RehearsalError, message):
                    write_object(directory / "plan.json", plan)
                    read_plan(directory, digest(plan))

    def test_apply_and_recover_reject_rehashed_admin_changes_before_contacting_caddy(self):
        normal = BASE["admin"]
        plans = [
            {**PLAN, "candidate": {**NEXT, "admin": {**normal, "disabled": True}}},
            {**PLAN, "candidate": {**NEXT, "admin": {**normal, "config": {"persist": False}}}},
            {**PLAN, "candidate": {**NEXT, "admin": {**normal, "listen": "127.0.0.1:2020"}}},
            {**PLAN, "before": {**BASE, "admin": {"listen": "0.0.0.0:2019"}},
             "candidate": {**NEXT, "admin": {"listen": "0.0.0.0:2019"}}},
        ]
        with tempfile.TemporaryDirectory() as temp, patch("rehearsal.Caddy") as caddy:
            directory = Path(temp)
            for plan in plans:
                write_object(directory / "plan.json", plan)
                for recover in (False, True):
                    with self.subTest(plan=plan, recover=recover):
                        with self.assertRaisesRegex(RehearsalError, "preserve"):
                            execute(directory, digest(plan), recover=recover)
            caddy.assert_not_called()
            self.assertFalse((directory / "attempt").exists())

    def test_execute_records_attempt_and_refuses_reuse(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            write_object(directory / "plan.json", PLAN)
            with patch("rehearsal.Caddy", return_value=self.caddy), patch("sys.stdout", new=StringIO()):
                self.assertEqual(execute(directory, digest(PLAN)), OK)
                with self.assertRaises(FileExistsError):
                    execute(directory, digest(PLAN))
            record = read_object(directory / "attempt" / "result.json", "result")
            self.assertEqual(record["exit_code"], OK)

    def test_builds_conditional_patch_with_whole_config(self):
        caddy = Caddy(ADMIN)
        with patch.object(caddy, "request", return_value=(412, {}, b"")) as request:
            self.assertEqual(caddy.replace(NEXT, '"etag"'), 412)
        url, method, body, headers = request.call_args.args
        self.assertEqual((url, method), (ADMIN + "/config/", "PATCH"))
        self.assertEqual(json_object(body, "patch"), NEXT)
        self.assertEqual(headers["If-Match"], '"etag"')


if __name__ == "__main__":
    unittest.main()
