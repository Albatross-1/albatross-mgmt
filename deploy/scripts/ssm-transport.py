"""Open scoped loopback SSM forwards for one management operation."""

import json
import os
import re
import signal
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack


SESSION_ID = re.compile(r"Starting session with SessionId:\s+([A-Za-z0-9_@.-]+)")
HOST_KEY = re.compile(r"ssh-ed25519 [A-Za-z0-9+/]+={0,2}")


class TransportError(RuntimeError):
    pass


class Forwarding:
    def __init__(self, stack, directory):
        self.stack = stack
        self.directory = directory
        self.processes = {}
        self.ports = {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for process, _ in self.processes.values():
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        sessions = []
        for process, log in self.processes.values():
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            session = SESSION_ID.search(log.read_text(encoding="utf-8", errors="replace"))
            if session:
                sessions.append(session[1])
        if sessions:
            with ThreadPoolExecutor(max_workers=min(len(sessions), 6)) as executor:
                list(executor.map(self.terminate, sessions))

    def terminate(self, session_id):
        try:
            self.stack.aws("ssm", "terminate-session", "--session-id", session_id)
        except RuntimeError:
            pass

    def wait_online(self, targets):
        members = set(targets)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            response = self.stack.aws(
                "ssm", "describe-instance-information", "--filters",
                "Key=InstanceIds,Values=" + ",".join(sorted(members)),
            )
            online = {item["InstanceId"] for item in response.get("InstanceInformationList", [])
                      if item.get("PingStatus") == "Online"}
            if online == members:
                return
            time.sleep(3)
        raise TransportError("ssm_nodes_offline")

    def read_host_keys(self, nodes, *, allow_partial=False):
        answer = self.stack.aws(
            "ssm", "send-command", "--instance-ids", *sorted(nodes),
            "--document-name", "AWS-RunShellScript", "--timeout-seconds", "45",
            "--parameters", json.dumps({"commands": ["/usr/bin/cat /etc/ssh/ssh_host_ed25519_key.pub"],
                                        "executionTimeout": ["20"]}),
        )
        command = answer["Command"]["CommandId"]
        deadline = time.monotonic() + 45
        keys, completed = {}, set()
        while time.monotonic() < deadline:
            response = self.stack.aws("ssm", "list-command-invocations", "--command-id", command, "--details")
            for item in response.get("CommandInvocations", []):
                ident = item["InstanceId"]
                if ident not in nodes:
                    raise TransportError("ssm_host_key_scope")
                if item["Status"] in {"Pending", "InProgress", "Delayed"}:
                    continue
                completed.add(ident)
                outputs = item.get("CommandPlugins", [])
                key = ""
                if item["Status"] == "Success" and len(outputs) == 1:
                    key = " ".join(outputs[0].get("Output", "").split()[:2])
                if not HOST_KEY.fullmatch(key):
                    if allow_partial:
                        continue
                    raise TransportError("ssm_host_key_unavailable")
                keys[ident] = key
            if len(completed) == len(nodes):
                return keys
            time.sleep(1)
        if allow_partial:
            return keys
        raise TransportError("ssm_host_key_timeout")

    def start(self, targets, remote_port=22, *, private_address=False):
        with ExitStack() as sockets:
            for ident in sorted(targets):
                listener = sockets.enter_context(socket.socket())
                listener.bind(("127.0.0.1", 0))
                self.ports[ident] = listener.getsockname()[1]
        with ThreadPoolExecutor(max_workers=min(len(targets), 6)) as executor:
            list(executor.map(
                lambda ident: self._open(ident, remote_port, targets[ident][0] if private_address else None),
                sorted(targets),
            ))
        return dict(self.ports)

    def _open(self, ident, remote_port, remote_address=None):
        port = self.ports[ident]
        log = self.directory / ("ssm-" + ident + ".log")
        parameters = {"portNumber": [str(remote_port)], "localPortNumber": [str(port)]}
        document = "AWS-StartPortForwardingSession"
        if remote_address is not None:
            document = "AWS-StartPortForwardingSessionToRemoteHost"
            parameters["host"] = [remote_address]
        with log.open("xb") as output:
            log.chmod(0o600)
            process = subprocess.Popen(
                self.stack.as_controller(
                    "aws", "ssm", "start-session", "--target", ident, "--no-cli-pager", "--no-cli-auto-prompt",
                    "--document-name", document,
                    "--parameters", json.dumps(parameters),
                ),
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
            )
        self.processes[ident] = process, log
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise TransportError("ssm_forward_exited")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    return
            except OSError:
                time.sleep(0.25)
        raise TransportError("ssm_forward_timeout")
