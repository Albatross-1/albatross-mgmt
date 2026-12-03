#!/usr/bin/env bash
# /check/U-08.sh
# U-08 관리자 그룹에 최소한의 계정 포함
#
# GID 0 그룹(root 그룹)은 "관리자 모임". 꼭 필요한 사람만 있어야함.
# [취약] root, 운영체제 기본 계정, U-08.conf 의 "allow 계정" 말고 다른 계정이 들어 있음
# [실행] sudo bash check/U-08.sh      (확인만 하고 아무것도 안바뀜)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux accounts config || exit 2

cce_title='관리자 그룹 최소 계정'
ETC=${ETC_DIR:-/etc}
CONF=${U08_CONF:-"$(dirname -- "${BASH_SOURCE[0]}")/U-08.conf"}

add() { printf -v "$1" '%s' "${!1:+${!1},}$2"; }
in_list() { grep -Fxq -- "$1" <<< "$2"; }

# 관리자 모임에 속한 계정: (1) group 파일의 구성원 + (2) 기본 그룹 번호가 0 인 계정
admin_users() {
    {
        awk -F: '$3 == "0" { n=split($4, m, ","); for (i=1;i<=n;i++) { gsub(/[[:space:]]/, "", m[i]); print m[i] } }' "$ETC/group"
        awk -F: '$1 !~ /^[+#-]/ && $4 == "0" { print $1 }' "$ETC/passwd"
    } | awk 'NF && !seen[$0]++'
}

cce_check() {
    cce_root || return
    local group_file=$ETC/group passwd_file=$ETC/passwd file allow user shell extra= base= ok=
    for file in "$group_file" "$passwd_file"; do
        [[ -r $file ]] || { cce_record "file.${file##*/}" "$file" '읽기 가능' '파일 없음 또는 읽을 수 없음' manual; return; }
    done
    if ! awk -F: '$3 == "0" { f=1 } END { exit !f }' "$group_file"; then
        cce_record group.admin "$group_file" 'GID 0 그룹 있음' 'GID 0 그룹 없음' manual
        return
    fi
    allow=$(cce_config_word_values "$CONF" allow)

    while IFS= read -r user; do
        [[ -n $user && $user != root ]] || continue
        if in_list "$user" "$allow"; then add ok "$user"; continue; fi
        # 아래 4개는 처음부터 관리자 그룹에 있는 기본 계정 (로그인 못 하면 ㄱㅊ)
        shell=$(U="$user" awk -F: '$1 == ENVIRON["U"] { print $7; exit }' "$passwd_file")
        case "$user" in
            sync|shutdown|halt|operator)
                if cce_no_login_shell "$shell"; then add base "$user"; continue; fi ;;
        esac
        add extra "$user"
    done < <(admin_users)

    if grep -q '^[+-]' "$group_file"; then cce_record group.nis "$group_file" '로컬 그룹' '외부(NIS) 항목 있음' manual; fi
    if [[ -n $extra ]]; then
        cce_record group.admin_members "$group_file, $passwd_file" 'root 와 허용 계정만' "불필요한 계정: $extra" fail
    else
        cce_record group.admin_members "$group_file, $passwd_file" 'root 와 허용 계정만' "추가 계정 없음 (기본: ${base:-없음}, 허용: ${ok:-없음})" pass
    fi
}

cce_run_check "$@"
