import base64
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from ssh_enrollment import EnrollmentError, console_host_keys, ec2_json, enroll_host_keys


NODE = "i-00000000000000001"
VPC = "vpc-00000000000000001"
REGION = "ap-northeast-2"
PROJECT = "albatross-lab"
ADDRESS = "10.0.11.4"


def public_key(seed: int):
    kind = b"ssh-ed25519"
    key = len(kind).to_bytes(4, "big") + kind + b"\x00\x00\x00\x20" + bytes([seed]) * 32
    encoded = base64.b64encode(key).decode()
    fingerprint = base64.b64encode(hashlib.sha256(key).digest()).decode().rstrip("=")
    return f"{kind.decode()} {encoded}", f"SHA256:{fingerprint}"


def boot_log(key: str, fingerprint: str):
    return (
        "cloud-init: -----BEGIN SSH HOST KEY FINGERPRINTS-----\r\n"
        f"cloud-init: 256 {fingerprint} root@guest (ED25519)\r\n"
        "cloud-init: -----END SSH HOST KEY FINGERPRINTS-----\r\n"
        "-----BEGIN SSH HOST KEY KEYS-----\r\n"
        f"{key} root@guest-----END SSH HOST KEY KEYS-----\r\n"
    )


class HostEnrollmentTests(TestCase):
    def test_only_complete_matching_keys_are_accepted(self):
        key, fingerprint = public_key(19)
        other, _ = public_key(24)
        self.assertEqual(console_host_keys(boot_log(key, fingerprint)), [key])
        self.assertEqual(console_host_keys(boot_log(other, fingerprint)), [])
        self.assertEqual(console_host_keys(boot_log(key, fingerprint) + "-----BEGIN SSH HOST KEY KEYS-----"), [])
        self.assertEqual(console_host_keys(key + "\r\n"), [])

    def enroll(self, path: Path):
        return enroll_host_keys(path, region=REGION, project=PROJECT, vpc_id=VPC, targets={NODE: (ADDRESS, "web")})

    def instance(self, address=ADDRESS):
        return {"Reservations": [{"Instances": [{
            "InstanceId": NODE, "VpcId": VPC, "PrivateIpAddress": address,
            "Tags": [{"Key": "Project", "Value": PROJECT}, {"Key": "Role", "Value": "web"}],
        }]}]}

    def test_waits_for_the_boot_log_in_the_applied_scope(self):
        key, fingerprint = public_key(34)
        with TemporaryDirectory() as temporary:
            trusted = Path(temporary) / "known_hosts"
            trusted.write_bytes(b"# local keys\nlocal-vm dummy-old-key")
            with patch("ssh_enrollment.known_alias", return_value=False), \
                 patch("ssh_enrollment.time.sleep") as delay, \
                 patch("ssh_enrollment.ec2_json", side_effect=[
                     self.instance(), {"InstanceId": NODE}, {"InstanceId": NODE, "Output": boot_log(key, fingerprint)},
                 ]) as aws:
                output, count = self.enroll(trusted)
            self.assertEqual((output, count), (f"# local keys\nlocal-vm dummy-old-key\n{NODE} {key}\n", 1))
            delay.assert_called_once()
            self.assertEqual([call.args for call in aws.call_args_list], [
                (REGION, "describe-instances", "--instance-ids", NODE),
                (REGION, "get-console-output", "--instance-id", NODE),
                (REGION, "get-console-output", "--instance-id", NODE),
            ])

    def test_scope_and_console_instance_must_match(self):
        key, fingerprint = public_key(19)
        with TemporaryDirectory() as temporary:
            trusted = Path(temporary) / "known_hosts"
            with patch("ssh_enrollment.ec2_json", return_value=self.instance("10.0.11.99")) as aws:
                with self.assertRaisesRegex(EnrollmentError, "Terraform inventory"):
                    self.enroll(trusted)
                aws.assert_called_once()
            with patch("ssh_enrollment.ec2_json", side_effect=[
                self.instance(), {"InstanceId": "i-00000000000000002", "Output": boot_log(key, fingerprint)},
            ]):
                with self.assertRaisesRegex(EnrollmentError, "console response"):
                    self.enroll(trusted)
            self.assertFalse(trusted.exists())

    def test_existing_key_skips_console_lookup(self):
        key, _ = public_key(19)
        with TemporaryDirectory() as temporary:
            trusted = Path(temporary) / "known_hosts"
            trusted.write_text(f"{NODE} {key}\n", encoding="utf-8")
            with patch("ssh_enrollment.known_alias", return_value=True), patch("ssh_enrollment.ec2_json") as aws:
                self.assertEqual(self.enroll(trusted), (None, 0))
            aws.assert_not_called()

    def test_aws_cli_receives_the_selected_host_environment(self):
        environment = {"AWS_PROFILE": "mgmt-lab", "AWS_CONFIG_FILE": "/fixture/ops/aws/config"}
        with patch("ssh_enrollment.subprocess.run", return_value=Mock(returncode=0, stdout=b"{}")) as run:
            ec2_json(REGION, "describe-instances", environment=environment)
        self.assertEqual(run.call_args.kwargs["env"], environment)
