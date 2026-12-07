import os
import shutil
import ssl
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

from app.auth import require_management_access
from app.main import app
from app.terraform_execution import TerraformExecutor


def isolate_management_endpoint(test):
    """Exercise a domain endpoint independently of the console login contract."""
    test.enterContext(patch.dict(app.dependency_overrides, {require_management_access: lambda: None}))


def start_terraform_sandbox(test, root):
    bubblewrap = shutil.which("bwrap")
    if not bubblewrap:
        test.skipTest("Requires Bubblewrap for selectable Terraform configurations")
    script = Path(__file__).resolve().parents[2] / "deploy/scripts/terraform-sandbox.py"
    socket = root / "sandbox.sock"
    command = [
        sys.executable, str(script), "--socket", str(socket), "--fixture-root", str(root),
        "--terraform", shutil.which("terraform"), "--bwrap", bubblewrap,
    ]
    if ca_file := ssl.get_default_verify_paths().cafile:
        command.extend(("--ca", ca_file))
    process = subprocess.Popen(command)

    def stop():
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)

    test.addCleanup(stop)
    deadline = time.monotonic() + 5
    while not socket.is_socket() and process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    test.assertTrue(socket.is_socket(), "Test Terraform sandbox did not start")
    test.enterContext(patch.dict(os.environ, MGMT_TERRAFORM_SANDBOX_SOCKET=str(socket)))
    test.enterContext(patch.object(TerraformExecutor, "aws_session")).return_value.get_credentials.return_value = None
