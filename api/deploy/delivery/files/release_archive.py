"""Size-bounded and path-validated example deployment packages."""

from hashlib import sha256
from pathlib import PurePosixPath
import re
import shutil
import tarfile
from tempfile import TemporaryFile
from urllib.parse import urlparse
from urllib.request import urlopen


MAX_BYTES = 64 * 1024 * 1024
API_INPUTS = {"app", "alembic.ini", "pyproject.toml", "uv.lock"}
DOWNLOAD_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}


def unpack(source, role, directory):
    archive = directory / "input.tar.gz"
    payload = directory / "payload"
    payload.mkdir(mode=0o755)
    with archive.open("wb") as target:
        remaining = MAX_BYTES
        for chunk in iter(lambda: source.read(131072), b""):
            remaining -= len(chunk)
            if remaining < 0:
                raise ValueError("Compressed artifact exceeds size limit")
            target.write(chunk)
    extracted = 0
    with tarfile.open(archive, "r:gz") as package:
        for position, member in enumerate(package):
            relative = PurePosixPath(member.name)
            if not relative.parts and member.isdir():
                continue
            if (role == "api" and relative == PurePosixPath("app/alembic/versions/.keep")
                    and member.isreg() and member.size == 0):
                continue
            if (position >= 5000 or relative.is_absolute() or not relative.parts
                    or any(not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", part) for part in relative.parts)
                    or (role == "api" and relative.parts[0] not in API_INPUTS)
                    or not (member.isreg() or member.isdir())):
                raise ValueError("Unexpected artifact entry")
            target = payload.joinpath(*relative.parts)
            if member.isdir():
                target.mkdir(mode=0o755, parents=True, exist_ok=True)
                continue
            extracted += member.size
            if extracted > MAX_BYTES:
                raise ValueError("Uncompressed artifact exceeds size limit")
            target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            with package.extractfile(member) as contents, target.open("xb") as output:
                shutil.copyfileobj(contents, output)
            target.chmod(0o644)
    required = (
        (payload / "index.html").is_file() and (payload / "assets").is_dir()
        if role == "web"
        else (payload / "app/main.py").is_file()
        and all((payload / name).is_file() for name in API_INPUTS - {"app"})
    )
    if not required:
        raise ValueError("Incomplete deploy artifact")
    return payload


def verified_download(settings, role, directory):
    url = settings["url"]
    expected = settings["sha256"]
    parsed = urlparse(url)
    if (parsed.scheme != "https" or parsed.hostname not in DOWNLOAD_HOSTS
            or parsed.username or not re.fullmatch(r"[a-f0-9]{64}", expected)):
        raise ValueError("invalid GitHub release download")
    with urlopen(url, timeout=45) as source, TemporaryFile() as binary:
        if urlparse(source.geturl()).hostname not in DOWNLOAD_HOSTS:
            raise ValueError("invalid GitHub release host")
        size = 0
        digest = sha256()
        for chunk in iter(lambda: source.read(131072), b""):
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError("compressed artifact exceeds size limit")
            digest.update(chunk)
            binary.write(chunk)
        if digest.hexdigest() != expected:
            raise ValueError("artifact checksum mismatch")
        binary.seek(0)
        unpack(binary, role, directory)
