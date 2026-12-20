"""Materialize reviewed CCE-UNIX, CCE-DBMS and CCE-WEB fixes on the controller."""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

PIN = Path(__file__).with_name("cce_unix_revision.txt")
DBMS_PIN = Path(__file__).with_name("cce_dbms_revision.txt")
WEB_PIN = Path(__file__).with_name("cce_web_revision.txt")
REMOTE = "https://github.com/Albatross-1/CCE-UNIX.git"
DBMS_REMOTE = "https://github.com/Albatross-1/CCE-DBMS.git"
WEB_REMOTE = "https://github.com/Albatross-1/CCE-WEB.git"
CODE = re.compile(r"(?:[UD]|WEB)-[0-9]{2}|linux\.auditd\.service")
SHA = re.compile(r"[0-9a-f]{40}")
BACKUP_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z\.[A-Za-z0-9]{8}")
CONSENT = {"--accept-access-impact", "--accept-shadow-group-impact"}
LIBRARY = re.compile(r"check/(?:cce_result\.sh|lib/[a-z]+\.sh)")
SUPPORT = ("fix_common.sh", "fix_state.py")
SERVICE_FIXES = {"U-34", "U-36", "U-38", "U-43", "U-44", "U-52"}
DEPENDENCIES = {
    "fix_evidence.sh": SERVICE_FIXES | {"U-14", "U-17", "U-24", "U-27", "U-30", "U-31", "U-67"},
    "fix_service.sh": SERVICE_FIXES,
    "fix_pam.sh": {"U-02", "U-03"},
    "fix_uid_options.sh": {"U-05", "U-10"},
    "fix_metadata.sh": {"U-16", "U-18", "U-19", "U-20", "U-21", "U-22", "U-29", "U-37"},
    "fix_auditd_state.py": {"linux.auditd.service"},
    "fix_pg.sh": {"D-02", "D-03", "D-08", "D-14", "D-26"},
    "fix_pg.py": {"D-02", "D-03", "D-08", "D-14", "D-26"},
}
# --describe에는 동의가 없다고 나오지만 계획 내용에 따라 동의를 요구하는 항목.
CONDITIONAL_CONSENT = {"D-26"}


def run(argv, *, cwd=None):
    return subprocess.run(argv, cwd=cwd, check=True, timeout=45,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE).stdout


def git(root, *args):
    return run(["git", "--no-replace-objects", "-c", f"safe.directory={root.resolve()}", "-C", str(root), *args])


def is_dbms(code):
    return code.startswith("D-")


def check_name(code):
    return "auditd" if code == "linux.auditd.service" else code


def bundle_paths(code, libraries):
    name = check_name(code)
    return (f"check/{name}.sh", *libraries, f"fix/{name}-fix.sh",
            *(f"fix/{file}" for file in SUPPORT),
            *(("fix/remediation_guides.json",) if code.startswith("WEB-") else ()),
            *(f"fix/{file}" for file, codes in DEPENDENCIES.items() if code in codes))


def validate_guide(document):
    variants = document.get("platform_commands", [])
    if (document["mode"] != "manual" or document["requires_consent"]
            or not isinstance(variants, list)):
        raise ValueError("CCE 수동 안내 메타데이터가 올바르지 않습니다.")
    inputs = {item["name"] for item in document["inputs"]}
    platforms = set()
    placeholders = set()
    for variant in variants:
        platform = variant.get("platform") if isinstance(variant, dict) else None
        if not isinstance(platform, str) or not platform.strip() or platform in platforms:
            raise ValueError("CCE 배포판별 안내를 확인하세요.")
        platforms.add(platform)
    for variant in [document, *variants]:
        for key in ("command_template", "rollback_command"):
            argv = variant.get(key)
            if not isinstance(argv, list) or not argv or not all(
                isinstance(arg, str) and arg.strip() and not any(ch in arg for ch in "\r\n\0")
                for arg in argv
            ):
                raise ValueError("CCE 수동 명령 템플릿이 올바르지 않습니다.")
            placeholders.update(re.findall(r"<([^<>]+)>", " ".join(argv)))
    if placeholders != inputs or len(inputs) != len(document["inputs"]):
        raise ValueError("CCE 수동 명령의 입력값을 확인하세요.")


