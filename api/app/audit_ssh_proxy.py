"""Carry one CCE SSH connection over a host-published Unix socket."""  # 점검용 SSH 연결의 용도와 사용 조건을 설명한다

import os  # 점검용 SSH 연결에 필요한 os 모듈을 불러온다
import socket  # 점검용 SSH 연결에 필요한 socket 모듈을 불러온다
import sys  # 점검용 SSH 연결에 필요한 sys 모듈을 불러온다
from threading import Thread  # threading에서 Thread를 가져온다


def send_stdin(connection):  # 연결을 받아 점검용 SSH 연결의 send_stdin 작업을 처리한다
    try:  # 점검용 SSH 연결 작업 중 발생할 예외를 이 범위에서 처리한다
        while data := os.read(0, 65536):  # 점검용 SSH 연결의 반복을 계속할 조건을 확인한다
            connection.sendall(data)  # 점검용 SSH 연결에서 sendall을 호출한다
        connection.shutdown(socket.SHUT_WR)  # 점검용 SSH 연결에서 shutdown을 호출한다
    except OSError:  # 점검용 SSH 연결에서 OSError을 받아 처리한다
        return  # 점검용 SSH 연결 처리를 여기서 끝낸다


def main(path):  # 점검용 SSH 연결에서 명령행 인수를 받아 요청한 작업을 실행한다
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:  # 점검용 SSH 연결 처리 후 자원을 정리할 수 있게 범위를 정한다
        connection.connect(path)  # 점검용 SSH 연결에서 connect을 호출한다
        Thread(target=send_stdin, args=(connection,), daemon=True).start()  # 점검용 SSH 연결에서 Thread를 호출한다
        while data := connection.recv(65536):  # 점검용 SSH 연결의 반복을 계속할 조건을 확인한다
            sys.stdout.buffer.write(data)  # sys.stdout.buffer을 기록한다
            sys.stdout.buffer.flush()  # 점검용 SSH 연결에서 flush을 호출한다


if __name__ == "__main__":  # 이름 값이 비교 기준과 일치하는지 확인한다
    try:  # 점검용 SSH 연결 작업 중 발생할 예외를 이 범위에서 처리한다
        main(sys.argv[1])  # 점검용 SSH 연결에서 main을 호출한다
    except OSError:  # 점검용 SSH 연결에서 OSError을 받아 처리한다
        sys.exit(1)  # 점검용 SSH 연결에서 exit을 호출한다
