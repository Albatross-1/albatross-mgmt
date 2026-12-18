"""스택에 마지막으로 적용한 설정에서 화면에 표시할 주기만 읽는다."""

import os
import re
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from pydantic import BaseModel

if TYPE_CHECKING:
    from ..stacks import StackConfig


class MonitoringIntervals(BaseModel):
    collection: str | None = None
    prometheus_scrape: str | None = None
    loki_flush: str | None = None


def _duration(value: object) -> str | None:
    # 설정에 든 템플릿 표현식이나 임의의 문자열은 응답하지 않는다.
    if (isinstance(value, str) and len(value) <= 24
            and re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)?(?:ms|s|m|h))+", value)
            and re.search("[1-9]", value)):
        return value
    return None


def _read(path: Path) -> str:
    # 원본 폴더나 다른 스택으로 이어지는 링크를 따라가지 않는다.
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("스택 설정 경로를 확인할 수 없습니다.")
    with path.open("rb") as source:
        data = source.read(65537)
    if len(data) > 65536:
        raise ValueError("주기 설정 파일이 너무 큽니다.")
    return data.decode("utf-8")


def _loki_flush(path: Path, default: object) -> str | None:
    try:
        # 입력 영역에는 Terraform 반복문이 있다. Loki 출력 블록만 TOML로 읽는다.
        parts = re.split(r"(?m)^[ \t]*\[\[outputs\.loki\]\][ \t]*(?:#.*)?$", _read(path))
        if len(parts) != 2:
            return None
        output = re.split(r"(?m)^[ \t]*\[", parts[1], maxsplit=1)[0]
        output = output.replace('${jsonencode(loki_domain)}', '""')
        return _duration(tomllib.loads(output).get("flush_interval", default))
    except (OSError, ValueError, RuntimeError):
        return None


def _scrape_interval(path: Path) -> str | None:
    try:
        # Prometheus가 Telegraf를 읽는 주기는 에이전트 수집 주기와 다를 수 있다.
        config = yaml.safe_load(_read(path))
        for job in config["scrape_configs"]:
            if job.get("job_name") == "telegraf":
                return _duration(job.get("scrape_interval", config.get("global", {}).get("scrape_interval")))
    except (OSError, ValueError, RuntimeError, yaml.YAMLError, TypeError, KeyError, AttributeError):
        return None
    return None


def applied_monitoring_intervals(stack: "StackConfig") -> MonitoringIntervals | None:
    from ..terraform_configurations import AppliedConfiguration

    root = os.getenv("MGMT_TERRAFORM_RUN_DIR")
    if not root or stack.vpc_mode != "new" or not stack.terraform_lineage or not stack.configuration_id:
        return None
    try:
        # Plan만 만들었거나 편집 중인 설정은 서버에 아직 반영되지 않았다.
        runtime = Path(root) / str(stack.terraform_lineage)
        applied = AppliedConfiguration.model_validate_json(_read(runtime / "applied-configuration.json"))
        if applied.configuration_id != stack.configuration_id:
            return None
        snapshot = runtime / f"configuration-{applied.plan_id}"
        agent = tomllib.loads(_read(snapshot / "telegraf/telegraf.conf")).get("agent")
        if not isinstance(agent, dict):
            return None
    except (OSError, ValueError, RuntimeError):
        return None
    return MonitoringIntervals(
        collection=_duration(agent.get("interval")),
        prometheus_scrape=_scrape_interval(snapshot / "monitoring/prometheus.yml.tftpl"),
        loki_flush=_loki_flush(snapshot / "telegraf/loki.conf.tftpl", agent.get("flush_interval")),
    )
