"""Stage an official team release without changing the operator's checkout."""

import argparse
import errno
import json
import re
import stat
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile


VERSION = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*)?")
ORIGIN = re.compile(
    r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"albatross-1/albatross-mgmt(?:\.git)?/?",
    re.IGNORECASE,
)
TEAM_MAIN = "refs/albatross/team-release-main"
PACKAGE_DIR = "deploy/releases"
COMPOSE_IMAGES = {
    "MGMT_FE_IMAGE": {"albatross-mgmt-web"},
    "MGMT_API_IMAGE": {"albatross-mgmt-api"},
    "MGMT_WORKER_IMAGE": {"albatross-mgmt-api", "albatross-mgmt-worker"},
}
ANSIBLE_IMAGE = "MGMT_ANSIBLE_IMAGE"
IMAGE_PACKAGES = {
    **COMPOSE_IMAGES,
    ANSIBLE_IMAGE: {"albatross-mgmt-api", "albatross-mgmt-ansible", "albatross-mgmt-ansible-runner"},
}
PIN = re.compile(r"ghcr\.io/albatross-1/([a-z0-9-]+)@sha256:[a-f0-9]{64}")
REQUIRED_FILES = (
    "deploy/compose.yaml",
    "deploy/ansible/configure-terraform-sandbox.yml",
    "deploy/scripts/terraform-sandbox.py",
    "deploy/scripts/albatross-ansible-web.service",
    "deploy/scripts/ansible-web-worker.py",
)


class ReleaseError(Exception):
    """A release could not be resolved or prepared safely."""


def git(checkout, *args, output=subprocess.PIPE):
    try:
        result = subprocess.run(
            ["git", "-C", str(checkout), *args],
            stdout=output, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", check=True, timeout=90,
        )
    except (subprocess.SubprocessError, OSError):
        raise ReleaseError(f"팀 릴리스의 Git {args[0]} 작업에 실패했습니다.") from None
    return result.stdout


def check_origin(checkout):
    top = Path(git(checkout, "rev-parse", "--show-toplevel").strip()).resolve()
    if top != checkout:
        raise ReleaseError("팀 저장소의 루트에서 업데이트를 실행하세요.")
    url = git(checkout, "remote", "get-url", "origin").strip()
    if not ORIGIN.fullmatch(url):
        raise ReleaseError("origin이 Albatross-1/albatross-mgmt 공식 저장소를 가리켜야 합니다.")


def release_version(value):
    if len(value) > 128 or not VERSION.fullmatch(value):
        raise ReleaseError("팀 릴리스 버전은 v1.2.3 또는 v1.2.3-rc.1 형식이어야 합니다.")
    return value


def parse_package(content):
    images = {}
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        reference = PIN.fullmatch(value)
        if (not separator or key not in IMAGE_PACKAGES or key in images
                or not reference or reference[1] not in IMAGE_PACKAGES[key]):
            raise ReleaseError("릴리스 파일에 지원하지 않거나 고정되지 않은 이미지 설정이 있습니다.")
        images[key] = value
    if missing := IMAGE_PACKAGES.keys() - images.keys():
        raise ReleaseError(f"릴리스 파일에 이미지 설정이 빠졌습니다. {', '.join(sorted(missing))}")
    return images


def resolve_release(checkout, version, package):
    check_origin(checkout)
    if version is not None:
        version = release_version(version)
    if package is None:
        git(checkout, "fetch", "--no-tags", "--no-write-fetch-head", "origin",
            f"refs/heads/main:{TEAM_MAIN}")
        main = git(checkout, "rev-parse", "--verify", f"{TEAM_MAIN}^{{commit}}").strip()
        if version is None:
            version = release_version(git(checkout, "show", f"{main}:{PACKAGE_DIR}/team-version").strip())
            if "-" in version:
                raise ReleaseError("팀 공용 릴리스는 정식 버전을 지정해야 합니다.")
        content = git(checkout, "show", f"{main}:{PACKAGE_DIR}/{version}.env")
    else:
        if version is None or package.name != f"{version}.env":
            raise ReleaseError("로컬 이미지 설정 파일 이름과 명시한 릴리스 버전을 맞추세요.")
        content = package.read_text(encoding="utf-8")
    images = parse_package(content)
    tag = f"refs/tags/{version}"
    # Git rejects a moved tag without a force refspec. Never replace the local tag.
    git(checkout, "fetch", "--no-tags", "--no-write-fetch-head", "origin", f"{tag}:{tag}")
    source = git(checkout, "rev-parse", "--verify", f"{tag}^{{commit}}").strip()
    return version, source, images


