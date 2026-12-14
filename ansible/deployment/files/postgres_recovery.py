"""Create and restore a project PostgreSQL backup on enrolled DB hosts."""

import argparse
import hashlib
import http.client
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from ipaddress import IPv4Address
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

SCHEMA = 1
SAMPLE_TABLE = "public.item"
MANIFEST_KEY = re.compile(r"backups/([a-f0-9]{32})/manifest\.json")
MANIFEST_LIMIT = 16_384


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def pg_name(name):
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", name):
        raise ValueError("Invalid PostgreSQL identifier")
    return name


def identifier(name):
    return f'"{pg_name(name)}"'


def project_slug(name):
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,22}", name):
        raise ValueError("Invalid project tag")
    return name


def app_database(name):
    identifier(name)
    if name in {"postgres", "template0", "template1"} or name.startswith("albatross_restore_"):
        raise ValueError("An application database name is required")
    return name


def instance_id(value):
    if not re.fullmatch(r"i-[a-f0-9]+", value):
        raise ValueError("Expected the deployed EC2 instance ID")
    return value


def backup_id(value):
    if not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError("Expected a 32-character backup ID")
    return value


def verify_instance(expected):
    connection = http.client.HTTPConnection("169.254.169.254", timeout=2)
    try:
        connection.request("PUT", "/latest/api/token", headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"})
        response = connection.getresponse()
        token = response.read(1024).decode().strip()
        if response.status != 200 or not token:
            raise ValueError("EC2 identity could not be verified")
        connection.request("GET", "/latest/meta-data/instance-id", headers={"X-aws-ec2-metadata-token": token})
        response = connection.getresponse()
        actual = response.read(128).decode().strip()
        if response.status != 200 or actual != expected:
            raise ValueError("EC2 host differs from the enrolled DB instance")
    finally:
        connection.close()


def run(*args, input_text=None, connection=None):
    return subprocess.run(
        args, input=input_text, capture_output=True, text=True, check=True,
        env={**os.environ, **(connection or {}), "PGCONNECT_TIMEOUT": "5"}, timeout=600,
    ).stdout.strip()


def sql(database, command, connection=None):
    return run(
        "psql", "-X", "-w", "-qAt", "--set=ON_ERROR_STOP=1", f"--dbname={database}",
        input_text=command, connection=connection,
    )


def sql_literal(value):
    return "'" + value.replace("'", "''") + "'"


def checksum(archive):
    digest = hashlib.sha256()
    with archive.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def patroni_primary(address):
    health = http.client.HTTPConnection(str(address), 8008, timeout=3)
    try:
        health.request("GET", "/primary")
        status = health.getresponse().status
    finally:
        health.close()
    state = sql("postgres", "SELECT pg_is_in_recovery(), current_setting('transaction_read_only')",
                connection={"PGTARGETSESSIONATTRS": "any"})
    if status == 200 and state == "f|off":
        return True
    if status == 503 and state == "t|on":
        return False
    raise ValueError("Patroni and local PostgreSQL could not verify a safe backup role")


def build_backup(directory, project, source, database, identity):
    project_slug(project)
    app_database(database)
    instance_id(source)
    backup_id(identity)
    archive = directory / "data.dump"
    version = int(sql(database, "SHOW server_version_num"))
    sql(database, f"SELECT 1 FROM {SAMPLE_TABLE} LIMIT 1")
    started_at = timestamp()
    run("pg_dump", "-w", "--format=custom", "--no-owner", "--no-privileges", f"--dbname={database}", f"--file={archive}")
    manifest = {
        "schema": SCHEMA, "project": project, "source_instance_id": source, "database": database,
        "backup_id": identity, "server_version_num": version, "created_at": started_at,
        "archive_sha256": checksum(archive), "archive_bytes": archive.stat().st_size,
    }
    return archive, manifest


def upload_backup(args, directory, identity, prefix):
    if args.patroni_address is not None:
        if not patroni_primary(args.patroni_address):
            return {"status": "standby_skipped"}
        os.environ["PGTARGETSESSIONATTRS"] = "read-write"

    archive, result = build_backup(directory, args.project, args.instance_id, args.database, identity)
    if args.patroni_address is not None and not patroni_primary(args.patroni_address):
        raise ValueError("The node lost the Primary role while preparing the backup")
    manifest = directory / "manifest.json"
    manifest.write_text(json.dumps(result), encoding="utf-8")
    s3_copy(args.region, archive, prefix + "/data.dump")
    if args.patroni_address is not None and not patroni_primary(args.patroni_address):
        raise ValueError("The node lost the Primary role before the backup could be confirmed")
    s3_copy(args.region, manifest, prefix + "/manifest.json", json_type=True)
    return result


def verify_database(database, role):
    app = identifier(role)
    sql(database, f"""
BEGIN;
SET LOCAL ROLE {app};
SELECT 1 FROM {SAMPLE_TABLE} LIMIT 1;
CREATE TEMP TABLE albatross_recovery_check (id integer);
INSERT INTO albatross_recovery_check VALUES (1);
ROLLBACK;
""")


def verify_ownership(database, role):
    """복원한 DB의 소유자와 권한이 앱 역할 기준인지 확인한다. 확장이 만든 객체는 제외한다."""
    identifier(role)
    problems = sql(database, f"""
WITH app AS (SELECT oid, rolname FROM pg_roles WHERE rolname = {sql_literal(role)}),
schemas AS (
    SELECT n.oid, n.nspname, owner.rolname AS owner
    FROM pg_namespace n JOIN pg_roles owner ON owner.oid = n.nspowner
    WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_namespace'::regclass
                      AND d.objid = n.oid AND d.deptype = 'e')
),
relations AS (
    SELECT c.oid, c.relkind, c.relowner, s.nspname || '.' || c.relname AS name
    FROM pg_class c JOIN schemas s ON s.oid = c.relnamespace
    WHERE c.relkind IN ('r', 'p', 'S', 'v', 'm', 'f')
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass
                      AND d.objid = c.oid AND d.deptype = 'e')
)
SELECT 'database ' || d.datname FROM pg_database d, app
WHERE d.datname = current_database() AND d.datdba <> app.oid
UNION ALL
SELECT 'schema ' || s.nspname FROM schemas s, app
WHERE s.owner NOT IN (app.rolname, 'pg_database_owner')
   OR NOT has_schema_privilege(app.oid, s.oid, 'USAGE') OR NOT has_schema_privilege(app.oid, s.oid, 'CREATE')
UNION ALL
SELECT CASE r.relkind WHEN 'S' THEN 'sequence ' ELSE 'table ' END || r.name FROM relations r, app
WHERE r.relowner <> app.oid OR NOT CASE r.relkind
    WHEN 'S' THEN has_sequence_privilege(app.oid, r.oid, 'USAGE') AND has_sequence_privilege(app.oid, r.oid, 'UPDATE')
    ELSE has_table_privilege(app.oid, r.oid, 'SELECT') AND has_table_privilege(app.oid, r.oid, 'INSERT')
         AND has_table_privilege(app.oid, r.oid, 'UPDATE') AND has_table_privilege(app.oid, r.oid, 'DELETE')
    END
ORDER BY 1;
""").splitlines()
    if problems:
        raise ValueError(f"복원한 DB의 소유자나 권한이 앱 계정과 다릅니다: {', '.join(problems[:5])}")


def initialize_application(database, role, password, create_database):
    owner = identifier(role)
    app_database(database)
    if not password:
        raise ValueError("An application password is required")
    existing = sql("postgres", f"""
SELECT CASE WHEN rolcanlogin AND NOT rolsuper THEN 'valid' ELSE 'invalid' END
FROM pg_roles WHERE rolname = {sql_literal(role)};
""")
    if existing == "invalid":
        raise ValueError("The application role must be a non-superuser with login")
    if not existing:
        sql("postgres", f"""
SET standard_conforming_strings TO on;
SET password_encryption TO 'scram-sha-256';
CREATE ROLE {owner} LOGIN PASSWORD {sql_literal(password)};
""")
    created = False
    if create_database and not sql("postgres", f"SELECT 1 FROM pg_database WHERE datname = {sql_literal(database)}"):
        sql("postgres", f"CREATE DATABASE {identifier(database)} OWNER {owner} TEMPLATE template0")
        created = True
    return {"role_created": not existing, "database_created": created}


def restore_backup(archive, manifest, project, target, database, role, identity, password, *, login_host="127.0.0.1", source_id=None, verify_only=False, before_publish=None, allow_same_source=False):
    """before_publish를 주면 임시 DB의 이름을 바꾸기 직전에 추가로 확인한다."""
    project_slug(project)
    destination = identifier(app_database(database))
    owner = identifier(role)
    instance_id(target)
    backup_id(identity)
    if not password:
        raise ValueError("An application password is required to verify recovery")
    if (
        manifest.get("schema") != SCHEMA or manifest.get("project") != project
        or manifest.get("database") != database or manifest.get("backup_id") != identity
        or (instance_id(manifest.get("source_instance_id", "")) == target and not allow_same_source)
        or (source_id is not None and manifest["source_instance_id"] != source_id)
        or manifest.get("archive_bytes") != archive.stat().st_size
        or manifest.get("archive_sha256") != checksum(archive)
    ):
        raise ValueError("Backup manifest does not match the archive and recovery target")

    server_version = int(sql("postgres", "SHOW server_version_num"))
    backup_created_at = manifest.get("created_at")
    if backup_created_at is not None:
        datetime.fromisoformat(backup_created_at)
    if server_version // 10000 < int(manifest["server_version_num"]) // 10000:
        raise ValueError("The recovery server must use the same or a newer PostgreSQL major version")

    marker = {
        "project": project, "instance_id": target, "database": database, "backup_id": identity,
        "source_instance_id": manifest["source_instance_id"], "archive_sha256": manifest["archive_sha256"],
    }
    marker_text = json.dumps(marker, sort_keys=True, separators=(",", ":"))
    row = sql("postgres", f"""
SELECT json_build_object('marker', shobj_description(oid, 'pg_database'))
FROM pg_database WHERE datname = {sql_literal(database)};
""")
    if row:
        if json.loads(row)["marker"] != marker_text:
            raise ValueError("Application database already exists on the recovery host")
        verify_database(database, role)
    else:
        if verify_only:
            raise ValueError("The application database is missing from the recovery host")
        staging_name = "albatross_restore_" + uuid4().hex
        staging = identifier(staging_name)
        sql("postgres", f"CREATE DATABASE {staging} OWNER {owner} TEMPLATE template0")
        try:
            run(
                "pg_restore", "-w", "--exit-on-error", "--single-transaction", "--no-owner", "--no-privileges",
                f"--role={role}", f"--dbname={staging_name}", str(archive),
            )
            verify_database(staging_name, role)
            if before_publish is not None:
                before_publish(staging_name)
            sql("postgres", f"COMMENT ON DATABASE {staging} IS {sql_literal(marker_text)}")
            sql("postgres", f"ALTER DATABASE {staging} RENAME TO {destination}")
        except Exception:
            sql("postgres", f"DROP DATABASE IF EXISTS {staging}")
            raise

    sql(
        database, f"SELECT 1 FROM {SAMPLE_TABLE} LIMIT 1",
        {"PGHOST": login_host, "PGUSER": role, "PGPASSWORD": password},
    )
    return {
        **marker, "schema": SCHEMA, "verified": True, "verified_at": timestamp(),
        "backup_created_at": backup_created_at, "server_version_num": server_version,
    }


def s3_copy(region, source, destination, *, json_type=False):
    args = ["aws", "s3", "cp", str(source), str(destination), "--region", region, "--only-show-errors"]
    if json_type:
        args.extend(["--content-type", "application/json"])
    run(*args)


def read_manifest(path):
    identity = path.parent.name
    if path.stat().st_size > MANIFEST_LIMIT:
        raise ValueError(f"백업 확인 파일이 너무 큽니다: {identity}")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest["schema"] != SCHEMA or manifest["backup_id"] != identity:
            raise ValueError("Unexpected manifest identity")
        instance_id(manifest["source_instance_id"])
        created_at = manifest.get("created_at")
        if created_at is not None:
            created_at = datetime.fromisoformat(created_at)
            if created_at.tzinfo is None:
                raise ValueError("The backup time needs a UTC offset")
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"백업 확인 파일을 읽을 수 없습니다: {identity}") from None
    # 시각이 없는 예전 백업은 S3에 올라온 시각을 쓴다. aws s3 cp가 파일 수정 시각으로 남긴다.
    uploaded_at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    return (created_at is not None, created_at or uploaded_at, identity), manifest


