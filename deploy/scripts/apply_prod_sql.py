from importlib.util import find_spec
from pathlib import Path
import subprocess
import sys

import psycopg

from app.audit_store import AuditStore
from app.database_settings import database_dsn


def main() -> None:
    directory = Path("/run/mgmt-sql")
    scripts = sorted(directory.glob("0[0-9]_*.sql"))
    if directory / "00_audit_schema.sql" not in scripts:
        raise SystemExit("The management SQL directory is missing 00_audit_schema.sql.")
    if find_spec("app.incidents") is not None and directory / "01_incident_schema.sql" not in scripts:
        raise SystemExit("The management SQL directory is missing 01_incident_schema.sql.")

    dsn = database_dsn()
    AuditStore(dsn).initialize()
    with psycopg.connect(dsn, autocommit=True) as connection:
        for script in scripts:
            print(f"Applying {script.name}", flush=True)
            connection.execute(script.read_text(encoding="utf-8"), prepare=False)

    # The CLI is also available in older API images used with a newer checkout.
    if find_spec("app.aws_free_tier") is not None:
        subprocess.run([sys.executable, "-m", "app.aws_free_tier", "init"], check=True)

    # Older management images do not include Terraform history.
    if find_spec("app.terraform_runs") is not None:
        from app.terraform_runs import TerraformRunStore

        TerraformRunStore(dsn).initialize()


if __name__ == "__main__":
    main()
