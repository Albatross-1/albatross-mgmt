#!/usr/bin/env bash
# /check/U-05.sh
# U-05 root 이외의 UID '0' 금지
#
# 컴퓨터는 계정을 이름이 아니라 번호(UID)로 구분. 0번은 "대장 번호".
#               root 말고 다른 계정이 0번을 갖고 있으면 대장이 두 명이 되는 셈이라 위험.
# [양호] UID 0 인 계정은 root 하나
# [실행] sudo bash check/U-05.sh      (확인만 하고 아무것도 바꾸지 않아요)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux accounts || exit 2

cce_title='root 이외의 UID 0 금지'
ETC=${ETC_DIR:-/etc}

add() { printf -v "$1" '%s' "${!1:+${!1},}$2"; }   # 이름을 쉼표로 이어 붙이기

# 번호가 0 인지 확인 (00, +0, 앞에 빈칸이 있어도 0 으로 읽힐 수 있음)
is_uid_zero() { [[ $1 =~ ^[[:space:]]*\+?0+$ ]]; }

# 점검 1: 이 컴퓨터의 계정 명단(passwd)
check_passwd() {
    local src=$ETC/passwd line user pw uid rest total=0 root_lines=0 root_uid= extra= bad= nis=
    local expected='UID 0 계정은 root 하나'
    if [[ ! -f $src || ! -r $src ]]; then
        cce_record passwd.file "$src" '읽기 가능' '파일 없음 또는 읽을 수 없음' manual
        return
    fi
    while IFS= read -r line || [[ -n $line ]]; do
        line=${line#"${line%%[![:space:]]*}"}                 # 앞쪽 빈칸 지우기
        case "$line" in ''|\#*) continue ;; esac
        IFS=: read -r user pw uid rest <<< "$line"            # : 로 나눠 읽기
        case "$user" in +*|-*) add nis "$user"; continue ;; esac
        total=$((total + 1))
        if [[ $user == root ]]; then root_lines=$((root_lines + 1)); root_uid=$uid; fi
        if is_uid_zero "$uid"; then
            [[ $user == root ]] || add extra "${user:-(이름 없음)}"
        elif [[ ! $uid =~ ^[0-9]+$ ]]; then
            add bad "${user:-(이름 없음)}"
        fi
    done < "$src"

    if (( total == 0 )); then
        cce_record passwd.accounts "$src" "$expected" '계정 없음' manual
        return
    fi
    [[ -z $extra ]] || cce_record passwd.extra_uid_zero "$src" "$expected" "root 외 UID 0 계정: $extra" fail
    [[ -z $bad ]] || cce_record passwd.invalid_uid "$src" '숫자 UID' "UID 형식 오류 계정: $bad" manual
    [[ -z $nis ]] || cce_record passwd.nis_entry "$src" '로컬 계정' "외부(NIS) 항목: $nis" manual
    if (( root_lines != 1 )) || ! is_uid_zero "$root_uid"; then
        cce_record passwd.root_account "$src" 'root 계정 1개, UID 0' "root 항목 ${root_lines}개, UID: ${root_uid:-없음}" manual
    elif [[ -z $extra$bad ]]; then
        cce_record passwd.uid_zero "$src" "$expected" "계정 ${total}개 중 UID 0 은 root 뿐" pass
    fi
}

# 점검 2: 외부 서버(LDAP 등)에서 오는 계정까지 확인 (실제 /etc 를 점검할 때만)
check_nss() {
    [[ $ETC == /etc ]] || return 0
    local records user pw uid rest extra=
    if ! records=$(cce_nss_records passwd) || [[ -z $records ]]; then
        cce_record nss.query 'getent passwd' '조회 성공' '계정 조회 실패' manual
        return
    fi
    while IFS=: read -r user pw uid rest; do
        case "$user" in ''|root|+*|-*) continue ;; esac
        is_uid_zero "$uid" || continue
        # passwd 파일에서 이미 알려 준 계정은 두 번 말하지 않기
        awk -F: -v u="$user" '$1 == u && $3 ~ /^[ \t]*[+]?0+$/ { f=1 } END { exit !f }' "$ETC/passwd" && continue
        [[ ,$extra, == *",$user,"* ]] || add extra "$user"
    done <<< "$records"
    if [[ -n $extra ]]; then
        cce_record nss.extra_uid_zero 'getent passwd' 'UID 0 계정은 root 하나' "passwd 파일 외 UID 0 계정: $extra" fail
    else
        cce_record nss.uid_zero 'getent passwd' '추가 UID 0 계정 없음' '추가 계정 없음(조회 가능 범위)' pass
    fi
}

cce_check() {
    cce_root || return
    check_passwd
    check_nss
}

cce_run_check "$@"
