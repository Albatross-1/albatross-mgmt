#!/usr/bin/env bash
# /check/U-01.sh
# U-01 root 계정 원격 접속 제한
# 2026/11/28 16:57 수정본
# root 는 컴퓨터에서 무엇이든 할 수 있는 "대장 계정"
# telnet "암호화 안 된 옛날 원격 접속"
# 밖(원격)에서 대장 계정으로 바로 들어오지 못하게 막았는지 확인
# [양호] SSH 는 PermitRootLogin no, Telnet 은 안 쓰거나 root 접속을 막은 상태
# [실행] sudo bash check/U-01.sh
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

# 1) 팀 공통 함수를 불러옴 (result=결과 출력, linux=점검 틀, net=서비스 확인)
source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux net || exit 2

cce_title='root 계정 원격 접속 제한'   # 결과에 표시될 항목 이름
ETC=${ETC_DIR:-/etc}                   # 설정 파일 폴더 (보통 /etc)

# 2) SSH(암호화된 원격 접속) 확인
check_ssh() {
    local settings value result

    # SSH 프로그램이 꺼져 있으면 SSH 로는 들어올 수 없으니 통과
    if ! pgrep -x sshd >/dev/null 2>&1 &&
       ! cce_cmd systemctl is-active --quiet ssh.socket &&
       ! cce_cmd systemctl is-active --quiet sshd.socket; then
        cce_record ssh.service 'pgrep, systemctl' '미사용 또는 root 접속 차단' '미사용' pass
        return
    fi

    # sshd -T 는 "지금 실제로 적용되는 설정"을 모두 보여줌
    if settings=$(cce_cmd sshd -T); then
        value=$(awk '$1 == "permitrootlogin" { print $2 }' <<< "$settings")
        case "$value" in
            no) result=pass ;;                       # root 접속 금지: pass
            '') result=manual value='값 없음' ;;     # 값을 못 찾음: 직접 확인
            *)  result=fail ;;                       # 그 외는 root 접속 가능: fail
        esac
        cce_record ssh.permit_root_login 'sshd -T' 'no' "$value" "$result"
    else
        cce_record ssh.permit_root_login 'sshd -T' 'no' '명령 실행 실패' manual
    fi

    # Match 블록은 "특정 조건에서만 다른 설정"이라 사람이 한 번 더 체크해야함.
    if grep -rqsiE '^[[:space:]]*Match[[:space:]]' "$ETC/ssh/sshd_config" "$ETC/ssh/sshd_config.d/"; then
        cce_record ssh.match_block "$ETC/ssh" 'Match 블록 없음' 'Match 블록 있음 (PermitRootLogin 확인 필요)' manual
    fi
}

# 3) Telnet 확인
check_telnet() {
    local pam

    # 공통 함수로 서비스 목록과 열린 포트를 가져옴. Telnet 포트번호 23번
    cce_network boot || return
    cce_service 'telnet|telnetd|in\.telnetd' tcp 23 || return
    if ! cce_service_present; then
        cce_record telnet.service 'systemctl, ss' '미사용 또는 root 접속 차단' '미사용' pass
        return
    fi

    # Telnet 을 쓴다면, root 를 막는 장치(pam_securetty)가 있어야함.
    # Rocky 계열의 원격 로그인 설정은 pam.d/remote 파일.
    pam=$ETC/pam.d/login
    [[ ! -f $ETC/pam.d/remote ]] || pam=$ETC/pam.d/remote

    if grep -qsE '^[[:space:]]*auth[[:space:]]+(required|requisite)[[:space:]]+([^[:space:]]*/)?pam_securetty\.so' "$pam"; then
        cce_record telnet.pam_securetty "$pam" 'pam_securetty 적용' '적용' pass
    else
        cce_record telnet.pam_securetty "$pam" 'pam_securetty 적용' '미적용' fail
    fi

    # securetty 파일은 root 가 들어올 수 있는 터미널 목록. pts/ (원격)가 있으면 안됨.
    if [[ ! -f $ETC/securetty ]]; then
        cce_record telnet.securetty "$ETC/securetty" '파일 있음, pts/ 없음' '파일 없음' fail
    elif grep -qE '^[[:space:]]*pts/' "$ETC/securetty"; then
        cce_record telnet.securetty "$ETC/securetty" '파일 있음, pts/ 없음' 'pts/ 항목 있음' fail
    else
        cce_record telnet.securetty "$ETC/securetty" '파일 있음, pts/ 없음' 'pts/ 항목 없음' pass
    fi

    # 설정에 적혀 있어도 실제 부품(모듈 파일)이 없으면 동작안함.
    if [[ -z $(find /lib /lib64 /usr/lib /usr/lib64 -name pam_securetty.so 2>/dev/null) ]]; then
        cce_record telnet.pam_module '/lib, /usr/lib' 'pam_securetty.so 있음' '모듈 없음' manual
    fi
}

# 4) 점검 순서: 관리자 권한 확인 -> SSH -> Telnet
cce_check() {
    cce_root || return
    check_ssh
    check_telnet
}

# 5) 공통 함수가 점검을 실행하고 결과(JSON 한 줄)를 출력.
cce_run_check "$@"
