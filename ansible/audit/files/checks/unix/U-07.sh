#!/usr/bin/env bash
# /check/U-07.sh
# U-07 불필요한 계정 제거
#
# 아무도 안 쓰는 계정은 "주인 없는 열쇠". 그런 계정이 남아 있는지 찾아요.
# [취약] check/U-07.conf 에 "remove 계정이름" 으로 적은 계정이 남아 있음
# [직접 확인] 로그인할 수 있는데 최근 90일 접속 기록이 없는 계정
#             (계속 써야 하면 U-07.conf 에 "allow 계정이름")
# [실행] sudo bash check/U-07.sh      (확인만 하고 아무것도 바꾸지 않음)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux accounts config || exit 2

cce_title='불필요한 계정 제거'
ETC=${ETC_DIR:-/etc}
CONF=${U07_CONF:-"$(dirname -- "${BASH_SOURCE[0]}")/U-07.conf"}   # 선택 사항인 설정 파일
DAYS=${U07_DAYS:-90}

add() { printf -v "$1" '%s' "${!1:+${!1},}$2"; }     # 이름을 쉼표로 이어 붙이기
in_list() { grep -Fxq -- "$1" <<< "$2"; }            # 목록에 있는지 확인

# 최근 90일 안에 접속한 계정 이름 모으기
recent_users() {
    cce_cmd lastlog -t "$DAYS" | awk 'NR > 1 { print $1 }'
    cce_cmd last -w -s "-${DAYS}days" | awk 'NF > 3 { print $1 }'
}

cce_check() {
    cce_root || return
    local src=$ETC/passwd user pw uid gid gecos home shell
    local allow remove recent listed= idle= base= nis= ok=
    if [[ ! -r $src ]]; then
        cce_record passwd.file "$src" '읽기 가능' '파일 없음 또는 읽을 수 없음' manual
        return
    fi
    allow=$(cce_config_word_values "$CONF" allow)     # 써도 된다고 적은 계정
    remove=$(cce_config_word_values "$CONF" remove)   # 지워야 한다고 적은 계정
    recent=$(recent_users)

    # 계정을 한 줄씩 살펴봄
    while IFS=: read -r user pw uid gid gecos home shell || [[ -n $user ]]; do
        case "$user" in ''|\#*) continue ;; +*|-*) add nis "$user"; continue ;; esac
        if in_list "$user" "$remove"; then add listed "$user"; continue; fi
        [[ $user != root ]] || continue
        cce_no_login_shell "$shell" && continue       # 로그인 못 하는 계정은 통과
        in_list "$user" "$allow" && { add ok "$user"; continue; }
        case "$user" in
            lp|uucp|nuucp) add base "$user" ;;        # 원래 로그인이 필요 없는 기본 계정
            *) if in_list "$user" "$recent"; then add ok "$user"; else add idle "$user"; fi ;;
        esac
    done < "$src"

    [[ -z $listed ]] || cce_record account.remove_listed "$CONF" '삭제 지정 계정 없음' "남아 있는 삭제 지정 계정: $listed" fail
    [[ -z $base ]] || cce_record account.default_login "$src" '기본 계정은 로그인 불가' "로그인 가능한 기본 계정: $base" manual
    [[ -z $idle ]] || cce_record account.unused "lastlog/last (${DAYS}일)" '오래 안 쓴 계정 없음' "접속 기록이 없는 로그인 계정: $idle" manual
    [[ -z $nis ]] || cce_record account.nis "$src" '로컬 계정' "외부(NIS) 항목: $nis" manual
    [[ -n $listed$base$idle$nis ]] ||
        cce_record account.review "$src" '불필요한 계정 없음' "사용 중 또는 허용 계정: ${ok:-없음(root 외 로그인 계정 없음)}" pass
}

cce_run_check "$@"
