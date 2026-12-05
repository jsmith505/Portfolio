"""Run the rehearsal against a disposable Caddy proxy and two HTTP backends."""

import argparse
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time

from rehearsal import Caddy, RehearsalError, digest, read_object, write_object


SCRIPT = Path(__file__).with_name("rehearsal.py")


def start_backend(stack, revision):
    class Inventory(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/api/message":
                self.send_error(404)
                return
            body = json.dumps({"service": "inventory", "revision": revision}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format, *_args):
            pass

    server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Inventory))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    stack.callback(server.shutdown)
    return server.server_port


def reserve_ports():
    with socket.socket() as admin, socket.socket() as listener:
        admin.bind(("127.0.0.1", 0))
        listener.bind(("127.0.0.1", 0))
        return admin.getsockname()[1], listener.getsockname()[1]


def configuration(admin, port, backend, *, route="/api/message"):
    return {
        "admin": {"listen": f"127.0.0.1:{admin}", "config": {"persist": False}},
        "apps": {"http": {"servers": {"inventory": {
            "listen": [f"127.0.0.1:{port}"],
            "automatic_https": {"disable": True},
            "routes": [
                {"match": [{"path": ["/ready"]}], "handle": [
                    {"handler": "static_response", "status_code": 200, "body": "ready"},
                ]},
                {"match": [{"path": [route]}], "handle": [
                    {"handler": "reverse_proxy", "upstreams": [{"dial": f"127.0.0.1:{backend}"}]},
                ]},
                {"handle": [{"handler": "static_response", "status_code": 404}]},
            ],
        }}}},
    }


def manifest(admin, listener, after):
    root = f"http://127.0.0.1:{listener}"
    return {"admin": admin, "checks": [
        {"name": "readiness", "url": root + "/ready",
         "before": {"status": 200}, "after": {"status": 200}},
        {"name": "inventory-message", "url": root + "/api/message",
         "before": {"status": 200, "json": {"service": "inventory", "revision": "v1"}},
         "after": {"status": 200, "json": {"service": "inventory", "revision": after}}},
    ]}


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def cli(env, *args, code=0):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)], env=env, text=True,
        capture_output=True, timeout=90,
    )
    require(result.returncode == code,
            f"{args[0]} returned {result.returncode}; expected {code}\n{result.stderr}{result.stdout}")
    return result.stdout


def assess_example(output, env, binary, name, checks, candidate):
    checks_path = output / f"{name}-checks.json"
    candidate_path = output / f"{name}-config.json"
    write_object(checks_path, checks)
    write_object(candidate_path, candidate)
    run = output / name
    plan_id = cli(env, "assess", "--manifest", checks_path, "--candidate", candidate_path,
                  "--run", run, "--caddy", binary).strip()
    review = cli(env, "review", "--run", run, "--approve", plan_id)
    (output / f"{name}-review.txt").write_text(review, encoding="utf-8")
    return run, plan_id


def wait_for_admin(process, caddy):
    for _ in range(50):
        if process.poll() is not None:
            raise RuntimeError("Caddy exited during startup; inspect caddy.log")
        try:
            caddy.snapshot()
            return
        except RehearsalError:
            time.sleep(.1)
    raise RuntimeError("Caddy did not start in time; inspect caddy.log")


def stop(process):
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def demo(binary, output):
    output.mkdir(mode=0o700)
    output = output.resolve()
    with ExitStack() as stack:
        v1, v2 = (start_backend(stack, revision) for revision in ("v1", "v2"))
        admin_port, listener = reserve_ports()
        admin = f"http://127.0.0.1:{admin_port}"
        caddy = Caddy(admin, binary)
        state = output / "caddy-state"
        state.mkdir()
        env = dict(os.environ, XDG_DATA_HOME=str(state / "data"), XDG_CONFIG_HOME=str(state / "config"),
                   CADDY_ADMIN=f"127.0.0.1:{admin_port}")
        version = subprocess.check_output([binary, "version"], env=env, text=True, timeout=10).strip()
        baseline = configuration(admin_port, listener, v1)
        base_file = output / "baseline.json"
        write_object(base_file, baseline)
        log = stack.enter_context((output / "caddy.log").open("wb"))
        process = subprocess.Popen([binary, "run", "--config", str(base_file)],
                                   cwd=output, env=env, stdout=log, stderr=log)
        stack.callback(stop, process)
        wait_for_admin(process, caddy)

        broken = configuration(admin_port, listener, v1, route="/api/messages")
        run, plan = assess_example(output, env, binary, "wrong-route", manifest(admin, listener, "v1"), broken)
        failed = json.loads(cli(env, "apply", "--run", run, "--approve", plan, code=2))
        require(failed["outcome"] == "restored", "fault did not recover")
        failure_checks = next(event["checks"] for event in failed["events"] if event["phase"] == "candidate_behavior")
        require([(item["status"], item["result"]) for item in failure_checks] ==
                [(200, "pass"), (404, "status_mismatch")], "unexpected candidate behavior")
        require(digest(caddy.snapshot()[0]) == digest(baseline), "wrong-route case did not retain baseline")

        revised = configuration(admin_port, listener, v2)
        run, plan = assess_example(output, env, binary, "upstream-revision", manifest(admin, listener, "v2"), revised)
        successful = json.loads(cli(env, "apply", "--run", run, "--approve", plan))
        require(successful["outcome"] == "applied_and_verified", "working change did not verify")
        require(digest(caddy.snapshot()[0]) == digest(revised), "working candidate was not retained")
        recovered = json.loads(cli(env, "recover", "--run", run, "--approve", plan))
        require(recovered["outcome"] == "restored", "explicit recovery did not verify")

        run, plan = assess_example(output, env, binary, "stale-plan", manifest(admin, listener, "v2"), revised)
        _, tag = caddy.snapshot()
        require(caddy.replace(broken, tag) == 200, "could not set up stale plan")
        require(caddy.replace(baseline, tag) == 412, "Caddy accepted a stale ETag")
        drift = json.loads(cli(env, "apply", "--run", run, "--approve", plan, code=1))
        require(drift["outcome"] == "baseline_config_changed", "stale plan was not blocked")
        require(digest(caddy.snapshot()[0]) == digest(broken), "stale plan changed the active config")
        report = {"caddy": version.split()[0], "python": ".".join(map(str, sys.version_info[:3])),
                  "wrong_route": failed, "upstream_revision": successful, "explicit_recovery": recovered,
                  "stale_plan": drift, "native_stale_etag_status": 412}
        write_object(output / "demo-report.json", report)
        print(f"Tested with Caddy {report['caddy']} and Python {report['python']}")
        print("Wrong route: readiness 200, application 404, previous route restored and verified.")
        print("New upstream: applied and verified, then explicitly restored and verified.")
        print("Stale Caddy ETag: HTTP 412. Stale review: blocked without a config write.")
        print(f"Evidence: {output / 'demo-report.json'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--caddy", default="caddy")
    parser.add_argument("--output", required=True, type=Path, help="new directory for demo records")
    args = parser.parse_args()
    binary = shutil.which(args.caddy)
    if not binary:
        parser.error("Caddy executable not found")
    demo(str(Path(binary).resolve()), args.output)


if __name__ == "__main__":
    main()
