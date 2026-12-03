#!/usr/bin/env bash
# /check/U-32.sh
# U-32 홈 디렉토리로 지정한 디렉토리의 존재 관리
#
# 계정에 설정된 홈 경로가 실제 디렉터리를 가리키는지 확인해요.
# [양호] 로그인 가능한 모든 계정에 홈 디렉터리가 존재함
# [기준] 2026 KISA 상세가이드 66쪽
# [실행] sudo bash check/U-32.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux accounts || exit 2

cce_title='홈 디렉토리로 지정한 디렉토리의 존재 관리'

cce_check() {
    local records name password uid gid gecos home shell details
    local expected='절대 경로의 홈 디렉터리가 존재함'
    local checked=0
    if ! records=$(cce_nss_records passwd) || [[ -z $records ]]; then
        cce_manual home.accounts 'getent passwd' '계정 목록을 읽지 못했습니다.'
        return
    fi

    # 파일, 끊어진 링크, 접근 오류를 서로 구분해서 기록해요.
    while IFS=: read -r name password uid gid gecos home shell; do
        cce_no_login_shell "$shell" && continue
        ((checked += 1))
        if [[ $home != /* ]]; then
            cce_record home.directory "$name" "$expected" '홈 경로가 비어 있거나 절대 경로가 아님' fail
        elif [[ -d $home ]]; then
            cce_record home.directory "$home" "$expected" "계정=$name, 디렉터리 있음" pass
        elif details=$(LC_ALL=C timeout --foreground 8 stat -L -- "$home" 2>&1 >/dev/null) ||
             [[ $details == *': No such file or directory' || $details == *': Not a directory' ]]; then
            cce_record home.directory "$home" "$expected" "계정=$name, 디렉터리 없음" fail
        else
            cce_manual home.directory "$home" "계정=$name, 경로를 확인하지 못했습니다."
        fi
    done <<< "$records"
    if (( checked == 0 )); then
        cce_record home.accounts 'getent passwd' '로그인 가능한 계정의 홈 점검' '대상 계정 없음' pass
    fi
}

cce_run_check "$@"
