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

AWS = r"""import json
from pathlib import Path
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

root = Path(__file__).parent
args = sys.argv[1:]
assert args[:3] == ["--profile", "albatross", "--region"]
region = args[3]
assert region in {"ap-northeast-2", "eu-west-1"}
is_second = region == "eu-west-1"
service, operation = args[8:10]
project = {"Key": "Project", "Value": "team-europe" if is_second else "albatross-amazon"}
vpc = f"vpc-{2 if is_second else 1:017x}"
def output(value):
    print(json.dumps(value))

if (service, operation) == ("sts", "get-caller-identity"):
    if (root / "deny-sts").exists():
        sys.exit("STS unavailable for the web VPC fixture")
    if (root / "expired").exists():
        sys.exit("Your session has expired. Please reauthenticate using 'aws login'.")
    output({"Account": "210987654321" if is_second else "123456789012"})
elif operation == "describe-vpcs":
    if "--vpc-ids" in args:
        assert args[args.index("--vpc-ids") + 1] == vpc
    output({"Vpcs": [{"VpcId": vpc, "Tags": [project],
                      "OwnerId": "210987654321" if is_second else "123456789012"}]})
elif operation == "describe-instances":
    assert f"Name=vpc-id,Values={vpc}" in args
    nodes = [
        {"VpcId": vpc, "Tags": [project, {"Key": "Role", "Value": "monitoring"}],
         "InstanceId": f"i-{i:017x}", "PrivateIpAddress": f"10.90.1.{i}", "State": {"Name": "running"},
         "Placement": {"AvailabilityZone": region + az}}
        for i, az in enumerate("abc", 4 if is_second else 1)
    ]
    output({"Reservations": [{"Instances": nodes}]})
elif operation == "terminate-session":
    output({})
else:
    assert (service, operation) == ("ssm", "start-session")
    assert args[args.index("--document-name") + 1] == "AWS-StartPortForwardingSession"
    identity = args[args.index("--target") + 1]
    params = json.loads(args[args.index("--parameters") + 1])
    remote_port, = params["portNumber"]
    assert remote_port in {"9090", "3100"}
    session = f"{identity}:{remote_port}"
    with (root / "sessions").open("a") as archive:
        archive.write(session + "\n")
    assert not identity.endswith("2") or (root / "allow-b").exists()
    print("Starting session with SessionId: fixture-" + identity, flush=True)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status = 503 if (root / f"fail-{session}").exists() else 200
            self.send_response(status)
            self.end_headers()
            if self.path == "/ready":
                self.wfile.write(b"ready" if status == 200 else b"ingester unavailable")
            else:
                self.wfile.write(json.dumps({"status": "success", "identity": identity, "port": remote_port}).encode())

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
            {**stack, "workload_aws_account_id": ACCOUNT, "lineage": "fixture-lineage"},
        ])
        self.aws = self.root / "aws"
        self.aws.write_text(f"#!{sys.executable}\n" + AWS, encoding="utf-8")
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
        def matches(zones, expectation):
            zone, field, value = expectation
            entry = zones[REGION + zone[0]]
            if zone.endswith("-loki"):
                entry = entry["loki"]
            return entry[field] == value

        end = time.monotonic() + 20
        last = {}
        while time.monotonic() < end:
            if self.process.poll() is not None:
                _, errors = self.process.communicate()
                self.fail(errors.decode())
            try:
                state = json.loads((self.publish / "status.json").read_bytes())
                self.assertEqual(state["version"], 1)
                last = state["stacks"].get("amazon", {}).get("zones", {})
                if last and all(matches(last, expectation) for expectation in expected):
                    return last
            except FileNotFoundError:
                pass
            time.sleep(0.08)
        self.fail(last)

    def get(self, socket_name, path="/api/v1/query?query=up", method="GET"):
        client = UnixHTTP(self.publish / socket_name)
        try:
            client.request(method, path)
            response = client.getresponse()
            return response.status, response.read()
        finally:
            client.close()

    def test_each_zone_reconnects_independently_and_excludes_b(self):
        self.start()
        expected = tuple((zone, "state", "ready") for zone in ("a", "a-loki", "c", "c-loki"))
        zones = self.await_zones(expected)
        self.assertEqual(set(zones), {REGION + "a", REGION + "c"})
        socket_a, socket_c = (zones[REGION + key]["socket"] for key in "ac")
        self.assertEqual(json.loads(self.get(socket_a)[1])["identity"], A)
        self.assertEqual(json.loads(self.get(socket_c)[1])["identity"], C)
        self.assertEqual(self.get(socket_a, "/-/reload")[0], 404)
        failure = self.root / f"fail-{A}:9090"
        failure.touch()
        self.await_zones((("a", "state", "unavailable"), ("a", "socket", None),
                          ("a-loki", "state", "ready"), ("c", "state", "ready"), ("c-loki", "state", "ready")))
        self.assertEqual(json.loads(self.get(socket_c)[1])["identity"], C)
        failure.unlink()
        self.await_zones(expected)
        sessions = (self.root / "sessions").read_text().splitlines()
        self.assertGreaterEqual(sessions.count(f"{A}:9090"), 2)
        self.assertEqual(sessions.count(f"{A}:3100"), 1)
        self.assertEqual(sessions.count(f"{C}:9090"), 1)
        self.assertEqual(sessions.count(f"{C}:3100"), 1)
        self.assertFalse(any(record.startswith(B) for record in sessions))

    def test_single_b_monitor_output_publishes_only_zone_b(self):
        # target-v2: Terraform 출력의 모니터링이 AZ B 한 대면 b 경로만 게시하고 a·c 모니터링에는 연결하지 않는다.
        (self.root / "allow-b").touch()
        self.write(self.ops / "terraform/amazon/terraform.tfstate", {
            "lineage": "fixture-lineage",
            "outputs": {
                "vpc_id": {"value": VPC},
                "management_env": {"value": {"AWS_REGION": REGION, "MGMT_AWS_PROJECT": PROJECT}},
                "target_architecture": {"value": {"monitoring": {"b": {"id": B, "ip": "10.90.1.2"}}}},
            },
        })
        self.start()
        zones = self.await_zones((("b", "state", "ready"), ("b-loki", "state", "ready")))
        self.assertEqual(set(zones), {REGION + "b"})
        self.assertEqual((zones[REGION + "b"]["instance_id"], zones[REGION + "b"]["loki"]["instance_id"]), (B, B))
        self.assertEqual(json.loads(self.get(zones[REGION + "b"]["socket"])[1])["identity"], B)
        self.assertCountEqual((self.root / "sessions").read_text().splitlines(), [f"{B}:9090", f"{B}:3100"])

    def test_loki_socket_is_read_only_and_reconnects_without_restarting_prometheus(self):
        self.start()
        expected = tuple((zone, "state", "ready") for zone in ("a", "a-loki", "c", "c-loki"))
        zones = self.await_zones(expected)
        socket_a = zones[REGION + "a"]["loki"]["socket"]
        socket_c = zones[REGION + "c"]["loki"]["socket"]
        self.assertEqual(socket_a, f"amazon-{REGION}a-loki.sock")
        self.assertEqual(zones[REGION + "c"]["loki"]["instance_id"], C)
        self.assertEqual(self.get(socket_a, "/ready"), (200, b"ready"))
        query = "/loki/api/v1/query_range?query=fixture"
        result = json.loads(self.get(socket_c, query)[1])
        self.assertEqual((result["identity"], result["port"]), (C, "3100"))
        for bad_path in ("/api/v1/query", "/loki/api/v1/labels", "/loki/api/v1/push"):
            self.assertEqual(self.get(socket_c, bad_path)[0], 404)
        self.assertGreaterEqual(self.get(socket_c, query, method="POST")[0], 400)
        self.assertEqual(self.get(zones[REGION + "c"]["socket"], query)[0], 404)

        failure = self.root / f"fail-{C}:3100"
        failure.touch()
        self.await_zones((("c-loki", "reason", "loki_not_ready"), ("c-loki", "socket", None),
                          ("c", "state", "ready"), ("a-loki", "state", "ready")))
        self.assertEqual(self.get(zones[REGION + "c"]["socket"])[0], 200)
        self.assertEqual(self.get(socket_a, query)[0], 200)
        failure.unlink()
        self.await_zones(expected)
        sessions = (self.root / "sessions").read_text().splitlines()
        self.assertGreaterEqual(sessions.count(f"{C}:3100"), 2)
        self.assertEqual(sessions.count(f"{C}:9090"), 1)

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
        self.await_zones((("a", "reason", "terraform_monitor_mismatch"), ("c", "state", "ready"),
                          ("a-loki", "reason", "terraform_monitor_mismatch"), ("c-loki", "state", "ready")))
        self.assertCountEqual((self.root / "sessions").read_text().splitlines(), [f"{C}:9090", f"{C}:3100"])

    def test_web_registered_vpc_gets_its_own_prometheus_and_loki_routes(self):
        self.write(self.ops / "inventory/stacks.json", {"stacks": []})
        (self.root / "deny-sts").touch()
        self.write(self.ops / "terraform/web-stacks.json", {"stacks": [{
            "stack_id": "web-vpc", "vpc_id": VPC, "region": REGION, "vpc_mode": "existing",
            "project": "web-vpc", "vpc_project": PROJECT, "vpc_owner": ACCOUNT, "terraform_lineage": "unused",
        }]})
        self.start()
        index = self.publish / "status.json"
        for attempt in range(200):
            try:
                scope = json.loads(index.read_bytes())["stacks"]["web-vpc"]
                a = scope["zones"][REGION + "a"]
                if a["state"] == a["loki"]["state"] == "ready":
                    break
            except (FileNotFoundError, KeyError):
                pass
            time.sleep(0.05)
        else:
            self.fail("No scoped Prometheus and Loki sockets for the web VPC")
        self.assertEqual((scope["vpc_id"], scope["region"], scope["project"]), (VPC, REGION, PROJECT))
        self.assertEqual((a["instance_id"], a["loki"]["instance_id"]), (A, A))
        self.assertTrue((self.publish / a["socket"]).is_socket())
        self.assertTrue((self.publish / a["loki"]["socket"]).is_socket())

    def test_expired_login_exposes_no_socket(self):
        (self.root / "expired").touch()
        self.start()
        self.await_zones(tuple((zone, "reason", "aws_login_required") for zone in ("a", "a-loki", "c", "c-loki")))
        self.assertFalse((self.root / "sessions").exists())

    def test_registered_stack_uses_its_own_region_account_and_az(self):
        registry = self.ops / "inventory/stacks.json"
        targets = self.ops / "terraform/targets.json"
        second = {"stack_id": "team-eu", "project": "team-europe", "region": "eu-west-1"}
        self.write(registry, {"stacks": [*json.loads(registry.read_bytes())["stacks"], second]})
        self.write(targets, [*json.loads(targets.read_bytes()),
                             {**second, "aws_account_id": "210987654321", "lineage": "eu-lineage"}])
        state = self.ops / "terraform/team-eu/terraform.tfstate"
        state.parent.mkdir()
        node = f"i-{5:017x}"
        second_vpc = f"vpc-{2:017x}"
        self.write(state, {"lineage": "eu-lineage", "outputs": {
            "vpc_id": {"value": second_vpc},
            "management_env": {"value": {"AWS_REGION": "eu-west-1", "MGMT_AWS_PROJECT": "team-europe"}},
            "instances": {"value": {"monitor-b": {"id": node, "private_ip": "10.90.1.5", "role": "monitoring",
                                                  "availability_zone": "eu-west-1b"}}},
        }})
        self.start()
        self.await_zones((("a-loki", "state", "ready"), ("c-loki", "state", "ready")))
        status_file = self.publish / "status.json"
        end = time.monotonic() + 10
        while time.monotonic() < end:
            status = json.loads(status_file.read_bytes())["stacks"]["team-eu"]
            entry = status["zones"]["eu-west-1b"]["loki"]
            if entry["state"] == "ready":
                self.assertEqual((status["region"], status["vpc_id"]), ("eu-west-1", second_vpc))
                self.assertEqual(set(status["zones"]), {"eu-west-1b"})
                self.assertEqual(entry["socket"], "team-eu-eu-west-1b-loki.sock")
                response = self.get(entry["socket"], "/loki/api/v1/query_range?query=fixture")
                self.assertEqual((response[0], json.loads(response[1])["identity"]), (200, node))
                return
            time.sleep(0.1)
        self.fail("The explicitly registered secondary region's Loki did not become ready")


if __name__ == "__main__":
    unittest.main()
