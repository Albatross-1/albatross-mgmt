"""Ansible이 실행되지 않는 재부팅에서도 PostgreSQL이 일반 디스크에 SQL을 쓰지 않게 한다."""
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile

CONFIG = Path("/etc/albatross/db-ha/patroni.yml")
LOG_DIR = "/var/log/albatrosspg"
BEGIN = b"    # BEGIN ALBATROSS POSTGRES ACTIVITY\n"
END = b"    # END ALBATROSS POSTGRES ACTIVITY\n"


def has_log_buffer():
    try:
        check = subprocess.run(
            ["/usr/bin/findmnt", "-bnr", "-o", "FSTYPE,SIZE", "--mountpoint", LOG_DIR],
            capture_output=True, timeout=3, check=False,
        )
        return check.returncode == 0 and check.stdout.split() == [b"tmpfs", b"33554432"]
    except (OSError, subprocess.TimeoutExpired):
        return False


def without_managed_block(content):
    """다른 설정과 주석은 바이트 단위로 보존한다. 경계가 모호하면 파일을 수정하지 않는다."""
    lines = content.splitlines(keepends=True)
    if lines.count(BEGIN) != 1 or lines.count(END) != 1:
        return content
    start, end = lines.index(BEGIN), lines.index(END)
    if start >= end or b"    log_directory: /var/log/albatrosspg\n" not in lines[start:end]:
        return content
    return b"".join(lines[:start] + lines[end + 1:])


def disable_unmounted_logging(config):
    # 설정에는 DB 인증 정보가 있다. 소유자가 관리자인 일반 파일만 같은 디렉터리에서 원자적으로 교체한다.
    meta = config.lstat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o022:
        return False
    original = config.read_bytes()
    fallback = without_managed_block(original)
    if original == fallback:
        return False
    with NamedTemporaryFile(dir=config.parent, delete=False) as temp:
        try:
            temp.write(fallback)
            temp.flush()
            os.fchown(temp.fileno(), meta.st_uid, meta.st_gid)
            os.fchmod(temp.fileno(), stat.S_IMODE(meta.st_mode))
            # 부팅 중 관리자가 바꾼 설정을 이전 내용으로 덮지 않는다.
            current = config.lstat()
            if (current.st_ino, current.st_mtime_ns) != (meta.st_ino, meta.st_mtime_ns):
                return False
            os.replace(temp.name, config)
        finally:
            Path(temp.name).unlink(missing_ok=True)
    return True


if __name__ == "__main__" and not has_log_buffer():
    if disable_unmounted_logging(CONFIG):
        print("PostgreSQL · 전용 로그 공간이 없어 SQL 수집을 해제하고 기동합니다.", file=sys.stderr)
