#!/usr/bin/env bash
# /check/U-30.sh
# U-30 UMASK 설정 관리
#
# umask는 새 파일이나 디렉터리를 만들 때 기본 권한에서 뺄 권한을 정해요.
# [양호] 022처럼 그룹과 다른 사용자의 쓰기 권한을 모두 제거하는 마스크
# [기준] 2026 KISA 상세가이드 62~64쪽
# [실행] sudo bash check/U-30.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_title='UMASK 설정 관리'
ETC=${ETC_DIR:-/etc}

check_umask_file() {
    local file=$1 kind=$2 settings number value result
    local expected='그룹 및 기타 사용자의 쓰기 권한 제거(022 비트 포함)'
    [[ -e $file || -L $file ]] || return 0

    # 로그인 설정은 마지막 UMASK 값을 읽고, 셸 스크립트는 실행하지 않고 읽어요.
    if [[ ! -f $file ]] || ! settings=$(cce_cmd awk -v kind="$kind" '
        { sub(/[[:space:]]*#.*/, ""); sub(/^[[:space:]]+/, ""); sub(/[[:space:]]+$/, "") }
        kind == "login" && $1 == "UMASK" { last = NR " " (NF == 2 ? $2 : "?") }
        kind == "shell" && /(^|[[:space:];&|])umask([[:space:];&|]|$)/ {
            if ($0 ~ /^umask[[:space:]]+[0-7]+[[:space:]]*;?$/) {
                sub(/;$/, "", $2); print NR, $2
            } else if ($0 != "umask" && $0 != "export umask") {
                print NR, "?"
            }
        }
        END { if (last != "") print last }
    ' "$file"); then
        cce_manual umask.file "$file" '설정 파일을 읽지 못했습니다.'
        return
    fi
    [[ -n $settings ]] || return 0

    while read -r number value; do
        if [[ ! $value =~ ^[0-7]{1,3}$ && ! $value =~ ^0[0-7]{3}$ ]]; then
            cce_manual umask.setting "$file:$number" '변수, 복합 명령 또는 숫자 외 마스크는 실제 로그인 세션에서 확인하세요.'
            continue
        fi
        result=fail
        (( (8#$value & 8#022) == 8#022 )) && result=pass
        cce_record umask.setting "$file:$number" "$expected" "$value" "$result"
    done <<< "$settings"
}

cce_check() {
    local file
    if [[ ! -d $ETC || ! -r $ETC || ! -x $ETC ]]; then
        cce_manual umask.files "$ETC" '설정 디렉터리를 읽을 수 없습니다.'
        return
    fi
    check_umask_file "$ETC/login.defs" login
    check_umask_file "$ETC/profile" shell
    if [[ -d $ETC/profile.d && ( ! -r $ETC/profile.d || ! -x $ETC/profile.d ) ]]; then
        cce_manual umask.files "$ETC/profile.d" '프로필 스크립트 목록을 읽을 수 없습니다.'
    fi
    for file in "$ETC"/profile.d/*.sh; do
        check_umask_file "$file" shell
    done
    if (( ${#cce_facts[@]} == 0 )); then
        cce_manual umask.setting "$ETC" '명시적인 UMASK 설정을 찾지 못했습니다. 실제 로그인 세션의 값을 확인하세요.'
    fi
}

cce_run_check "$@"
