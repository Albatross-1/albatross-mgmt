#!/usr/bin/env python3
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen


SERVICE = {"web": "nginx.service", "api": "fastapi.service"}
DOCUMENT_ROOT = Path("/var/www/albatross")
NGINX = Path("/etc/nginx/nginx.conf")
API_ENV = "/etc/albatross/example-api.env"
API_ROOT = Path("/opt/albatross-api-releases")
OVERRIDE = Path("/etc/systemd/system/fastapi.service.d/40-albatross-release.conf")
SITE_LOCATION = "        location / {"
HTML_LOCATION = """        location = /index.html {
            add_header Cache-Control "no-store" always;
            add_header X-Albatross-Node "__NODE_HASH__" always;
            etag off;
            if_modified_since off;
        }

"""


def run(*args, timeout=90):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout).stdout


def unit_active(unit):
    return subprocess.run(
        ("systemctl", "is-active", "--quiet", unit), timeout=10
    ).returncode == 0


def write(path, data):
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            os.fchmod(output.fileno(), 0o644)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def response(port, path):
    with urlopen(f"http://127.0.0.1:{port}{path}", timeout=6) as result:
        return result.headers, result.read(2_000_000)


def health(role, node, revision=None, port=8000):
    node_hash = hashlib.sha256(node.encode()).hexdigest()[:24]
    if role == "web":
        headers, _ = response(80, "/healthz")
    else:
        headers, body = response(port, "/api/v1/utils/health-check/")
        if json.loads(body) is not True:
            raise ValueError("health")
        ready, body = response(port, "/api/v1/utils/db-readiness/")
        if json.loads(body) is not True or ready["X-Albatross-Node"] != node_hash:
            raise ValueError("readiness")
        if revision and headers["X-Albatross-Release"] != revision:
            raise ValueError("revision")
    if headers["X-Albatross-Node"] != node_hash:
        raise ValueError("node")


def check_health(role, node, revision=None, port=8000):
    for _ in range(15):
        try:
            health(role, node, revision, port)
            return
        except (OSError, ValueError):
            time.sleep(2)
    raise ValueError("health")


def node_os(expected, address):
    os_id = next(line.partition("=")[2].strip('"')
                 for line in Path("/etc/os-release").read_text().splitlines()
                 if line.startswith("ID="))
    names = {"amzn": "Amazon Linux", "ubuntu": "Ubuntu"}
    if names.get(os_id) != expected:
        raise ValueError("distribution")
    addresses = {info["local"]
                 for device in json.loads(run("ip", "-j", "-4", "address", "show"))
                 for info in device["addr_info"]}
    if address not in addresses:
        raise ValueError("private address")
    return names[os_id]


def prepare_web(payload, work, revision, address, distribution, node):
    index = (payload / "index.html").read_text()
    for marker, value in {
        "__ALBATROSS_WEB_OS__": distribution,
        "__ALBATROSS_WEB_IP__": address,
        "__ALBATROSS_WEB_REVISION__": revision,
    }.items():
        if index.count(marker) != 1:
            raise ValueError("HTML metadata")
        index = index.replace(marker, value)
    (work / "index.html").write_text(index)
    config = NGINX.read_text()
    location = HTML_LOCATION.replace("__NODE_HASH__", hashlib.sha256(node.encode()).hexdigest()[:24])
    if location not in config:
        if config.count(SITE_LOCATION) != 1:
            raise ValueError("Nginx configuration")
        (work / "nginx.conf").write_text(config.replace(SITE_LOCATION, location + SITE_LOCATION))
        run("/usr/sbin/nginx", "-t", "-c", str(work / "nginx.conf"))
    # Every node receives the fingerprinted assets before any node advertises them.
    for source in sorted((payload / "assets").iterdir()):
        if not fingerprinted(source.relative_to(payload)):
            continue
        target = DOCUMENT_ROOT / "assets" / source.name
        if not target.exists():
            write(target, source.read_bytes())
        elif target.read_bytes() != source.read_bytes():
            raise ValueError("asset filename collision")


def fingerprinted(relative):
    return len(relative.parts) == 2 and relative.parts[0] == "assets" and (
        re.fullmatch(r".+-[A-Za-z0-9_-]{8}\.(js|css)", relative.name) is not None
    )


def public_files(payload):
    for source in payload.rglob("*"):
        relative = source.relative_to(payload)
        if source.is_file() and relative != Path("index.html") and not fingerprinted(relative):
            yield source, relative


def activate_web(payload, work, revision, node):
    if (work / "nginx.conf").exists():
        write(NGINX, (work / "nginx.conf").read_bytes())
        run("systemctl", "reload", SERVICE["web"])
    for source, relative in public_files(payload):
        target = DOCUMENT_ROOT / relative
        target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        write(target, source.read_bytes())
    write(DOCUMENT_ROOT / "index.html", (work / "index.html").read_bytes())
    node_hash = hashlib.sha256(node.encode()).hexdigest()[:24]
    evidence = ("HTTP",)
    for _ in range(20):
        try:
            headers, html = response(80, "/login")
        except OSError:
            evidence = ("HTTP",)
        else:
            evidence = tuple(name for name, matches in (
                ("release", revision.encode() in html),
                ("cache", headers["Cache-Control"] == "no-store"),
                ("node", headers["X-Albatross-Node"] == node_hash),
            ) if not matches)
            if not evidence:
                return
        # Reload is asynchronous and an earlier worker can answer until it drains.
        time.sleep(0.5)
    raise ValueError("Nginx login verification: " + ", ".join(evidence))