def latest_project_backup(region, bucket, project, database, directory):
    """EC2 ID와 관계없이 project와 DB 이름이 같은 최신 백업을 고른다.

    재구성하면 원본 EC2가 사라진다. 조회 오류와 손상된 확인 파일은 '백업 없음'으로 취급하지 않는다.
    """
    listing = run("aws", "s3api", "list-objects-v2", "--bucket", bucket, "--prefix", "backups/",
                  "--query", "Contents[].Key", "--output", "json", "--region", region)
    # 단일 DB 서버의 이전 Python에서도 이 파일을 읽을 수 있게 := 문법을 쓰지 않는다.
    matches = (MANIFEST_KEY.fullmatch(key) for key in json.loads(listing or "null") or [])
    identities = {match.group(1) for match in matches if match}
    if not identities:
        return None, 0
    # 확인 파일이 많아도 AWS CLI를 한 번만 실행해 모두 내려받는다.
    run("aws", "s3", "cp", f"s3://{bucket}/backups/", str(directory), "--recursive",
        "--exclude", "*", "--include", "*/manifest.json", "--region", region, "--only-show-errors")
    candidates = []
    for identity in sorted(identities):
        path = directory / identity / "manifest.json"
        if not path.is_file():
            raise ValueError(f"백업 확인 파일을 내려받지 못했습니다: {identity}")
        order, manifest = read_manifest(path)
        if manifest.get("project") == project and manifest.get("database") == database:
            candidates.append((order, manifest))
    latest = max(candidates, key=lambda item: item[0])[1] if candidates else None
    return latest, len(identities) - len(candidates)


