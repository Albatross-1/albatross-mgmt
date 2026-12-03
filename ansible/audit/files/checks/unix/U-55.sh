#!/usr/bin/env bash
# KISA U-55 FTP 계정 Shell 제한
set -uo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

readonly cce_title='FTP 계정 Shell 제한'

cce_check() {
    local entry rc shell result=fail
    # getent의 종료 코드 2는 ftp 계정 미발견을 뜻한다. 조회 오류는 수동 확인으로 남긴다.
    entry=$(cce_cmd getent passwd ftp)
    rc=$?
    if (( rc == 2 )); then
        cce_record ftp.shell 'getent passwd ftp' 'ftp 계정 없음 또는 로그인 불가 셸' 'ftp 계정 없음' pass
        return
    fi
    if (( rc != 0 )) || [[ $entry == *$'\n'* || ! $entry =~ ^ftp(:[^:]*){6}$ ]]; then
        cce_manual ftp.shell 'getent passwd ftp' 'ftp 계정의 로그인 셸을 확인하지 못했습니다.'
        return
    fi
    # 계정 레코드의 마지막 필드인 로그인 셸을 확인한다.
    shell=${entry##*:}
    case $shell in
        /bin/false|/usr/bin/false|/sbin/nologin|/usr/sbin/nologin|/bin/nologin|/usr/bin/nologin) result=pass ;;
    esac
    cce_record ftp.shell 'getent passwd ftp' 'false 또는 nologin' "${shell:-기본 로그인 셸}" "$result"
}

cce_run_check "$@"
