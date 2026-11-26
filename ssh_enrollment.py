import base64
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path


class EnrollmentError(ValueError):
    pass


KEY_TYPES = {"ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521"}
BEGIN_KEYS = "-----BEGIN SSH HOST KEY KEYS-----"
END_KEYS = "-----END SSH HOST KEY KEYS-----"
BEGIN_FINGERPRINTS = "-----BEGIN SSH HOST KEY FINGERPRINTS-----"
END_FINGERPRINTS = "-----END SSH HOST KEY FINGERPRINTS-----"


def console_host_keys(console: str) -> list[str]:
    preceding, start, keys = console.rpartition(BEGIN_KEYS)
    key_lines, end, _ = keys.partition(END_KEYS)
    if not start or not end:
        return []
    _, _, fingerprints = preceding.rpartition(BEGIN_FINGERPRINTS)
    fingerprint_lines, end, _ = fingerprints.partition(END_FINGERPRINTS)
    if not end:
        return []
    digests = set(re.findall(r"\bSHA256:([A-Za-z0-9+/]{43})(?=\s|$)", fingerprint_lines))

    verified = set()
    for line in key_lines.splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[0] not in KEY_TYPES:
            continue
        kind, encoded = fields[:2]
        try:
            key = base64.b64decode(encoded, validate=True)
        except ValueError:
            continue
        algorithm = kind.encode("ascii")
        if not key.startswith(len(algorithm).to_bytes(4, "big") + algorithm):
            continue
        digest = base64.b64encode(hashlib.sha256(key).digest()).decode("ascii").rstrip("=")
        if digest in digests:
            verified.add(f"{kind} {encoded}")
    return sorted(verified)


def ec2_json(region: str, operation: str, *arguments: str, environment: dict[str, str] | None = None) -> dict:
    try:
        result = subprocess.run(
            ["aws", "ec2", operation, *arguments, "--region", region, "--output", "json",
             "--no-cli-pager", "--no-cli-auto-prompt", "--cli-connect-timeout", "5", "--cli-read-timeout", "10"],
            stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=25, env=environment,
        )
    except FileNotFoundError:
        raise EnrollmentError("Install the AWS CLI on MGMT before using --enroll-ssh.") from None
    except subprocess.TimeoutExpired:
        raise EnrollmentError(f"EC2 {operation} timed out. Check MGMT connectivity to the AWS API.") from None
    if result.returncode:
        raise EnrollmentError(f"EC2 {operation} failed. Check the AWS profile, region and IAM permissions.")
    return json.loads(result.stdout or "{}")


def known_alias(path: Path, node_id: str) -> bool:
    result = subprocess.run(["ssh-keygen", "-F", node_id, "-f", str(path)], capture_output=True, check=False)
    if result.returncode not in {0, 1} or result.stderr:
        raise EnrollmentError("Could not read the existing SSH host keys with ssh-keygen.")
    return result.returncode == 0


def enroll_host_keys(
    known_hosts: Path, *, region: str, project: str, vpc_id: str, targets: dict[str, tuple[str, str]],
    environment: dict[str, str] | None = None,
) -> tuple[str | None, int]:
    existing = known_hosts.read_bytes().decode("utf-8") if known_hosts.exists() else ""
    pending = {node_id for node_id in targets if not existing or not known_alias(known_hosts, node_id)}
    if not pending:
        return None, 0

    response = ec2_json(region, "describe-instances", "--instance-ids", *sorted(pending), environment=environment)
    instances = {
        node["InstanceId"]: node
        for reservation in response.get("Reservations", []) for node in reservation.get("Instances", [])
    }
    for node_id in sorted(pending):
        address, role = targets[node_id]
        node = instances.get(node_id, {})
        tags = {tag["Key"]: tag["Value"] for tag in node.get("Tags", [])}
        if (
            node.get("VpcId") != vpc_id or node.get("PrivateIpAddress") != address
            or tags.get("Project") != project or tags.get("Role") != role
        ):
            raise EnrollmentError(f"EC2 {node_id} does not match the applied Terraform inventory.")

    entries = {}
    deadline = time.monotonic() + 120
    while pending and time.monotonic() < deadline:
        for node_id in sorted(pending):
            response = ec2_json(region, "get-console-output", "--instance-id", node_id, environment=environment)
            console = response.get("Output")
            if not console:
                continue
            if response.get("InstanceId") != node_id:
                raise EnrollmentError(f"EC2 console response did not match {node_id}.")
            keys = console_host_keys(console)
            if keys:
                entries[node_id] = keys
                pending.remove(node_id)
        if pending:
            time.sleep(4)

    if pending:
        raise EnrollmentError(f"SSH keys are missing from the EC2 boot logs for {', '.join(sorted(pending))}.")
    before = existing + ("\n" if existing and not existing.endswith("\n") else "")
    return before + "".join(f"{node_id} {key}\n" for node_id, keys in sorted(entries.items()) for key in keys), len(entries)