def display_commands(document, references=()):
    """Keep the validated argv for execution and expose copyable commands for the console."""
    commands = [{"kind": "reference", "text": line} for line in references]
    for variant in document.get("platform_commands", []):
        for kind, key in (("apply", "command_template"), ("rollback", "rollback_command")):
            commands.append({"kind": kind, "platform": variant["platform"], "text": shlex.join(variant[key])})
    return {**document, "commands": commands} if commands else document


def describe(document, code):
    if (not isinstance(document, dict) or document.get("schema_version") != 1
            or document.get("contract_version") != 2 or document.get("code") != code
            or document.get("mode") not in ("auto", "manual")
            or not all(isinstance(document.get(key), str) and document[key].strip()
                       for key in ("description", "impact", "title"))
            or type(document.get("requires_consent")) is not bool
            or not isinstance(document.get("inputs"), list)):
        raise ValueError("유효한 CCE fix 설명이 없습니다.")
    document = document.copy()
    document.pop("commands", None)
    flag = document.get("consent_flag")
    if (document["requires_consent"] and flag not in CONSENT) or (not document["requires_consent"] and flag is not None):
        raise ValueError("CCE 동의 메타데이터가 올바르지 않습니다.")
    for item in document["inputs"]:
        if (not isinstance(item, dict) or type(item.get("required")) is not bool
                or not all(isinstance(item.get(key), str) and item[key] for key in ("name", "format", "description"))
                or "example" not in item):
            raise ValueError("CCE 입력 메타데이터가 올바르지 않습니다.")
    guide_only = document.get("guide_only", False)
    if code.startswith("WEB-"):
        script = ["sudo", "bash", f"fix/{code}-fix.sh"]
        action = "--describe" if guide_only else "--apply"
        if (guide_only is not (document["mode"] == "manual") or document["inputs"]
                or (guide_only and flag)
                or document.get("command_template") != [*script, action, *([flag] if flag else [])]
                or document.get("rollback_command") != [*script, "--rollback", "--backup-id", "<backup_id>"]):
            raise ValueError("CCE-WEB 명령 템플릿이 올바르지 않습니다.")
        # WEB supplies display strings, not per-platform argv templates.
        references = document.pop("web_commands", [])
        commands = document.pop("platform_commands", references)
        if not isinstance(commands, list) or not all(isinstance(item, str) and item.strip() for item in commands):
            raise ValueError("CCE-WEB 안내 명령을 확인하세요.")
        return display_commands(document, commands)
    if type(guide_only) is not bool or (not guide_only and "platform_commands" in document):
        raise ValueError("CCE 안내 전용 표시가 올바르지 않습니다.")
    if guide_only:
        validate_guide(document)
        return display_commands(document)
    script = f"fix/{check_name(code)}-fix.sh"
    command = ["sudo", script, "--apply", *([flag] if flag else [])]
    for item in document["inputs"]:
        if item["required"]:
            command.extend([f"--{item['name']}", f"<{item['name']}>"])
    if (document.get("command_template") != command
            or document.get("rollback_command") != ["sudo", script, "--rollback", "--backup-id", "<backup_id>"]):
        raise ValueError("CCE 명령 템플릿이 올바르지 않습니다.")
    return document


def blobs(repo, sha):
    files = {}
    for record in git(repo, "ls-tree", "-rz", sha, "--", "check/", "fix/").split(b"\0"):
        metadata, _, relative = record.partition(b"\t")
        if metadata.startswith((b"100644 blob ", b"100755 blob ")):
            files[relative.decode("utf-8")] = metadata.split()[-1].decode("ascii")
    return files


def materialize(repo, files, paths, destination):
    for path in paths:
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(git(repo, "cat-file", "blob", files[path]))


def inspect(root, code):
    fix = f"fix/{check_name(code)}-fix.sh"
    if run(["/bin/bash", fix, "--contract-version"], cwd=root).strip() != b"2":
        raise ValueError("CCE fix 계약 v2가 필요합니다.")
    return describe(json.loads(run(["/bin/bash", fix, "--describe"], cwd=root)), code)


