"""Share AWS clients per login, with a refresh window for the team CLI helper."""  # AWS 클라이언트의 용도와 사용 조건을 설명한다

from functools import lru_cache  # functools에서 lru_cache를 가져온다
from threading import Lock  # threading에서 Lock을 가져온다

import boto3  # AWS 클라이언트에 필요한 boto3 모듈을 불러온다
from botocore.config import Config  # botocore.config에서 Config을 가져온다
from botocore.credentials import RefreshableCredentials  # botocore.credentials에서 RefreshableCredentials을 가져온다


_client_lock = Lock()  # Lock 호출 결과를 클라이언트 잠금 값으로 사용한다
_TEAM_EXPORT = "/opt/albatross/aws-cli/aws configure export-credentials --profile albatross --format process --no-cli-pager"  # _TEAM_EXPORT을 현재 값에 맞춰 구성한다


def _use_team_refresh_window(session: boto3.Session) -> None:  # AWS 클라이언트에서 team_refresh_window를 관리한다
    if session.profile_name != "albatross-team":  # session.profile_name 값이 비교 기준과 일치하는지 확인한다
        return  # AWS 클라이언트 처리를 여기서 끝낸다
    command = session._session.get_scoped_config().get("credential_process", "")  # credential_process 항목을 읽어 명령 값으로 사용한다
    if not command.endswith(_TEAM_EXPORT):  # command.endswith 조건이 성립하지 않는 경우를 처리한다
        return  # AWS 클라이언트 처리를 여기서 끝낸다
    credentials = session.get_credentials()  # get_credentials 호출 결과를 자격 증명 값으로 사용한다
    if not isinstance(credentials, RefreshableCredentials) or credentials.method != "custom-process":  # AWS 클라이언트에서 예상한 자료형과 다른지 확인한다
        return  # AWS 클라이언트 처리를 여기서 끝낸다
    # The CLI reuses a 15-minute token. The SDK defaults (15/10 min) would spawn
    # the CLI for every signature and serialize concurrent reads. Botocore's
    # ProcessProvider exposes no timeout argument. Limit this to the installed
    # provider instance; expiry, refresh locking and failures remain SDK-owned.
    for attr, seconds in (("_advisory_refresh_timeout", 240), ("_mandatory_refresh_timeout", 90)):  # AWS 클라이언트에서 attr, seconds을 하나씩 처리한다
        current = getattr(credentials, attr, None)  # getattr 호출 결과를 현재 값으로 사용한다
        if isinstance(current, (int, float)) and current > seconds:  # AWS 클라이언트 값의 자료형을 검사한다
            setattr(credentials, attr, seconds)  # AWS 클라이언트에서 setattr을 호출한다


@lru_cache(maxsize=32)  # 같은 인수로 호출하면 최근 결과를 재사용한다
def _build(session: boto3.Session, service: str, region: str, demo: bool):  # 세션, 서비스를 받아 AWS 클라이언트의 _build 작업을 처리한다
    _use_team_refresh_window(session)  # AWS 클라이언트에서 _use_team_refresh_window를 호출한다
    return session.client(service, region_name=region, config=Config(  # client 호출 결과를 반환한다
        connect_timeout=3, read_timeout=6 if demo else 8,  # 조건에 맞춰 connect_timeout을 선택한다
        retries={"total_max_attempts": 1} if demo else {"mode": "standard", "total_max_attempts": 2},  # 조건에 맞춰 retries을 선택한다
    ))  # _build의 인수 구성을 마친다


def aws_client(service: str, region: str, *, demo: bool = False):  # 서비스, 리전을 받아 AWS 클라이언트의 aws_client 작업을 처리한다
    # team_setup.activate replaces DEFAULT_SESSION on login. Include the session
    # in the key so that EC2, SSM, STS and FIS all follow the same login.
    with _client_lock:  # 같은 AWS 클라이언트 작업이 겹치지 않도록 잠금을 유지한다
        if boto3.DEFAULT_SESSION is None:  # boto3.DEFAULT_SESSION 값이 있는지 확인한다
            boto3.setup_default_session()  # AWS 클라이언트에서 setup_default_session을 호출한다
        return _build(boto3.DEFAULT_SESSION, service, region, demo)  # _build 호출 결과를 반환한다


def clear_clients() -> None:  # AWS 클라이언트에서 clients을 비운다
    with _client_lock:  # 같은 AWS 클라이언트 작업이 겹치지 않도록 잠금을 유지한다
        _build.cache_clear()  # AWS 클라이언트에서 cache_clear을 호출한다
