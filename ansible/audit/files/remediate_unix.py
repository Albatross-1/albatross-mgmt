#!/usr/bin/env python3
"""Dry-run-first remediation for automatically assessed Unix KISA controls."""

import argparse
import base64
import ctypes
import fcntl
import json
import grp
import shlex
import os
import pwd
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import audit_node
import kisa_controls


FILE_CODES = ("U-16", "U-18", "U-19", "U-20", "U-21", "U-22", "U-29")
ACCOUNT_CODES = ("U-04", "U-05", "U-10")
AUDITD_CODE = "linux.auditd.service"
ACCOUNT_FILES = ("/etc/passwd", "/etc/shadow", "/etc/group", "/etc/gshadow")
BACKUP_ROOT = Path("/var/backups/kisa")
LOCK_PATH = Path("/run/lock/kisa-remediation.lock")
COMMAND_STDERR = []


class RemediationError(ValueError):
    pass


def _platform():
    release = {}
    for path in (Path("/etc/os-release"), Path("/usr/lib/os-release")):
        try:
            lines = path.read_text().splitlines()
        except FileNotFoundError:
            continue
        for line in lines:
            key, separator, value = line.partition("=")
            if separator and key in {"ID", "ID_LIKE", "PRETTY_NAME"}:
                release[key] = " ".join(shlex.split(value))
        break
    return {"id": release.get("ID", ""), "like": release.get("ID_LIKE", "").split(),
            "label": release.get("PRETTY_NAME", "Linux")}


def _auditd_packaging(platform):
    family = {platform["id"], *platform.get("like", ())}
    if family & {"debian", "ubuntu"}:
        return ("apt-get", "auditd")
    if family & {"rhel", "fedora", "centos", "rocky", "almalinux", "amzn"}:
        manager = next((name for name in ("dnf", "yum") if shutil.which(name)), None)
        if manager:
            return (manager, "audit")
    return None


def _emit(code, status, evidence, *, changed=False, before=None, message="", detail=""):
    assessment = {"not_applicable": "not_applicable", "unknown": "error"}.get(status, "automatic")
    status = "unknown" if status == "not_applicable" else status
    items = [{"source": "KISA remediation", "observed": evidence, "result": status}]
    result = {
        "schema_version": 1,
        "code": code,
        "scope": "Linux",
        "title": kisa_controls.CATALOG[code]["title"],
        "status": status,
        "assessment": assessment,
        "reason_code": "remediation_result",
        "evidence": evidence,
        "evidence_items": items,
        "changed": changed,
        "message": message,
        "detail": "\n".join(item for item in (*COMMAND_STDERR, detail) if item),
    }
    if before is not None:
        result["before"] = {"status": before[0], "evidence": before[1]}
    return result