def approved(sha, dbms=False, web=False):
    pin = WEB_PIN if web else DBMS_PIN if dbms else PIN
    if not SHA.fullmatch(sha) or sha != pin.read_text().splitlines()[0]:
        name = "CCE-WEB" if web else "CCE-DBMS" if dbms else "CCE-UNIX"
        raise ValueError(f"승인된 {name} SHA를 지정하세요.")


def index(repo, sha, dbms=False, web=False):
    approved(sha, dbms, web)
    prefix = "WEB" if web else "D" if dbms else "U"
    extra = "|auditd" if prefix == "U" else ""
    pattern = re.compile(rf"fix/({prefix}-[0-9]{{2}}{extra})-fix\.sh")
    files = blobs(repo, sha)
    libraries = tuple(path for path in files if LIBRARY.fullmatch(path))
    entries = {}
    with TemporaryDirectory(prefix="cce-fix-index-") as scratch:
        root = Path(scratch)
        for path in files:
            name = pattern.fullmatch(path)
            if not name:
                continue
            code = "linux.auditd.service" if name[1] == "auditd" else name[1]
            paths = bundle_paths(code, libraries)
            if not all(file in files for file in paths):
                continue
            try:
                materialize(repo, files, paths, root)
                entries[code] = inspect(root, code)
            except (TypeError, ValueError, OSError, subprocess.SubprocessError):
                continue
    return {"revision": sha, "controls": entries,
            "fix_files": sorted({path for code in entries for path in bundle_paths(code, libraries)
                                 if path.startswith("fix/")})}


def stage(repo, sha, code, destination):
    web = code.startswith("WEB-")
    approved(sha, is_dbms(code), web)
    if not CODE.fullmatch(code):
        raise ValueError("CCE 항목 코드를 확인하세요.")
    with TemporaryDirectory(prefix="cce-fix-source-") as scratch:
        if repo is None:
            repo = Path(scratch)
            git(repo, "init", "--quiet")
            git(repo, "-c", "credential.helper=", "-c", "http.extraHeader=", "fetch", "--quiet",
                "--no-tags", "--no-recurse-submodules", "--", WEB_REMOTE if web else DBMS_REMOTE if is_dbms(code) else REMOTE, sha)
        files = blobs(repo, sha)
        libraries = tuple(path for path in files if LIBRARY.fullmatch(path))
        materialize(repo, files, bundle_paths(code, libraries), destination)
    return inspect(destination, code)


