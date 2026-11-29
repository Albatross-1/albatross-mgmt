"""Prepare the initial management console password on the Linux Compose host."""

import argparse
import getpass
import os
from pathlib import Path
import secrets
import stat
import sys
import tempfile
import warnings


def present(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)
    ):
        raise ValueError(f"{path.name} must be an operator-owned private regular file.")
    return True


def prompt_password() -> bytes:
    if not sys.stdin.isatty():
        raise ValueError("Run this command from an interactive terminal.")

    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("New password for the Albatross web dashboard (user albatross): ")
        confirmation = getpass.getpass("Re-enter the Albatross web dashboard password: ")
    if not 1 <= len(password) <= 128 or "\r" in password or "\n" in password or password != confirmation:
        raise ValueError("Enter a password of 1–128 characters and matching confirmation.")
    return password.encode("utf-8")


def create_secret(target: Path, value: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{target.name}.", delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(value)
            file.flush()
            os.fsync(file.fileno())
            try:
                os.link(temporary, target)
            except FileExistsError:
                if not present(target):
                    raise
        finally:
            temporary.unlink()


def prepare(secrets_directory: Path, generate: bool = False) -> None:
    if os.geteuid() == 0:
        raise ValueError("Run this as the operator account that owns the API runtime UID.")

    os.umask(0o077)
    directory = secrets_directory / "console-auth"
    directory.mkdir(parents=True, exist_ok=True)
    info = directory.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise ValueError("The bootstrap directory must be owned by the operator with mode 0700.")

    initial = directory / "initial-password"
    internal = secrets_directory / "console-metrics-token"
    if not present(initial):
        password = secrets.token_urlsafe(24).encode("ascii") if generate else prompt_password()
        create_secret(initial, password)
    if not present(internal):
        create_secret(internal, secrets.token_urlsafe(32).encode("ascii"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("secrets_directory", type=Path, help="Host directory MGMT_OPS_DIR/secrets")
    parser.add_argument("--generate", action="store_true", help="Generate a first-time password without prompting")
    args = parser.parse_args()
    try:
        prepare(args.secrets_directory, args.generate)
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning, OSError, ValueError) as error:
        parser.exit(1, f"Console authentication setup stopped. {error}\n")
    print("Console authentication files are ready.")


if __name__ == "__main__":
    main()