def _run(*argv, check=True):
    result = subprocess.run(argv, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.stderr:
        COMMAND_STDERR.append(f"$ {' '.join(argv)}\n{result.stderr.rstrip()}")
    if check and result.returncode:
        raise RemediationError(f"{Path(argv[0]).name} 실행에 실패했습니다 (exit {result.returncode}).")
    return result


def _root_required():
    if os.geteuid() != 0:
        raise RemediationError("--apply와 --rollback은 root 권한이 필요합니다.")


def _private_backup_directory(path, *, create=False):
    if not path.is_absolute() or ".." in path.parts or path == Path("/"):
        raise RemediationError("절대 백업 경로를 지정하세요.")
    if path.parent.resolve() != path.parent:
        raise RemediationError("백업 상위 경로에 심볼릭 링크가 있습니다.")
    if create:
        if not path.parent.exists():
            _private_backup_directory(path.parent, create=True)
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
        raise RemediationError("백업 경로는 root만 접근할 수 있는 디렉터리여야 합니다.")


def _latest_backup(code):
    root = BACKUP_ROOT / code
    if not root.exists():
        raise RemediationError("복구할 백업이 없습니다.")
    for path in (BACKUP_ROOT, root):
        _private_backup_directory(path)
    candidates = sorted((item for item in root.iterdir() if item.is_dir() and not item.is_symlink()),
                        key=lambda item: item.name)
    if not candidates:
        raise RemediationError("복구할 백업이 없습니다.")
    _private_backup_directory(candidates[-1])
    return candidates[-1]


def _safe_regular(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise RemediationError(f"일반 파일 및 단일 링크인지 확인하세요: {path.name}")
    return info


def _backup(code, paths, extra=None, *, metadata_only=False):
    _root_required()
    root = BACKUP_ROOT / code
    for protected in (BACKUP_ROOT, root):
        _private_backup_directory(protected, create=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    destination = root / stamp
    destination.mkdir(mode=0o700)
    manifest = {"files": [], "extra": extra or {}, "metadata_only": metadata_only}
    try:
        for index, raw_path in enumerate(paths):
            path = Path(raw_path)
            try:
                info = _safe_regular(path)
            except FileNotFoundError:
                manifest["files"].append({"path": str(path), "present": False})
                continue
            name = f"{index:02d}.backup"
            target = destination / name
            if not metadata_only:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                try:
                    current = os.fstat(fd)
                    if (not stat.S_ISREG(current.st_mode) or current.st_nlink != 1
                            or (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino)):
                        raise RemediationError("백업 전에 대상 파일이 바뀌었습니다. 다시 점검하세요.")
                    with os.fdopen(os.dup(fd), "rb") as source, target.open("xb") as output:
                        shutil.copyfileobj(source, output)
                    target.chmod(0o600)
                finally:
                    os.close(fd)
            record = {"path": str(path), "present": True,
                      "mode": stat.S_IMODE(info.st_mode), "uid": info.st_uid, "gid": info.st_gid}
            if not metadata_only:
                record["backup"] = name
                record["xattrs"] = {key: base64.b64encode(os.getxattr(path, key)).decode("ascii")
                                    for key in os.listxattr(path)}
            manifest["files"].append(record)
        manifest_path = destination / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, sort_keys=True) + "\n", encoding="utf-8")
        manifest_path.chmod(0o600)
        return destination
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        raise


def _restore(code):
    _root_required()
    backup = _latest_backup(code)
    manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
    metadata_only = manifest.get("metadata_only", False)
    for item in manifest["files"]:
        path = Path(item["path"])
        if not item["present"]:
            if path.exists() or path.is_symlink():
                raise RemediationError(f"백업 뒤 새로 생긴 파일을 안전하게 복구할 수 없습니다: {path.name}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        if metadata_only:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                os.fchown(fd, item["uid"], item["gid"])
                os.fchmod(fd, item["mode"])
            finally:
                os.close(fd)
            continue
        source = backup / item["backup"]
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".kisa-rollback-", delete=False) as stream:
                temporary = Path(stream.name)
                with source.open("rb") as original:
                    shutil.copyfileobj(original, stream)
                os.fchown(stream.fileno(), item["uid"], item["gid"])
                os.fchmod(stream.fileno(), item["mode"])
                attributes = item.get("xattrs")
                if attributes is None:
                    attributes = {key: base64.b64encode(os.getxattr(path, key)).decode("ascii")
                                  for key in os.listxattr(path)} if path.exists() else {}
                for key, value in attributes.items():
                    os.setxattr(stream.fileno(), key, base64.b64decode(value))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    extra = manifest.get("extra", {})
    for item in extra.get("ownership", []):
        path = Path(item["path"])
        try:
            current = path.lstat()
        except FileNotFoundError:
            raise RemediationError("UID 변경 전 소유권을 복구할 경로가 없습니다.") from None
        if (current.st_dev, current.st_ino, stat.S_IFMT(current.st_mode)) != (
                item["dev"], item["ino"], item["type"]):
            raise RemediationError("UID 변경 후 홈 파일이 바뀌었습니다. 소유권을 수동 확인하세요.")
        os.chown(path, item["uid"], item["gid"], follow_symlinks=False)
    return extra


def _assessment(code):
    if code in FILE_CODES:
        return kisa_controls.file_metadata(code)
    if code in ACCOUNT_CODES:
        return kisa_controls.account_observations().get(code, ("unknown", "계정 파일을 읽지 못했습니다."))
    if code == AUDITD_CODE:
        finding = audit_node.auditd_finding(_platform())
        return finding["status"], finding["evidence"]
    raise RemediationError(f"지원하지 않는 Unix 항목입니다: {code}")


def _metadata_apply(code, *, accept_shadow_group_impact=False):
    before = _assessment(code)
    if code == "U-18" and not accept_shadow_group_impact:
        return _emit(code, *before, before=before, detail=_shadow_detail(),
                     message="점검만 수행했습니다. 권한 변경에는 --accept-shadow-group-impact가 필요합니다.")
    if before[0] != "fail":
        return _emit(code, *before, before=before, message="점검 결과에 따라 변경하지 않았습니다.")
    paths = kisa_controls.file_paths(code)
    _, limit, owners, optional = kisa_controls.FILE_CONTROLS[code]
    pending = []
    for raw_path in paths:
        path = Path(raw_path)
        try:
            info = _safe_regular(path)
        except FileNotFoundError:
            if optional:
                continue
            raise RemediationError("필수 대상 파일이 없습니다.") from None
        owner = 0 if not kisa_controls.uid_allowed(info.st_uid, owners) else info.st_uid
        mode = stat.S_IMODE(info.st_mode) & limit
        if (owner, mode) != (info.st_uid, stat.S_IMODE(info.st_mode)):
            pending.append((path, info, owner, mode))
    if not pending:
        raise RemediationError("판정과 변경 대상이 일치하지 않습니다. 다시 점검하세요.")
    detail = _shadow_detail() if code == "U-18" else ""
    _backup(code, paths, metadata_only=True)
    try:
        for path, info, owner, mode in pending:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                current = os.fstat(fd)
                if (not stat.S_ISREG(current.st_mode) or current.st_nlink != 1
                        or (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino)):
                    raise RemediationError("백업 후 대상 파일이 바뀌었습니다. 다시 점검하세요.")
                if current.st_uid != owner:
                    os.fchown(fd, owner, -1)
                os.fchmod(fd, mode)
            finally:
                os.close(fd)
        after = _assessment(code)
        if after[0] != "pass":
            raise RemediationError("변경 후 점검이 양호가 아닙니다.")
    except Exception:
        _restore(code)
        raise
    return _emit(code, "pass", after[1], changed=True, before=before, message="백업 후 권한을 수정하고 재점검했습니다.")


def _shadow_detail():
    try:
        info = Path("/etc/shadow").lstat()
        group = grp.getgrgid(info.st_gid).gr_name
    except (OSError, KeyError):
        return ""
    platform = _platform()
    if ({platform["id"], *platform.get("like", ())} & {"debian", "ubuntu"}
            and info.st_uid == 0 and group == "shadow" and stat.S_IMODE(info.st_mode) == 0o640):
        return "Debian 계열의 root:shadow 0640에서 그룹 읽기 권한을 제거하면 PAM·shadow 그룹 인증에 영향을 줄 수 있습니다."
    return ""


def _exclusive_home(name, raw_home, records):
    raw = Path(raw_home)
    home = raw.resolve()
    if (not raw.is_absolute() or raw != home or
            not any(base in home.parents for base in (Path("/home"), Path("/srv"), Path("/var/home")))):
        raise RemediationError(f"시스템 경로 또는 안전 범위 밖의 홈 소유권 변경을 거부합니다: {name}")
    homes = {record.pw_name: record.pw_dir for record in pwd.getpwall()}
    homes.update({other: row[5] for other, row in records.items()})
    for other, directory in homes.items():
        if other == name or not Path(directory).is_absolute():
            continue
        other_home = Path(directory).resolve()
        if home == other_home or home in other_home.parents:
            raise RemediationError(f"공유 홈 소유권 변경을 거부합니다: {name}")
        if other_home != Path("/") and other_home in home.parents:
            raise RemediationError(f"다른 계정의 홈 아래에 있는 경로를 변경할 수 없습니다: {name}")
    return home


def _replace_passwd_uids(changes, ownership):
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.lckpwdf() != 0:
        raise RemediationError("계정 데이터베이스 잠금에 실패했습니다.")
    path = Path(ACCOUNT_FILES[0])
    temporary = None
    try:
        info = _safe_regular(path)
        rows = path.read_text(encoding="utf-8").splitlines(keepends=True)
        pending = dict(changes)
        desired = set(pending.values())
        for index, line in enumerate(rows):
            fields = line.split(":")
            if len(fields) != 7:
                continue
            name = fields[0]
            if fields[2].isdecimal() and int(fields[2]) in desired:
                raise RemediationError("잠금 후 새 UID가 이미 사용 중입니다.")
            if name in pending:
                if fields[2] != "0":
                    raise RemediationError("잠금 후 대상 계정 UID가 변경되었습니다.")
                fields[2] = str(pending.pop(name))
                rows[index] = ":".join(fields)
        if pending:
            raise RemediationError("잠금 후 /etc/passwd에서 대상 계정을 찾지 못했습니다.")
        _backup("U-05", ACCOUNT_FILES, extra={"ownership": ownership})
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".kisa-passwd-", delete=False) as stream:
            temporary = Path(stream.name)
            os.fchown(stream.fileno(), info.st_uid, info.st_gid)
            os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode))
            for attribute in os.listxattr(path):
                os.setxattr(stream.fileno(), attribute, os.getxattr(path, attribute))
            stream.write("".join(rows).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        libc.ulckpwdf()


def _account_apply(code, account_changes, *, chown_home=False):
    before = _assessment(code)
    if before[0] != "fail":
        return _emit(code, *before, before=before, message="점검 결과에 따라 변경하지 않았습니다.")
    if code == "U-04":
        paths = ("/etc/passwd", "/etc/shadow")
        _backup(code, paths)
        try:
            _run("pwconv")
            after = _assessment(code)
            if after[0] != "pass":
                raise RemediationError("pwconv 뒤 재점검이 양호가 아닙니다.")
        except Exception:
            _restore(code)
            raise
        return _emit(code, "pass", after[1], changed=True, before=before,
                     message="passwd와 shadow를 백업하고 pwconv 후 재점검했습니다.")

    passwd = kisa_controls.local_accounts()
    records = {row[0]: row for row in passwd}
    duplicate_uids = {int(row[2]) for row in passwd if sum(int(item[2]) == int(row[2]) for item in passwd) > 1}
    if not account_changes:
        raise RemediationError("대상 계정과 새 UID를 --account NAME:UID로 명시해야 합니다.")
    current_uids = {int(row[2]) for row in passwd}
    parsed = []
    seen_names, seen_uids = set(), set()
    for value in account_changes:
        name, separator, uid_text = value.partition(":")
        if not separator or not name or name.startswith("-") or not uid_text.isdecimal() or name not in records:
            raise RemediationError("--account 형식은 기존 계정명:새UID여야 합니다.")
        uid = int(uid_text)
        if uid <= 0 or uid in current_uids or uid in seen_uids or name in seen_names:
            raise RemediationError("새 UID는 현재 또는 조치 목록에서 사용하지 않는 양수여야 합니다.")
        row = records[name]
        if code == "U-05" and not (name != "root" and int(row[2]) == 0):
            raise RemediationError("U-05 대상은 root가 아닌 UID 0 계정이어야 합니다.")
        if code == "U-10" and int(row[2]) not in duplicate_uids:
            raise RemediationError("U-10 대상은 중복 UID 그룹의 계정이어야 합니다.")
        parsed.append((name, uid))
        seen_names.add(name)
        seen_uids.add(uid)
    if code == "U-05":
        required = {row[0] for row in passwd if row[0] != "root" and int(row[2]) == 0}
    else:
        required = {row[0] for row in passwd if int(row[2]) in duplicate_uids}
        # Keep one account in each duplicate group at its current UID.
        for uid in duplicate_uids:
            group = [row[0] for row in passwd if int(row[2]) == uid]
            required.discard(group[0])
    if not required.issubset(seen_names):
        raise RemediationError("모든 대상 계정의 변경 UID를 한 번에 지정해야 합니다.")
    paths = ACCOUNT_FILES
    ownership = []
    for name, _ in parsed:
        row = records[name]
        old_uid = int(row[2])
        if code == "U-05" and not chown_home:
            continue
        home = _exclusive_home(name, row[5], records) if code == "U-05" else Path(row[5])
        candidates = []
        home_device = None
        if home.is_dir() and not home.is_symlink():
            home_device = home.stat().st_dev
            candidates.append(home)
            for parent, directories, files in os.walk(home, followlinks=False):
                if code == "U-05":
                    directories[:] = [item for item in directories
                                      if not (Path(parent) / item).is_symlink()
                                      and (Path(parent) / item).stat().st_dev == home_device]
                candidates.extend(Path(parent) / item for item in directories + files)
        if code == "U-10":
            candidates.extend((Path("/var/mail") / name, Path("/var/spool/mail") / name))
        seen_paths = set()
        for path in candidates:
            if path in seen_paths:
                continue
            seen_paths.add(path)
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if code == "U-05" and (stat.S_ISLNK(info.st_mode) or info.st_dev != home_device):
                continue
            if code == "U-05" and not stat.S_ISDIR(info.st_mode) and info.st_nlink > 1:
                raise RemediationError("하드 링크가 있는 홈 항목의 소유권 변경을 거부합니다.")
            if info.st_uid == old_uid:
                ownership.append({"path": str(path), "account": name, "uid": info.st_uid, "gid": info.st_gid,
                                  "dev": info.st_dev, "ino": info.st_ino, "type": stat.S_IFMT(info.st_mode)})
    changed = False
    try:
        if code == "U-05":
            _replace_passwd_uids(parsed, ownership)
            changed = True
            changes = dict(parsed)
            for item in ownership:
                path = Path(item["path"])
                current = path.lstat()
                if path.resolve() != path or (current.st_dev, current.st_ino, current.st_uid) != (item["dev"], item["ino"], item["uid"]):
                    raise RemediationError("백업 후 홈 항목이 변경되었습니다.")
                os.chown(path, changes[item["account"]], -1, follow_symlinks=False)
        else:
            _backup(code, paths, extra={"ownership": ownership})
            changed = True
            for name, uid in parsed:
                _run("usermod", "--uid", str(uid), name)
        after = _assessment(code)
        if after[0] != "pass":
            raise RemediationError("계정 변경 뒤 재점검이 양호가 아닙니다.")
    except Exception:
        if changed:
            _restore(code)
        raise
    return _emit(code, "pass", after[1], changed=True, before=before,
                 message="계정 데이터베이스를 백업하고 지정한 UID 변경 후 재점검했습니다.")


def _auditd_state():
    unit = audit_node.properties("auditd.service", "LoadState", "UnitFileState", "ActiveState")
    return {key: unit.get(key, "") for key in ("LoadState", "UnitFileState", "ActiveState")}


def _auditd_package_installed(platform):
    family = {platform["id"], *platform.get("like", ())}
    if family & {"debian", "ubuntu"}:
        result = _run("dpkg-query", "-W", "-f=${Status}", "auditd", check=False)
        return result.returncode == 0 and result.stdout.strip() == "install ok installed"
    if shutil.which("rpm"):
        result = _run("rpm", "-q", "audit", check=False)
        return result.returncode == 0
    return _auditd_state().get("LoadState") == "loaded"


def _auditd_observation(platform):
    state = _auditd_state()
    active_result = _run("systemctl", "is-active", "auditd.service", check=False)
    active = active_result.returncode == 0 and active_result.stdout.strip() == "active"
    audit_status = None
    if _auditd_package_installed(platform):
        result = _run("auditctl", "-s", check=False)
        if result.returncode == 0:
            audit_status = {}
            for line in result.stdout.splitlines():
                fields = line.split(None, 1)
                if len(fields) == 2 and fields[0] in {"enabled", "pid"}:
                    try:
                        audit_status[fields[0]] = int(fields[1])
                    except ValueError:
                        pass
    if audit_status is not None and not {"enabled", "pid"} <= audit_status.keys():
        audit_status = None
    return {"unit": state, "active": active, "auditctl": audit_status}


def _auditd_transition(active, platform):
    state = _auditd_state()
    if state.get("ActiveState") in ({"active"} if active else {"inactive", "failed"}):
        return
    if active:
        _run("systemctl", "start", "auditd.service")
        return

    try:
        _run("service", "auditd", "stop", check=False)
    except FileNotFoundError:
        pass

    if _auditd_state().get("ActiveState") in {"inactive", "failed"}:
        return
    _run("auditctl", "--signal", "stop", check=False)
    # auditctl sends the signal without waiting for the systemd unit to settle.
    for _ in range(20):
        if _auditd_state().get("ActiveState") in {"inactive", "failed"}:
            return
        time.sleep(0.25)


def _auditd_state_mismatches(expected, observed, *, package_installed):
    problems = []
    expected_unit = expected.get("unit", {})
    actual_unit = observed["unit"]
    expected_load = expected_unit.get("LoadState") or ("loaded" if package_installed else "not-found")
    if actual_unit.get("LoadState") != expected_load:
        problems.append(f"LoadState 기대값 {expected_load}, 실제 {actual_unit.get('LoadState')}")
    expected_enabled = expected_unit.get("UnitFileState", "")
    if actual_unit.get("UnitFileState", "") != expected_enabled:
        problems.append(
            f"UnitFileState 기대값 {expected_enabled or '(empty)'}, "
            f"실제 {actual_unit.get('UnitFileState') or '(empty)'}"
        )
    expected_active = expected_unit.get("ActiveState") == "active"
    if actual_unit.get("ActiveState") != expected_unit.get("ActiveState"):
        problems.append(
            f"ActiveState 기대값 {expected_unit.get('ActiveState')}, "
            f"실제 {actual_unit.get('ActiveState')}"
        )
    if observed["active"] != expected_active:
        problems.append(f"systemctl is-active 기대값 {'active' if expected_active else 'inactive'}, 실제 불일치")
    status = observed["auditctl"]
    expected_status = expected.get("auditctl")
    if package_installed:
        if status is None:
            problems.append("auditctl -s 실행 또는 enabled/pid 상태 해석에 실패했습니다")
        else:
            if (status.get("pid", 0) > 0) != expected_active:
                problems.append(f"auditctl -s pid={status.get('pid')}가 서비스 가동 상태와 일치하지 않습니다")
            if expected_status is not None and status.get("enabled") != expected_status.get("enabled"):
                problems.append(
                    f"auditctl -s enabled 기대값 {expected_status.get('enabled')}, "
                    f"실제 {status.get('enabled')}"
                )
    return problems


def _auditd_change(apply):
    platform = _platform()
    before = _assessment(AUDITD_CODE)
    if before[0] == "unknown":
        raise RemediationError("systemd에서 auditd 유닛 상태를 확인하지 못했습니다.")
    if before[0] == "pass":
        return _emit(AUDITD_CODE, "pass", before[1], before=before, message="auditd가 활성화되어 실행 중입니다.")
    state = _auditd_state()
    if not apply:
        return _emit(AUDITD_CODE, "fail", before[1], before=before,
                     message=f"dry-run: auditd 상태를 보정할 예정입니다 ({state}).")
    _root_required()
    installed_before = _auditd_package_installed(platform)
    auditctl_before = _auditd_observation(platform)["auditctl"] if installed_before else None
    if installed_before and auditctl_before is None:
        raise RemediationError("auditd 적용 전에 auditctl -s 상태를 확인하지 못했습니다.")
    packaging = _auditd_packaging(platform) if not installed_before else None
    if not installed_before and packaging is None:
        raise RemediationError("auditd 설치에 사용할 apt-get, dnf 또는 yum 계열을 확인하지 못했습니다.")
    _backup(AUDITD_CODE, (), extra={"unit": state, "auditctl": auditctl_before,
                                   "platform": platform["id"],
                                   "package_installed": installed_before})
    try:
        if packaging:
            manager, package = packaging
            if manager == "apt-get":
                _run(manager, "update")
            _run(manager, "install", "-y", package)
            _run("systemctl", "daemon-reload")
        _run("systemctl", "enable", "auditd.service")
        _auditd_transition(True, platform)
        observed = _auditd_observation(platform)
        after = _assessment(AUDITD_CODE)
        problems = _auditd_state_mismatches(
            {"unit": {"LoadState": "loaded", "UnitFileState": "enabled", "ActiveState": "active"}},
            observed, package_installed=True,
        )
        if problems or after[0] != "pass":
            raise RemediationError("auditd 적용 뒤 실제 상태 검증 실패: " + "; ".join(problems or ["점검 결과가 pass가 아닙니다"]))
    except Exception:
        _auditd_rollback()
        raise
    return _emit(AUDITD_CODE, "pass", after[1], changed=True, before=before,
                 message="auditd 상태를 백업하고 활성화·가동 후 재점검했습니다.")


def _auditd_rollback():
    extra = _restore(AUDITD_CODE)
    state = extra.get("unit", {})
    platform = _platform()
    if extra.get("platform") and platform["id"] != extra["platform"]:
        raise RemediationError("auditd 백업과 현재 배포판이 다릅니다.")
    installed_before = extra.get("package_installed", state.get("LoadState") != "not-found")
    if not installed_before:
        if _auditd_package_installed(platform):
            _auditd_transition(False, platform)
            _run("systemctl", "disable", "auditd.service", check=False)
            packaging = _auditd_packaging(platform)
            if packaging is None:
                raise RemediationError("auditd 패키지를 제거할 패키지 관리자를 확인하지 못했습니다.")
            manager, package = packaging
            _run(manager, "remove", "-y", package)
            _run("systemctl", "daemon-reload")
    else:
        if state.get("UnitFileState") == "enabled":
            _run("systemctl", "enable", "auditd.service")
        else:
            _run("systemctl", "disable", "auditd.service")
        _auditd_transition(state.get("ActiveState") == "active", platform)
    expected = {"unit": state, "auditctl": extra.get("auditctl")}
    observed = _auditd_observation(platform)
    problems = _auditd_state_mismatches(expected, observed, package_installed=installed_before)
    if not installed_before and _auditd_package_installed(platform):
        problems.append("백업에 없던 auditd 패키지가 설치되어 있습니다")
    if problems:
        raise RemediationError("auditd 롤백 후 백업 상태와 다릅니다: " + "; ".join(problems))
    return observed["unit"]


def execute(code, operation="preview", account_changes=(), *, chown_home=False,
            accept_shadow_group_impact=False):
    if code not in (*FILE_CODES, *ACCOUNT_CODES, AUDITD_CODE):
        raise RemediationError(f"지원하지 않는 Unix 항목입니다: {code}")
    if operation == "rollback":
        if code == AUDITD_CODE:
            _auditd_rollback()
        else:
            _restore(code)
        after = _assessment(code)
        return _emit(code, *after, changed=True,
                     message="마지막 백업을 복구하고 재점검했습니다.")
    if code == AUDITD_CODE:
        return _auditd_change(operation == "apply")
    if operation == "preview":
        before = _assessment(code)
        if code in FILE_CODES:
            return _emit(code, *before, before=before, detail=_shadow_detail() if code == "U-18" else "",
                         message="dry-run: 변경 없이 대상 상태만 확인했습니다.")
        if code == "U-04":
            message = "dry-run: 필요한 경우 pwconv를 실행할 예정입니다. /etc/passwd와 /etc/shadow를 먼저 백업합니다."
        else:
            message = "dry-run: 대상 계정과 새 UID를 지정해야 변경할 수 있습니다."
        return _emit(code, before[0] if before[0] in {"pass", "fail"} else "fail", before[1], before=before, message=message)
    if code in FILE_CODES:
        return _metadata_apply(code, accept_shadow_group_impact=accept_shadow_group_impact)
    return _account_apply(code, account_changes, chown_home=chown_home)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("control", choices=(*FILE_CODES, *ACCOUNT_CODES, AUDITD_CODE))
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--apply", action="store_true")
    operation.add_argument("--rollback", action="store_true")
    parser.add_argument("--account", action="append", default=[])
    parser.add_argument("--backup-root", type=Path)
    parser.add_argument("--chown-home", action="store_true")
    parser.add_argument("--accept-shadow-group-impact", action="store_true")
    args = parser.parse_args(argv)
    global BACKUP_ROOT
    previous_backup_root = BACKUP_ROOT
    if args.backup_root is not None:
        BACKUP_ROOT = args.backup_root
    options = {"chown_home": args.chown_home, "accept_shadow_group_impact": args.accept_shadow_group_impact}
    COMMAND_STDERR.clear()
    mode = "rollback" if args.rollback else "apply" if args.apply else "preview"
    try:
        if mode == "preview":
            result = execute(args.control, mode, args.account, **options)
        else:
            _root_required()
            LOCK_PATH.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            lock = os.open(LOCK_PATH, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result = execute(args.control, mode, args.account, **options)
            except BlockingIOError:
                raise RemediationError("다른 설정 조치가 진행 중입니다.") from None
            finally:
                os.close(lock)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        error = str(exc) if isinstance(exc, ValueError) else "백업, 권한 또는 대상 상태를 확인하세요."
        print(json.dumps({"schema_version": 1, "code": args.control, "status": "fail",
                          "scope": "Linux", "title": kisa_controls.CATALOG[args.control]["title"],
                          "reason_code": "remediation_error", "evidence": error,
                          "evidence_items": [], "changed": False,
                          "message": error, "detail": "\n".join([*COMMAND_STDERR, error])}, ensure_ascii=False))
        return 2
    finally:
        BACKUP_ROOT = previous_backup_root
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
