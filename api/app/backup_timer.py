"""서비스 가동에 쓰는 Ansible 원본에서 DB 백업 설정만 읽는다."""

import re
from configparser import ConfigParser, Error as ConfigError
from pathlib import Path

import yaml

from .deployments.context import DeploymentUnavailable, resolve_source
from .stacks import StackConfig

TIMER = "/etc/systemd/system/albatross-db-backup.timer"


def _timer_contents(tasks: list):
    for task in tasks:
        if not isinstance(task, dict):
            continue
        copy = task.get("ansible.builtin.copy")
        if isinstance(copy, dict) and copy.get("dest") == TIMER:
            yield copy.get("content")
        if isinstance(task.get("block"), list):
            yield from _timer_contents(task["block"])


def _calendar(text: str) -> str | None:
    # 플레이북을 실행하거나 Jinja 식을 평가하지 않는다. 단일 고정 타이머만 읽는다.
    plays = yaml.safe_load(text)
    if not isinstance(plays, list):
        return None
    timers = [timer for play in plays if isinstance(play, dict) and isinstance(play.get("tasks"), list)
              for timer in _timer_contents(play["tasks"])]
    if len(timers) != 1 or not isinstance(timers[0], str):
        return None
    unit = ConfigParser(interpolation=None)
    unit.read_string(timers[0])
    rule = unit.get("Timer", "OnCalendar", fallback="")
    return rule if re.fullmatch(r"\*-\*-\* (?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d Asia/Seoul", rule) else None


def configured_calendar(stack: StackConfig, vpc_id: str) -> str | None:
    """등록된 VPC의 설정값이다. 실제로 타이머가 켜졌는지는 별도 관측으로만 판정한다."""
    try:
        source = resolve_source(stack)
        if not source.directory or source.vpc_id != vpc_id:
            return None
        path = Path(source.directory) / "backup-db.yml"
        if not path.is_absolute() or path.resolve(strict=True) != path or not path.is_file():
            return None
        with path.open("rb") as stream:
            content = stream.read(256 * 1024 + 1)
        if len(content) <= 256 * 1024:
            return _calendar(content.decode("utf-8"))
    except (OSError, ValueError, RuntimeError, DeploymentUnavailable, ConfigError, yaml.YAMLError):
        # 설정 파일 조회 실패는 S3 백업 증거에 영향을 주지 않는다.
        return None
    return None
