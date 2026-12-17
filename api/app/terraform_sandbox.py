"""Send an approved workspace and existing state lock to the local Terraform runner."""  # Terraform 호스트 실행의 용도와 사용 조건을 설명한다

import array  # Terraform 호스트 실행에 필요한 array 모듈을 불러온다
from contextlib import ExitStack  # contextlib에서 ExitStack을 가져온다
import json  # Terraform 호스트 실행에 필요한 json 모듈을 불러온다
import os  # Terraform 호스트 실행에 필요한 os 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
import socket  # Terraform 호스트 실행에 필요한 socket 모듈을 불러온다
import sys  # Terraform 호스트 실행에 필요한 sys 모듈을 불러온다


DEFAULT_SOCKET = "/run/albatross-terraform/runner.sock"  # 기본 소켓을 현재 값에 맞춰 구성한다
PUBLIC_KEY = Path("/opt/albatross/team-terraform.pub")  # Path 호출 결과를 공개 키 값으로 사용한다


def sandbox_socket():  # Terraform 호스트 실행에서 sandbox_socket 작업을 처리한다
    return os.getenv("MGMT_TERRAFORM_SANDBOX_SOCKET", DEFAULT_SOCKET)  # getenv 호출 결과를 반환한다


def main():  # Terraform 호스트 실행에서 명령행 인수를 받아 요청한 작업을 실행한다
    lock, work, state, exchange, cache, *args = sys.argv[1:]  # 잠금을 관련 항목에 포함한다
    with ExitStack() as opened:  # Terraform 호스트 실행 처리 후 자원을 정리할 수 있게 범위를 정한다
        connection = opened.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET))  # enter_context 호출 결과를 연결 값으로 사용한다
        connection.connect(sandbox_socket())  # Terraform 호스트 실행에서 connect을 호출한다
        descriptors = []  # descriptors 항목을 모을 빈 공간을 준비한다
        for path in (work, state, exchange, cache):  # Terraform 호스트 실행에서 경로를 하나씩 처리한다
            descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)  # open 호출 결과를 descriptor 값으로 사용한다
            opened.callback(os.close, descriptor)  # Terraform 호스트 실행에서 callback을 호출한다
            descriptors.append(descriptor)  # descriptors에 항목을 추가한다
        has_key = PUBLIC_KEY.is_file()  # is_file 호출 결과를 has_key 값으로 사용한다
        key = os.open(PUBLIC_KEY if has_key else os.devnull, os.O_RDONLY | os.O_NOFOLLOW)  # 조건에 맞춰 키를 선택한다
        opened.callback(os.close, key)  # Terraform 호스트 실행에서 callback을 호출한다
        descriptors.extend((key, int(lock), 1, 2))  # descriptors에 항목을 추가한다
        request = json.dumps({"args": args, "paths": [work, state, exchange, cache],  # 요청을 JSON 문자열로 직렬화한다
                              "key": has_key, "env": dict(os.environ)}).encode()  # 키 항목에 대응하는 값을 지정한다
        connection.sendmsg([request], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", descriptors))])  # Terraform 호스트 실행에서 sendmsg을 호출한다
        status = int(connection.recv(16))  # Terraform 호스트 실행의 상태를 정한다
        return 128 - status if status < 0 else status  # Terraform 호스트 실행 처리 결과를 호출부에 반환한다


if __name__ == "__main__":  # 이름 값이 비교 기준과 일치하는지 확인한다
    try:  # Terraform 호스트 실행 작업 중 발생할 예외를 이 범위에서 처리한다
        raise SystemExit(main())  # Terraform 호스트 실행에서 SystemExit을 호출부에 전달한다
    except (OSError, ValueError):  # Terraform 호스트 실행에서 OSError, ValueError을 받아 처리한다
        print("Terraform host runner unavailable.", file=sys.stderr)  # Terraform 호스트 실행에서 print을 호출한다
        raise SystemExit(125) from None  # Terraform 호스트 실행의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
