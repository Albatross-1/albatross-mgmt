"""Share AWS clients per login, with a refresh window for the team CLI helper."""

from functools import lru_cache
from threading import Lock

import boto3
from botocore.config import Config
from botocore.credentials import RefreshableCredentials


_client_lock = Lock()
_TEAM_EXPORT = "/opt/albatross/aws-cli/aws configure export-credentials --profile albatross --format process --no-cli-pager"


def _use_team_refresh_window(session: boto3.Session) -> None:
    if session.profile_name != "albatross-team":
        return
    command = session._session.get_scoped_config().get("credential_process", "")
    if not command.endswith(_TEAM_EXPORT):
        return
    credentials = session.get_credentials()
    if not isinstance(credentials, RefreshableCredentials) or credentials.method != "custom-process":
        return
    # The CLI reuses a 15-minute token. The SDK defaults (15/10 min) would spawn
    # the CLI for every signature and serialize concurrent reads. Botocore's
    # ProcessProvider exposes no timeout argument. Limit this to the installed
    # provider instance; expiry, refresh locking and failures remain SDK-owned.
    for attr, seconds in (("_advisory_refresh_timeout", 240), ("_mandatory_refresh_timeout", 90)):
        current = getattr(credentials, attr, None)
        if isinstance(current, (int, float)) and current > seconds:
            setattr(credentials, attr, seconds)


@lru_cache(maxsize=32)
def _build(session: boto3.Session, service: str, region: str, demo: bool):
    _use_team_refresh_window(session)
    return session.client(service, region_name=region, config=Config(
        connect_timeout=3, read_timeout=6 if demo else 8,
        retries={"total_max_attempts": 1} if demo else {"mode": "standard", "total_max_attempts": 2},
    ))


def aws_client(service: str, region: str, *, demo: bool = False):
    # team_setup.activate replaces DEFAULT_SESSION on login. Include the session
    # in the key so that EC2, SSM, STS and FIS all follow the same login.
    with _client_lock:
        if boto3.DEFAULT_SESSION is None:
            boto3.setup_default_session()
        return _build(boto3.DEFAULT_SESSION, service, region, demo)


def clear_clients() -> None:
    with _client_lock:
        _build.cache_clear()