def api_command(release, port):
    return [str(release / ".venv/bin/uvicorn"), "app.main:app",
            "--host", "0.0.0.0" if port == 8000 else "127.0.0.1", "--port", str(port)]


def prepare_api(payload, release, revision, node):
    if not (release / ".verified").exists():
        if release.exists():
            shutil.rmtree(release)
        release.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        shutil.copytree(payload, release)
        release.chmod(0o755)
        shutil.chown(release, user="albatross-api")
        run("runuser", "-u", "albatross-api", "--", "env", "UV_NO_PROGRESS=1",
            "/usr/local/bin/albatross-uv", "sync", "--locked", "--no-dev",
            "--directory", str(release), timeout=720)
        shutil.chown(release, user="root")
    unit = f"albatross-api-check-{revision[:12]}.service"
    try:
        run("systemd-run", "--collect", f"--unit={unit}",
            "--property=User=albatross-api",
            f"--property=WorkingDirectory={release}",
            f"--property=EnvironmentFile={API_ENV}",
            "--property=StandardOutput=null", "--property=StandardError=null",
            "--property=RuntimeMaxSec=90", "--setenv=PGCONNECT_TIMEOUT=3",
            f"--setenv=ALBATROSS_NODE_ID={node}", f"--setenv=ALBATROSS_RELEASE={revision}",
            *api_command(release, 18080))
        check_health("api", node, revision, port=18080)
        write(release / ".verified", b"")
    finally:
        subprocess.run(("systemctl", "stop", unit), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=30)


def activate_api(release, revision, node):
    OVERRIDE.parent.mkdir(mode=0o755, exist_ok=True)
    override = (
        f"[Service]\nWorkingDirectory={release}\n"
        f"Environment=ALBATROSS_RELEASE={revision}\nExecStart=\n"
        f"ExecStart=/usr/bin/env ALBATROSS_NODE_ID={node} {' '.join(api_command(release, 8000))}\n"
    )
    write(OVERRIDE, override.encode())
    run("systemctl", "daemon-reload")
    run("systemctl", "try-restart", SERVICE["api"])
    check_health("api", node, revision)


def retain_api_releases(revision, work):
    retained = {revision}
    original = work / "original-0"
    if original.exists():
        previous = re.search(r"^WorkingDirectory=(.*)$", original.read_text(), re.MULTILINE)
        if previous and Path(previous[1]).parent == API_ROOT:
            retained.add(Path(previous[1]).name)
    for directory in API_ROOT.iterdir():
        if directory.name not in retained and re.fullmatch("[a-f0-9]{40}", directory.name):
            shutil.rmtree(directory)


def original_files(role, payload):
    if role == "api":
        return [OVERRIDE]
    public = [DOCUMENT_ROOT / relative for _, relative in public_files(payload)]
    return [NGINX, DOCUMENT_ROOT / "index.html", *public]


def backup(payload, role, work):
    files = original_files(role, payload)
    for i, original in enumerate(files):
        if original.exists():
            shutil.copyfile(original, work / f"original-{i}")
    (work / "originals").write_text(json.dumps([str(path) for path in files]))


def rollback(role, work, node):
    for i, name in enumerate(json.loads((work / "originals").read_text())):
        path = Path(name)
        previous = work / f"original-{i}"
        if previous.exists():
            write(path, previous.read_bytes())
        elif i == 0 or role == "web":
            path.unlink(missing_ok=True)
    if role == "web":
        run("systemctl", "reload", SERVICE[role])
    else:
        run("systemctl", "daemon-reload")
        run("systemctl", "try-restart", SERVICE[role])
    check_health(role, node)


def main():
    action, role, revision, address, node, distribution, path = sys.argv[1:]
    if not re.fullmatch("[a-f0-9]{40}", revision) or not re.fullmatch("i-[a-f0-9]{8,17}", node):
        raise ValueError("identity")
    if not ipaddress.IPv4Address(address).is_private:
        raise ValueError("address")
    work = Path(path)
    payload = work / "payload"
    release = API_ROOT / revision
    if action == "download":
        from release_archive import verified_download
        verified_download(json.loads(sys.stdin.read(8193)), role, work)
    elif action == "probe":
        node_os(distribution, address)
        if not unit_active(SERVICE[role]):
            print("inactive")
            return
        health(role, node)
        print("active")
    elif action == "prepare":
        if not unit_active(SERVICE[role]):
            raise ValueError("service stopped")
        if role == "web":
            prepare_web(payload, work, revision, address, node_os(distribution, address), node)
        else:
            prepare_api(payload, release, revision, node)
        backup(payload, role, work)
    elif action == "activate":
        if not unit_active(SERVICE[role]):
            raise ValueError("service stopped")
        if role == "web":
            activate_web(payload, work, revision, node)
            health(role, node)
        else:
            activate_api(release, revision, node)
    elif action == "rollback":
        rollback(role, work, node)
    elif action == "complete" and role == "api":
        retain_api_releases(revision, work)
    else:
        raise ValueError("action")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        reason = type(error).__name__
        if isinstance(error, ValueError) and str(error).startswith("Nginx login verification: "):
            reason = str(error)
        print(f"Node {sys.argv[1]} failed ({reason})", file=sys.stderr)
        sys.exit(1)
