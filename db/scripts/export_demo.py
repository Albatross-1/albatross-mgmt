"""Export the PostgreSQL demo documents for inspection or transfer."""

import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

QUERY = Path(__file__).resolve().parent.parent / "sql" / "12_export_demo.sql"


def read_documents(command: list[str]) -> dict:
    result = subprocess.run(
        command + ["-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-c", QUERY.read_text(encoding="utf-8")],
        env={**os.environ, "PGCLIENTENCODING": "UTF8"},
        stdout=subprocess.PIPE,
        check=True,
    )
    try:
        documents = json.loads(result.stdout)
    except (json.JSONDecodeError, UnicodeError) as error:
        raise ValueError("데모 fixture를 찾을 수 없습니다. 10_demo_schema.sql과 11_demo_seed.sql을 적용하세요.") from error

    if not isinstance(documents, dict) or documents.keys() != {"environment", "metrics"}:
        raise ValueError("environment와 metrics 데모 fixture가 모두 필요합니다.")

    environment = documents["environment"]
    required_environment = {"cloud", "local", "vpn", "initialNodeId", "nodes", "audit", "costs"}
    if not isinstance(environment, dict) or required_environment - environment.keys():
        raise ValueError("environment의 필수 속성이 누락되었습니다.")

    nodes = environment["nodes"]
    if not isinstance(nodes, list) or not nodes or any(
        not isinstance(node, dict) or not isinstance(node.get("id"), str) or not node["id"]
        for node in nodes
    ):
        raise ValueError("environment.nodes에 유효한 노드 ID가 필요합니다.")

    metrics = documents["metrics"]
    node_ids = {node["id"] for node in nodes}
    initial_node = environment["initialNodeId"]
    if (
        len(node_ids) != len(nodes)
        or not isinstance(initial_node, str)
        or initial_node not in node_ids
        or not isinstance(metrics, dict)
        or node_ids != metrics.keys()
    ):
        raise ValueError("environment와 metrics의 노드 ID가 일치해야 합니다.")

    return documents


def write_documents(documents: dict, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as directory:
        staging = Path(directory)
        for key, document in documents.items():
            (staging / f"{key}.json").write_text(
                json.dumps(document, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        for path in staging.iterdir():
            path.replace(output / path.name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("demo-fixtures"))
    parser.add_argument("--container", help="PostgreSQL Docker 컨테이너 이름. 비워 두면 로컬 psql을 사용합니다.")
    parser.add_argument("--database", default="albatross_demo")
    parser.add_argument("--user", default="albatross")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()

    command = ["psql", "-U", args.user, "-d", args.database]
    if args.container:
        command = ["docker", "exec", "-e", "PGCLIENTENCODING=UTF8", args.container, *command]
    if args.host:
        command.extend(["-h", args.host])
    if args.port:
        command.extend(["-p", str(args.port)])

    try:
        documents = read_documents(command)
        write_documents(documents, args.output)
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        parser.exit(1, f"데모 fixture 내보내기 실패: {error}\n")
    print(f"{args.output / 'environment.json'}\n{args.output / 'metrics.json'}")


if __name__ == "__main__":
    main()
