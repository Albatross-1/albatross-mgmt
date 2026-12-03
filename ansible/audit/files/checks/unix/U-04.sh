#!/usr/bin/env bash
# /check/U-04.sh
# U-04 비밀번호 파일 보호
#
# passwd 파일은 누구나 볼 수 있는 "명단", shadow 파일은 관리자만 보는 "비밀 금고".
#               비밀번호가 명단이 아니라 금고에 알아볼 수 없게(암호화) 저장됐는지 확인해요.
# [양호] passwd 의 비밀번호 칸은 x, shadow 에는 암호화 값 또는 잠금 표시
# [실행] sudo bash check/U-04.sh      (확인만 해요. 비밀번호 값은 화면에 출력하지 안하게)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_title='비밀번호 파일 보호'
ETC=${ETC_DIR:-/etc}

# 이름을 쉼표로 이어 붙여서 표시. 사용: add 변수이름 값
add() { printf -v "$1" '%s' "${!1:+${!1},}$2"; }

# 비밀번호 칸의 종류를 알려줌: locked(잠김) empty(비어 있음) hashed(암호화) plain(그대로 보임)
classify() {
    local value=$1 locked=0
    [[ -n $value ]] || { echo empty; return; }
    case "$value" in
        '*'|NP|'*NP*'|UP) echo locked; return ;;
        '*LK*'*) locked=1; value=${value#'*LK*'} ;;
        '!'*|'*'*) locked=1; while [[ $value == '!'* || $value == '*'* ]]; do value=${value:1}; done ;;
    esac
    local modern='^\$[0-9A-Za-z_-]+\$.+'                 # $6$..., $y$... 같은 요즘 암호화 모양
    local old='^[./0-9A-Za-z]{13}([./0-9A-Za-z]{11})*$'  # 옛날 암호화 모양
    if [[ -z $value ]] && (( locked )); then echo locked
    elif [[ $value =~ $modern || $value =~ $old ]]; then echo hashed
    else echo plain; fi
}

# 점검 1: passwd(명단) 파일에 비밀번호가 남아 있지 않은지
check_passwd() {
    local src=$ETC/passwd user pw rest total=0 stored= empty= nis= odd=
    local expected="비밀번호 칸이 'x' 또는 잠금 표시"
    SHADOW_USERS=()          # 비밀번호가 금고(shadow)에 있다고 표시된 계정
    if [[ ! -r $src ]]; then
        cce_record passwd.file "$src" '읽기 가능' '파일 없음 또는 읽을 수 없음' manual
        return
    fi
    while IFS=: read -r user pw rest || [[ -n $user ]]; do
        case "$user" in ''|\#*) continue ;; +*|-*) add nis "$user"; continue ;; esac
        total=$((total + 1))
        if [[ $pw == x ]]; then SHADOW_USERS+=("$user"); continue; fi
        case "$(classify "$pw")" in
            locked) ;;                      # 저장된 비밀번호가 없음: PASS
            empty)  add empty "$user" ;;
            hashed) add stored "$user" ;;
            *)      add odd "$user" ;;
        esac
    done < "$src"

    if (( total == 0 )); then
        cce_record passwd.accounts "$src" "$expected" '계정 없음' manual
        return
    fi
    [[ -z $stored ]] || cce_record passwd.hash_stored "$src" "$expected" "암호 값이 명단에 있는 계정: $stored" fail
    [[ -z $empty ]] || cce_record passwd.empty_field "$src" "$expected" "비밀번호 칸이 빈 계정: $empty" fail
    [[ -z $odd ]] || cce_record passwd.unprotected "$src" "$expected" "평문 또는 알 수 없는 값 계정: $odd" fail
    [[ -z $nis ]] || cce_record passwd.nis_entry "$src" '로컬 계정' "외부(NIS) 항목: $nis" manual
    [[ -n $stored$empty$odd ]] || cce_record passwd.password_field "$src" "$expected" "계정 ${total}개 모두 충족" pass
}

# 점검 2: shadow(금고) 파일 안의 값이 안전한지
check_shadow() {
    local src=$ETC/shadow user pw rest plain= empty= missing=
    local expected='암호화 저장 또는 잠금'
    local -A seen=()
    if [[ ! -f $src ]]; then
        cce_record shadow.file "$src" '파일 있음' 'shadow 파일 없음' fail
        return
    fi
    if [[ ! -r $src ]]; then
        cce_record shadow.file "$src" '읽기 가능' '읽을 수 없음' manual
        return
    fi
    while IFS=: read -r user pw rest || [[ -n $user ]]; do
        case "$user" in ''|\#*|+*|-*) continue ;; esac
        seen[$user]=1
        case "$(classify "$pw")" in
            empty) add empty "$user" ;;
            plain) add plain "$user" ;;
        esac
    done < "$src"
    # 명단에는 x 라고 되어 있는데 금고에 없는 계정 찾기
    for user in "${SHADOW_USERS[@]}"; do
        [[ -n ${seen[$user]-} ]] || add missing "$user"
    done
    [[ -z $plain ]] || cce_record shadow.unencrypted "$src" "$expected" "암호화되지 않은 계정: $plain" fail
    [[ -z $empty ]] || cce_record shadow.empty "$src" "$expected" "빈 비밀번호 계정: $empty" fail
    [[ -z $missing ]] || cce_record shadow.missing "$src" '계정 항목 있음' "항목 없는 계정: $missing" manual
    [[ -n $plain$empty$missing ]] || cce_record shadow.encrypted "$src" "$expected" '충족' pass
}

cce_check() {
    cce_root || return
    check_passwd
    check_shadow
}

cce_run_check "$@"
