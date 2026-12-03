#!/usr/bin/env bash
# /check/U-11.sh
# U-11 사용자 shell 점검
#
# shell 은 로그인하면 열리는 "명령 입력창". 프로그램용 계정은
#               사람이 로그인할 일이 없으니 입력창이 열리지 않게(nologin) 해야함.
# [양호] 아래 목록 계정의 shell 이 /sbin/nologin 또는 /bin/false
# [실행] sudo bash check/U-11.sh      (확인만 하고 아무것도 바꾸지 않음)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_title='로그인 불필요 계정의 shell 제한'
ETC=${ETC_DIR:-/etc}
# 로그인이 필요 없는 계정 목록 (앞뒤 빈칸은 정확히 비교하기 위한 것)
TARGETS=' daemon bin sys adm listen nobody nobody4 noaccess diag operator games gopher '

add() { printf -v "$1" '%s' "${!1:+${!1},}$2"; }

cce_check() {
    cce_root || return
    local src=$ETC/passwd user pw uid gid gecos home shell bad= ok=
    if [[ ! -r $src || ! -s $src ]]; then
        cce_record passwd.accounts "$src" '계정 명단 읽기' '파일이 없거나 비어 있음' manual
        return
    fi
    while IFS=: read -r user pw uid gid gecos home shell || [[ -n $user ]]; do
        [[ -n $user && $TARGETS == *" $user "* ]] || continue     # 목록에 있는 계정만
        case "$shell" in
            /bin/false|/usr/bin/false|/sbin/nologin|/usr/sbin/nologin) add ok "$user" ;;
            *) add bad "$user(${shell:-빈 값})" ;;                # 빈 값도 로그인 가능해서 위험
        esac
    done < "$src"

    if [[ -n $bad ]]; then
        cce_record shell.assigned "$src" '/bin/false 또는 nologin' "로그인 shell 이 있는 계정: $bad" fail
    else
        cce_record shell.restricted "$src" '/bin/false 또는 nologin' "충족: ${ok:-대상 계정 없음}" pass
    fi
}

cce_run_check "$@"
