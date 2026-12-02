import http.client
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest


RUNNER = Path(__file__).resolve().parents[1] / "prometheus-ssm.py"
REGION = "ap-northeast-2"
PROJECT = "albatross-amazon"
ACCOUNT = "123456789012"
VPC = "vpc-00000000000000001"
A, B, C = (f"i-{number:017x}" for number in (1, 2, 3))

AWS = r"""#!/usr/bin/env python3
import json
from pathlib import Path
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

root = Path(__file__).parent
args = sys.argv[1:]
assert args[:4] == ["--profile", "albatross", "--region", "ap-northeast-2"]
service, operation = args[8:10]
project = {"Key": "Project", "Value": "albatross-amazon"}
vpc = "vpc-00000000000000001"
def output(value):
    print(json.dumps(value))

if (service, operation) == ("sts", "get-caller-identity"):
    if (root / "expired").exists():
        sys.exit("Your session has expired. Please reauthenticate using 'aws login'.")
    output({"Account": "123456789012"})
elif operation == "describe-vpcs":
    output({"Vpcs": [{"VpcId": vpc, "Tags": [project]}]})
elif operation == "describe-instances":
    assert f"Name=vpc-id,Values={vpc}" in args
    nodes = [
        {"VpcId": vpc, "Tags": [project, {"Key": "Role", "Value": "monitoring"}],
         "InstanceId": f"i-{i:017x}", "PrivateIpAddress": f"10.90.1.{i}", "State": {"Name": "running"},
         "Placement": {"AvailabilityZone": "ap-northeast-2" + az}}
        for i, az in enumerate("abc", 1)
    ]
    output({"Reservations": [{"Instances": nodes}]})
elif operation == "terminate-session":
    output({})
else:
    assert (service, operation) == ("ssm", "start-session")
    assert args[args.index("--document-name") + 1] == "AWS-StartPortForwardingSession"
    identity = args[args.index("--target") + 1]
    params = json.loads(args[args.index("--parameters") + 1])
    assert params["portNumber"] == ["9090"]
    with (root / "sessions").open("a") as archive:
        archive.write(identity + "\n")
    assert not identity.endswith("2")
    print("Starting session with SessionId: fixture-" + identity, flush=True)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status = 503 if (root / f"fail-{identity}").exists() else 200
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps({"status": "success", "identity": identity}).encode())

        def log_message(self, *args):
            pass

    ThreadingHTTPServer(("127.0.0.1", int(params["localPortNumber"][0])), Handler).serve_forever()
"""


class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, socket_path):
        super().__init__("localhost", timeout=3)
        self.socket_path = socket_path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self.socket_path))


class PrometheusSSMTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pssm-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ops = self.root / "ops"
        self.publish = self.root / "run"
        self.work = self.root / "work"
        for directory in (self.ops / "inventory", self.ops / "terraform/amazon",
                          self.ops / "aws/login-home", self.publish, self.work):
            directory.mkdir(parents=True)
        (self.ops / "aws/login-home/config").touch()
        stack = {"stack_id": "amazon", "project": PROJECT, "region": REGION}
        self.write(self.ops / "inventory/stacks.json", {"stacks": [stack]})
        self.write(self.ops / "terraform/targets.json", [
            {**stack, "aws_account_id": ACCOUNT, "lineage": "fixture-lineage"},
        ])
        self.aws = self.root / "aws"
        self.aws.write_text(AWS, encoding="utf-8")
        self.aws.chmod(0o700)
        self.process = None

    @staticmethod
    def write(path, data):
        path.write_text(json.dumps(data), encoding="utf-8")

    def start(self):
        self.process = subprocess.Popen(
            [sys.executable, str(RUNNER), "--ops", str(self.ops), "--aws", str(self.aws),
             "--publication", str(self.publish), "--work", str(self.work)],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        self.addCleanup(self.stop)

    def stop(self):
        if self.process.poll() is None:
            self.process.terminate()
        try:
            _, errors = self.process.communicate(timeout=10)
            self.assertEqual(self.process.returncode, 0, errors.decode())
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.communicate()
            self.fail("SSM supervisor did not stop")

    def await_zones(self, expected):
        end = time.monotonic() + 20
        last = {}
        while time.monotonic() < end:
            if self.process.poll() is not None:
                _, errors = self.process.communicate()
                self.fail(errors.decode())
            try:
                state = json.loads((self.publish / "status.json").read_bytes())
                self.assertEqual(state["version"], 1)
                last = state["stacks"]["amazon"]["zones"]
                if all(last[REGION + zone][field] == value for zone, field, value in expected):
                    return last
            except FileNotFoundError:
                pass
            time.sleep(0.08)
        self.fail(last)

    def get(self, socket_name, path="/api/v1/query?query=up"):
        client = UnixHTTP(self.publish / socket_name)
        try:
            client.request("GET", path)
            response = client.getresponse()
            return response.status, response.read()
        finally:
            client.close()

    def test_each_zone_reconnects_independently_and_excludes_b(self):
        self.start()
        expected = (("a", "state", "ready"), ("c", "state", "ready"))
        zones = self.await_zones(expected)
        self.assertEqual(set(zones), {REGION + "a", REGION + "c"})
        socket_a, socket_c = (zones[REGION + key]["socket"] for key in "ac")
        self.assertEqual(json.loads(self.get(socket_a)[1])["identity"], A)
        self.assertEqual(json.loads(self.get(socket_c)[1])["identity"], C)
        self.assertEqual(self.get(socket_a, "/-/reload")[0], 404)
        failure = self.root / f"fail-{A}"
        failure.touch()
        self.await_zones((("a", "state", "unavailable"), ("a", "socket", None), ("c", "state", "ready")))
        self.assertEqual(json.loads(self.get(socket_c)[1])["identity"], C)
        failure.unlink()
        self.await_zones(expected)
        sessions = (self.root / "sessions").read_text().splitlines()
        self.assertGreaterEqual(sessions.count(A), 2)
        self.assertEqual(sessions.count(C), 1)
        self.assertNotIn(B, sessions)

    def test_disagreeing_terraform_output_closes_only_the_affected_zone(self):
        self.write(self.ops / "terraform/amazon/terraform.tfstate", {
            "lineage": "fixture-lineage",
            "outputs": {
                "vpc_id": {"value": VPC},
                "management_env": {"value": {"AWS_REGION": REGION, "MGMT_AWS_PROJECT": PROJECT}},
                "target_architecture": {"value": {"monitoring": {
                    "a": {"id": C, "ip": "10.90.1.1"},
                    "c": {"id": C, "ip": "10.90.1.3"},
                }}},
            },
        })
        self.start()
        self.await_zones((("a", "reason", "terraform_monitor_mismatch"), ("c", "state", "ready")))
        self.assertEqual((self.root / "sessions").read_text().splitlines(), [C])

    def test_expired_login_exposes_no_socket(self):
        (self.root / "expired").touch()
        self.start()
        self.await_zones((("a", "reason", "aws_login_required"), ("c", "reason", "aws_login_required")))
        self.assertFalse((self.root / "sessions").exists())


if __name__ == "__main__":
    unittest.main()