def extract_release(checkout, source, destination):
    def extract_member(member, target):
        if not (member.isfile() or member.isdir()):
            raise ReleaseError("팀 릴리스에 일반 파일 또는 디렉터리가 아닌 항목이 있습니다.")
        return tarfile.data_filter(member, target)

    with TemporaryFile() as archive:
        git(checkout, "archive", "--format=tar", source, output=archive)
        archive.seek(0)
        with tarfile.open(fileobj=archive, mode="r:") as bundle:
            bundle.extractall(destination, filter=extract_member)


def checked_source(path):
    if path.is_symlink() or not path.is_dir() or any(not (path / name).is_file() for name in REQUIRED_FILES):
        raise ReleaseError("팀 릴리스에 Compose 또는 호스트 실행기 파일이 빠졌습니다.")
    return path


def allow_container_reads(source):
    # The archive contains public sources. Docker bind-mounts some directories for a different UID.
    # The release directory above source and its metadata retain their operator-only modes.
    for directory, _, _ in source.walk():
        if stat.S_IMODE(directory.stat().st_mode) != 0o755:
            directory.chmod(0o755)


def private_file(path, content):
    with path.open("x", encoding="utf-8", newline="\n") as file:
        file.write(content)
    path.chmod(0o600)


def stage(checkout, ops_dir, version=None, package=None):
    checkout = checkout.resolve(strict=True)
    ops_dir = ops_dir.resolve(strict=True)
    if not ops_dir.is_dir():
        raise ReleaseError("기존 관리 운영 디렉터리가 필요합니다.")
    version, source, images = resolve_release(checkout, version, package)
    metadata = {"version": version, "source": source, "images": images}
    pins = "".join(f"{key}={images[key]}\n" for key in COMPOSE_IMAGES)
    releases = ops_dir / "releases"
    if releases.is_symlink():
        raise ReleaseError("릴리스 준비 디렉터리는 운영 디렉터리의 일반 하위 경로여야 합니다.")
    releases.mkdir(mode=0o700, exist_ok=True)
    staged = releases / version
    if not staged.exists() and not staged.is_symlink():
        with TemporaryDirectory(dir=releases, prefix=".prepare-") as directory:
            prepared = Path(directory) / "release"
            prepared.mkdir(mode=0o700)
            source_root = prepared / "source"
            source_root.mkdir(mode=0o755)
            extract_release(checkout, source, source_root)
            checked_source(source_root)
            private_file(prepared / "images.env", pins)
            private_file(prepared / "release.json", json.dumps(metadata, sort_keys=True) + "\n")
            try:
                prepared.rename(staged)
            except OSError as exc:
                if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not staged.is_dir():
                    raise
    if staged.is_symlink() or not staged.is_dir():
        raise ReleaseError("기존 릴리스 준비 경로가 일반 디렉터리가 아닙니다.")
    image_file, record = staged / "images.env", staged / "release.json"
    if image_file.is_symlink() or record.is_symlink():
        raise ReleaseError("기존 릴리스에 잘못된 파일 경로가 있습니다.")
    if (json.loads(record.read_text(encoding="utf-8")) != metadata
            or image_file.read_text(encoding="utf-8") != pins):
        raise ReleaseError("기존 릴리스의 소스 또는 고정 이미지가 바뀌었습니다. 새 릴리스 버전을 사용하세요.")
    source_root = checked_source(staged / "source")
    allow_container_reads(source_root)
    return {
        "version": version,
        "root": str(source_root),
        "image_file": str(image_file),
        "ansible_image": images[ANSIBLE_IMAGE],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["stage"])
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--ops-dir", required=True, type=Path)
    parser.add_argument("--version")
    parser.add_argument("--package", type=Path)
    args = parser.parse_args()
    try:
        result = stage(args.checkout, args.ops_dir, args.version, args.package)
    except ReleaseError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (OSError, ValueError, tarfile.TarError):
        print("팀 릴리스의 파일 또는 운영 경로를 확인하세요.", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
