"""노드 전용 임시 공간에서 PostgreSQL JSON 로그를 이어 읽는다."""
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import time
from typing import NamedTuple

from postgres_sql import sql_event

DIRECTORY = Path("/var/log/albatrosspg")
MANAGED = re.compile(r"activity-[0-5]\d\.(json|log)")
MAX_LINE = 256 * 1024
BATCH_SIZE = 1000
RETAIN_SECONDS = 120


class Cursor(NamedTuple):
    inode: int
    offset: int
    skipping: bool = False  # 긴 행을 건너뛰는 도중 재시작해도 뒷부분을 새 SQL로 읽지 않는다.


def read_line(data):
    try:
        return sql_event(json.loads(data))
    except (ValueError, RecursionError):
        return "PostgreSQL · 로그 한 건 해석 불가"


class LogReader:
    def __init__(self, directory=DIRECTORY):
        self.directory = directory
        self.checkpoint = directory / ".cursor"
        self.cursors = self._load()
        self.low_space = False

    def _load(self):
        # DB가 먼저 뜨거나 수집기가 재시작돼도 아직 내보내지 않은 행을 보존한다.
        try:
            data = json.loads(self.checkpoint.read_bytes())
            return {name: Cursor(inode, offset, skipping) for name, (inode, offset, skipping) in data.items()
                    if MANAGED.fullmatch(name) and type(inode) is int and type(offset) is int
                    and 0 <= offset <= 2**63 - 1 and type(skipping) is bool}
        except (FileNotFoundError, ValueError, TypeError, AttributeError, RecursionError):
            return {}

    def _save(self):
        # 원문 없이 파일 번호와 읽은 위치만 남긴다. 전송 도중 죽으면 마지막 묶음은 다시 읽을 수 있다.
        with NamedTemporaryFile(mode="w", dir=self.directory, delete=False) as temp:
            try:
                json.dump(self.cursors, temp)
                temp.flush()
                os.replace(temp.name, self.checkpoint)
            finally:
                Path(temp.name).unlink(missing_ok=True)

    def _read_batch(self, path, stat, emit, *, rotated):
        cursor = self.cursors.get(path.name)
        if not cursor or cursor.inode != stat.st_ino or cursor.offset > stat.st_size:
            cursor = Cursor(stat.st_ino, 0)
        if cursor.offset == stat.st_size:
            return cursor
        with path.open("rb") as source:
            source.seek(cursor.offset)
            for _ in range(BATCH_SIZE):
                data = source.readline(MAX_LINE)
                if not data:
                    break
                if not data.endswith(b"\n"):
                    if len(data) < MAX_LINE:
                        # 현재 파일만 이어 읽는다. 회전이 끝난 파일의 잘린 꼬리는 복구할 수 없다.
                        if rotated and source.tell() == stat.st_size:
                            emit("PostgreSQL · 회전된 파일의 불완전한 마지막 로그 생략")
                            cursor = Cursor(stat.st_ino, source.tell())
                        break
                    cursor = Cursor(stat.st_ino, source.tell(), True)
                    continue
                message = "PostgreSQL · 긴 로그 한 건 생략" if cursor.skipping else read_line(data)
                if message:
                    emit(message)
                cursor = Cursor(stat.st_ino, source.tell())
        return cursor

    def poll(self, emit=print):
        files = [(p.stat(), p) for p in self.directory.iterdir()
                 if MANAGED.fullmatch(p.name) and not p.is_symlink() and p.is_file()]
        files.sort(key=lambda pair: pair[0].st_mtime_ns)
        disk = os.statvfs(self.directory)
        pressure = disk.f_bavail * 5 < disk.f_blocks
        if pressure and not self.low_space:
            emit("PostgreSQL · 로그 공간 80% 초과 · 일부 SQL이 누락될 수 있습니다")
        self.low_space = pressure
        now = time.time()
        before = self.cursors.copy()
        for stat, path in files:
            # 분 경계의 두 파일이 잠시 같이 열려도 아직 쓰는 중인 파일은 보존한다.
            rotated = path.stem != files[-1][1].stem and now - stat.st_mtime > 5
            if path.suffix == ".json":
                cursor = self._read_batch(path, stat, emit, rotated=rotated)
                self.cursors[path.name] = cursor
                if cursor.offset < stat.st_size:
                    continue  # 밀린 기록은 다음 묶음까지 읽은 뒤 정리한다.
            # 현재 기록 중인 파일은 건드리지 않는다. 공간이 부족하면 다 읽은 이전 회전분부터 정리한다.
            if rotated and (pressure or now - stat.st_mtime > RETAIN_SECONDS):
                path.unlink(missing_ok=True)
                self.cursors.pop(path.name, None)
        if self.cursors != before:
            self._save()