def restore_missing_database(args, directory, password):
    """앱 DB가 없을 때만 최신 백업을 복원한다. DB가 있으면 비어 있어도 건드리지 않는다."""
    def require_primary():
        if args.patroni_address is not None and not patroni_primary(args.patroni_address):
            raise ValueError("현재 Primary에서만 백업을 복원할 수 있습니다.")

    def before_publish(staging):
        verify_ownership(staging, args.role)
        require_primary()

    require_primary()
    if sql("postgres", f"SELECT 1 FROM pg_database WHERE datname = {sql_literal(args.database)}"):
        return {"status": "database_exists"}
    ignored = 0
    identity = args.backup_id
    if identity is None:
        manifest, ignored = latest_project_backup(args.region, args.bucket, args.project, args.database, directory)
        if manifest is None:
            return {"status": "no_backup", "ignored_backups": ignored}
        identity = manifest["backup_id"]

    prefix = f"s3://{args.bucket}/backups/{identity}"
    selected = directory / "selected.json"
    archive = directory / "data.dump"
    s3_copy(args.region, prefix + "/manifest.json", selected)
    s3_copy(args.region, prefix + "/data.dump", archive)
    initialize_application(args.database, args.role, password, False)
    result = restore_backup(
        archive, json.loads(selected.read_text(encoding="utf-8")), args.project, args.instance_id,
        args.database, args.role, identity, password, before_publish=before_publish, allow_same_source=True,
    )
    receipt = directory / "verified.json"
    receipt.write_text(json.dumps(result), encoding="utf-8")
    try:
        s3_copy(args.region, receipt, f"s3://{args.bucket}/receipts/{args.instance_id}/{identity}.json", json_type=True)
        saved = True
    except (OSError, subprocess.SubprocessError):
        # 복원은 이미 끝났다. 확인서를 못 올렸다고 정상 DB의 배포를 막지 않는다.
        saved = False
    return {**result, "status": "restored", "receipt_saved": saved, "ignored_backups": ignored}


