"""Send an approved workspace and existing state lock to the local Terraform runner."""

import array
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import sys


DEFAULT_SOCKET = "/run/albatross-terraform/runner.sock"
PUBLIC_KEY = Path("/opt/albatross/team-terraform.pub")


def sandbox_socket():
    return os.getenv("MGMT_TERRAFORM_SANDBOX_SOCKET", DEFAULT_SOCKET)


def main():
    lock, work, state, exchange, cache, *args = sys.argv[1:]
    with ExitStack() as opened:
        connection = opened.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET))
        connection.connect(sandbox_socket())
        descriptors = []
        for path in (work, state, exchange, cache):
            descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            opened.callback(os.close, descriptor)
            descriptors.append(descriptor)
        has_key = PUBLIC_KEY.is_file()
        key = os.open(PUBLIC_KEY if has_key else os.devnull, os.O_RDONLY | os.O_NOFOLLOW)
        opened.callback(os.close, key)
        descriptors.extend((key, int(lock), 1, 2))
        request = json.dumps({"args": args, "paths": [work, state, exchange, cache],
                              "key": has_key, "env": dict(os.environ)}).encode()
        connection.sendmsg([request], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", descriptors))])
        status = int(connection.recv(16))
        return 128 - status if status < 0 else status


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError):
        print("Terraform sandbox execution unavailable.", file=sys.stderr)
        raise SystemExit(125) from None