def arguments(request):
    metadata = describe(request["metadata"], request["code"])
    if metadata.get("guide_only"):
        raise ValueError("안내 전용 항목입니다. --describe의 수동 조치 명령을 확인하세요.")
    operation = request["operation"]
    if operation not in ("dry-run", "apply", "rollback"):
        raise ValueError("CCE fix 작업 모드를 확인하세요.")
    if metadata["mode"] == "manual" and operation == "apply" and request["manual_confirm"] is not True:
        raise ValueError("수동 항목을 적용하려면 kisa_manual_confirm=true가 필요합니다.")
    options = ["--" + operation]
    backup_root = request["backup_root"]
    if not isinstance(backup_root, str) or not Path(backup_root).is_absolute() or backup_root == "/":
        raise ValueError("절대 백업 경로를 지정하세요.")
    options.extend(["--backup-root", backup_root])
    backup_id = request["backup_id"]
    if operation == "rollback":
        if not isinstance(backup_id, str) or not BACKUP_ID.fullmatch(backup_id):
            raise ValueError("롤백에는 kisa_backup_id가 필요합니다.")
        return [*options, "--backup-id", backup_id]
    if backup_id:
        raise ValueError("kisa_backup_id는 롤백에만 사용합니다.")
    policy = request["policy"]
    if not isinstance(policy, dict):
        raise ValueError("kisa_policy는 JSON 객체여야 합니다.")
    fields = {field["name"]: field for field in metadata["inputs"]}
    if policy:
        if "policy-json" not in fields:
            raise ValueError("이 항목은 정책 JSON을 받지 않습니다.")
        options.extend(["--policy-json", json.dumps(policy, ensure_ascii=False)])
    flag = metadata["consent_flag"]
    if operation == "apply" and flag and request["consent"].get(flag) is not True:
        raise ValueError(f"{flag} 동의가 필요합니다.")
    if operation == "apply" and flag:
        options.append(flag)
    if operation == "apply" and not flag and request["code"] in CONDITIONAL_CONSENT:
        accepted = [name for name, value in request["consent"].items() if value is True]
        if set(accepted) - CONSENT:
            raise ValueError("허용된 동의 옵션만 지정하세요.")
        options.extend(accepted)
    inputs = request["inputs"]
    if is_dbms(request["code"]) and inputs:
        raise ValueError("DBMS 항목은 여기서 --role 등 입력값을 받지 않습니다. 역할을 직접 지정하려면 DB 서버에서 조치 스크립트를 실행하세요.")
    if not isinstance(inputs, dict) or inputs.keys() - (fields.keys() - {"policy-json"}):
        raise ValueError("CCE fix 설명에 있는 입력만 지정하세요.")
    for name, value in inputs.items():
        format_name = fields[name]["format"]
        if request["code"] == "U-38" and name == "allow-services" and format_name == "csv":
            if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9@._-]+(,[A-Za-z0-9@._-]+)*", value):
                raise ValueError("U-38 허용 서비스 목록을 확인하세요.")
            options.extend(["--allow-services", value])
            continue
        if format_name == "flag":
            if value is not True:
                raise ValueError(f"{name} 플래그는 true로 지정하세요.")
            options.append("--" + name)
            continue
        pattern = {"account-name": r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*[$]?",
                   "group-name": r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*[$]?",
                   "name:uid": r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*[$]?:[0-9]+"}[format_name]
        values = value if isinstance(value, list) else [value]
        for item in values:
            if not isinstance(item, str) or not re.fullmatch(pattern, item):
                raise ValueError(f"{name} 입력 형식을 확인하세요.")
            options.extend(["--" + name, item])
    return options


def validate_consent(data):
    required, flag = data.get("consent_required"), data.get("consent_flag")
    if type(required) is not bool or (flag not in CONSENT if required else flag is not None):
        raise ValueError("CCE fix 결과의 동의 정보가 올바르지 않습니다.")


def partial(data, rc):
    """계획한 변경은 적용돼 롤백할 수 있지만 수동 조치가 남은 CCE-DBMS 결과."""
    return (is_dbms(data["code"]) and rc == 1 and data["operation"] == "apply" and data["outcome"] == "incomplete"
            and data["reason_code"] == "manual_action_required" and data["changed"]
            and data.get("backup_id") is not None and data["rollback"] == "not_requested")


def web_result(data):
    """Translate CCE-WEB v2 results before applying the shared result checks."""
    messages = data["messages"]
    if not isinstance(messages, list) or not all(isinstance(line, str) for line in messages):
        raise ValueError("CCE-WEB 결과 메시지를 확인하세요.")
    outcomes = {"would_change": "planned", "already_compliant": "no_change"}
    return {**data, "outcome": outcomes.get(data["outcome"], data["outcome"]),
            "reason_code": data["reason"], "message": "\n".join(messages),
            "plan": data.get("changes", [])}


def validate_result(data, code, operation, rc):
    if code.startswith("WEB-") and isinstance(data, dict) and "reason" in data:
        data = web_result(data)
    if (not isinstance(data, dict) or data.get("schema_version") != 1
            or data.get("contract_version") != 2 or data.get("code") != code
            or type(data.get("changed")) is not bool or rc not in range(4)
            or not all(isinstance(data.get(key), str) and data[key] for key in ("outcome", "reason_code", "rollback"))
            or not isinstance(data.get("plan"), list) or not all(isinstance(item, str) for item in data["plan"])):
        raise ValueError("CCE fix 결과 JSON을 확인하세요.")
    actual = data.get("operation")
    if actual != operation and not (actual == "dry-run" and (rc == 2 or (code == "U-18" and operation == "apply" and not data["changed"]))):
        raise ValueError("CCE fix 결과의 작업 모드가 요청과 다릅니다.")
    backup = data.get("backup_id")
    if backup is not None and (not isinstance(backup, str) or not BACKUP_ID.fullmatch(backup)):
        raise ValueError("CCE fix 백업 ID가 올바르지 않습니다.")
    success = {"dry-run": {("planned", False, False)},
               "apply": {("no_change", False, False), ("applied", True, True)},
               "rollback": {("rolled_back", True, True)}}
    outcome = (data["outcome"], data["changed"], backup is not None)
    if code.startswith("WEB-") and data["reason_code"] == "check_passed":
        success["dry-run"].add(("no_change", False, False))
    if is_dbms(code):
        # 복제되는 변경은 primary에서만 하므로 standby의 미리보기는 건너뜀으로 끝난다.
        if data["reason_code"] == "standby_skipped":
            success["dry-run"].add(("no_change", False, False))
        validate_consent(data)
        if data["outcome"] == "incomplete" and data["changed"] and not partial(data, rc):
            raise ValueError("CCE fix 부분 적용 결과를 확인하세요.")
    if ((rc == 0 and outcome not in success.get(actual, set()))
            or (rc != 0 and data["outcome"] in {"planned", "no_change", "applied"})):
        raise ValueError("CCE fix 종료 코드와 결과가 일치하지 않습니다.")
    for phase in ("before", "after"):
        observation = data.get(phase)
        if observation is not None and (
            not isinstance(observation, dict) or observation.get("code") != code
            or observation.get("status") not in {"pass", "fail", "unknown"}
        ):
            raise ValueError(f"CCE fix {phase} 판정이 올바르지 않습니다.")
    return data


def await_approval(path, result):
    """워커가 대상 등록과 승인된 계획을 다시 대조할 때까지 실제 적용을 막는다."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(result), encoding="utf-8")
    temporary.replace(path)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if path.with_suffix(".approved").is_file():
            return
        if path.with_suffix(".rejected").is_file():
            break
        time.sleep(0.05)
    raise ValueError("계획 재확인에 실패해 변경하지 않았습니다.")


def main():
    parser = argparse.ArgumentParser()
    tasks = parser.add_subparsers(dest="action", required=True)
    gather = tasks.add_parser("index")
    gather.add_argument("sha")
    gather.add_argument("repo", type=Path)
    source = gather.add_mutually_exclusive_group()
    source.add_argument("--web", action="store_true")
    source.add_argument("--dbms", action="store_true")
    select = tasks.add_parser("stage")
    select.add_argument("sha")
    select.add_argument("code")
    select.add_argument("destination", type=Path)
    select.add_argument("--repo", type=Path)
    select.add_argument("--prepare", action="store_true")
    tasks.add_parser("arguments")
    result = tasks.add_parser("result")
    result.add_argument("code")
    result.add_argument("operation")
    result.add_argument("rc", type=int)
    result.add_argument("--guard", type=Path)
    result.add_argument("--save", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "index":
            value = index(args.repo, args.sha, args.dbms, args.web)
        elif args.action == "stage":
            value = stage(args.repo, args.sha, args.code, args.destination)
            if args.prepare:
                request = {**json.load(sys.stdin), "metadata": value, "code": args.code}
                # 미리보기와 적용 인수를 각각 검증한다. 적용 동의 옵션은 미리보기에 전달하지 않는다.
                value = {"execute": arguments(request)}
                if request["operation"] == "apply":
                    value["preview"] = arguments({**request, "operation": "dry-run", "consent": {}})
                # 네트워크 왕복을 줄이기 위해 검증된 파일만 한 번에 보낸다.
                with tarfile.open(args.destination / "bundle.tar.gz", "w:gz") as bundle:
                    for name in ("check", "fix"):
                        bundle.add(args.destination / name, arcname=name)
        elif args.action == "arguments":
            value = arguments(json.load(sys.stdin))
        else:
            value = validate_result(json.load(sys.stdin), args.code, args.operation, args.rc)
            if args.guard:
                if args.operation != "dry-run" or args.rc:
                    raise ValueError("재확인 결과가 유효하지 않습니다.")
                await_approval(args.guard, value)
            if args.save:
                # 검증을 통과한 결과만 한 번에 게시한다. 실패한 조치의 복구 정보도 보존한다.
                with NamedTemporaryFile("w", encoding="utf-8", dir=args.save.parent, delete=False) as output:
                    json.dump(value, output, ensure_ascii=False)
                Path(output.name).replace(args.save)
    except (IndexError, KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(value, ensure_ascii=False))


if __name__ == "__main__":
    os.environ["GIT_TERMINAL_PROMPT"] = "0"
    main()