def restore_failure(error):
    """비밀번호가 섞일 수 있는 SQL과 명령 출력은 빼고 실패 이유만 만든다."""
    if isinstance(error, subprocess.CalledProcessError):
        tool = Path(error.cmd[0]).name
        code = re.search(r"An error occurred \(([A-Za-z0-9]+)\)", error.stderr or "") if tool == "aws" else None
        detail = code.group(1) if code else f"종료 코드 {error.returncode}"
        hint = " · 최신 Terraform 구성을 적용해 DB 서버의 S3 읽기 권한을 확인하세요." if detail == "AccessDenied" else ""
        return f"{tool} 실행 실패 ({detail}){hint}"
    if isinstance(error, subprocess.TimeoutExpired):
        return f"{Path(error.cmd[0]).name} 실행 시간 초과"
    if isinstance(error, ValueError):
        return str(error)
    return type(error).__name__


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("initialize", "backup", "restore", "restore-missing"))
    parser.add_argument("--bucket")
    parser.add_argument("--region")
    parser.add_argument("--project", type=project_slug)
    parser.add_argument("--database", required=True, type=app_database)
    parser.add_argument("--instance-id", required=True, type=instance_id)
    parser.add_argument("--backup-id", type=backup_id)
    parser.add_argument("--source-id", type=instance_id)
    parser.add_argument("--role", type=pg_name)
    parser.add_argument("--patroni-address", type=IPv4Address)
    parser.add_argument("--create-database", action="store_true")
    parser.add_argument("--verify-only", action="store_true", help="Read the existing restore marker and test application access")
    args = parser.parse_args()
    if args.verify_only and args.action != "restore":
        parser.error("--verify-only applies to restore")
    if args.action == "restore" and (not args.backup_id or not args.role):
        parser.error("restore requires --backup-id and --role")
    if args.action == "restore-missing" and not args.role:
        parser.error("restore-missing requires --role")
    if args.action == "backup" and args.backup_id:
        parser.error("a new backup is assigned a unique ID")
    if args.patroni_address is not None and args.action not in {"backup", "restore-missing"}:
        parser.error("--patroni-address applies to backup and restore-missing")
    if args.action != "initialize" and not (args.bucket and args.region and args.project):
        parser.error("backup and restore require --bucket, --region, and --project")
    if args.action == "initialize" and not args.role:
        parser.error("initialize requires --role")

    verify_instance(args.instance_id)
    password = os.environ.pop("ALBATROSS_DB_PASSWORD", "")
    if args.action == "initialize":
        result = initialize_application(args.database, args.role, password, args.create_database)
        print(json.dumps(result))
        return
    if args.action == "restore-missing":
        with TemporaryDirectory(prefix="albatross-postgres-") as temporary:
            try:
                result = restore_missing_database(args, Path(temporary), password)
            except (OSError, ValueError, http.client.HTTPException, subprocess.SubprocessError) as error:
                print(json.dumps({"status": "failed", "reason": restore_failure(error)}, ensure_ascii=False))
                raise SystemExit(1) from None
        print(json.dumps(result, ensure_ascii=False))
        return
    identity = args.backup_id or uuid4().hex
    prefix = f"s3://{args.bucket}/backups/{identity}"
    with TemporaryDirectory(prefix="albatross-postgres-") as temporary:
        root = Path(temporary)
        if args.action == "backup":
            result = upload_backup(args, root, identity, prefix)
        else:
            archive = root / "data.dump"
            manifest = root / "manifest.json"
            s3_copy(args.region, prefix + "/manifest.json", manifest)
            s3_copy(args.region, prefix + "/data.dump", archive)
            result = restore_backup(
                archive, json.loads(manifest.read_text(encoding="utf-8")), args.project,
                args.instance_id, args.database, args.role, identity, password,
                source_id=args.source_id, verify_only=args.verify_only,
            )
            if not args.verify_only:
                receipt = root / "verified.json"
                receipt.write_text(json.dumps(result), encoding="utf-8")
                key = f"s3://{args.bucket}/receipts/{args.instance_id}/{identity}.json"
                s3_copy(args.region, receipt, key, json_type=True)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
