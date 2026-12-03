#!/usr/bin/env bash
# /check/U-02.sh
# U-02 비밀번호 관리정책 설정
#
# 비밀번호를 "어렵게 만들고, 가끔 바꾸고, 옛날 것을 다시 못 쓰게" 했는지 확인해요.
# [양호] 대문자·소문자·숫자·특수문자 포함 8자 이상, 최소 1일, 최대 90일, 지난 비밀번호 4개 기억
# [실행] sudo bash check/U-02.sh      (확인만 하고 아무것도 바꾸지 않아요)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_title='비밀번호 관리정책 설정'
ETC=${ETC_DIR:-/etc}

# 지켜야 할 기준 숫자
MIN_LEN=8        # 최소 글자 수
MIN_DAYS=1       # 바꾼 뒤 최소 1일은 유지
MAX_DAYS=90      # 90일 안에 한 번은 변경
REMEMBER=4       # 지난 비밀번호 최근 4개는 재사용 금지

# ---------- 작은 도구들 ----------

# 숫자인지 확인 (음수 포함)
is_int() { [[ $1 =~ ^-?[0-9]+$ ]]; }

# 설정 파일에서 어떤 키의 "마지막 값"을 읽음. "키 = 값", "키 값", "키" 모두 가능
# 사용: conf_get 키 파일...
conf_get() {
    local key=$1 file files=()
    shift
    for file in "$@"; do [[ -f $file ]] && files+=("$file"); done
    (( ${#files[@]} )) || return 0
    awk -v key="$key" '
        { sub(/#.*/, ""); gsub(/=/, " ") }           # 주석 지우고 = 는 빈칸으로
        $1 == key { val = (NF > 1 ? $2 : "yes") }    # 값이 없으면 yes
        END { if (val != "") print val }' "${files[@]}"
}

# PAM(로그인 검사 규칙) 파일의 password 줄에서 특정 부품(모듈)의 첫 줄을 "줄번호 내용"으로 출력
pam_line() {
    awk -v mod="$2" '
        { sub(/#.*/, "") }
        $1 == "password" || $1 == "-password" {
            for (i = 3; i <= NF; i++) {
                n = split($i, p, "/")
                if (p[n] == mod) { print NR, $0; exit }
            }
        }' "$1"
}

# PAM 줄에 직접 적힌 옵션 값 (설정 파일보다 우선)
pam_arg() {
    local word value=
    local -a words
    read -r -a words <<< "$1"
    for word in "${words[@]}"; do
        case "$word" in
            "$2"=*) value=${word#*=} ;;
            "$2")   value=yes ;;
        esac
    done
    echo "$value"
}

# 부품(모듈)이 있고, 실패하면 막고(required), 기본 부품(pam_unix)보다 위에 있는지 확인
# 사용: check_module 이름 파일 부품 부품줄 unix줄
check_module() {
    local key=$1 src=$2 module=$3 line=$4 unix=$5 number type control rest
    if [[ -z $line ]]; then
        cce_record "$key.module" "$src" "$module 적용" 'password 설정에 없음' fail
        return 1
    fi
    read -r number type control rest <<< "$line"
    case "$control" in
        required|requisite) cce_record "$key.control" "$src" 'required 또는 requisite' "$control" pass ;;
        \[*) cce_record "$key.control" "$src" 'required 또는 requisite' '대괄호 형식' manual ;;
        *)   cce_record "$key.control" "$src" 'required 또는 requisite' "$control" fail ;;
    esac
    # PAM 은 위에서부터 차례로 읽으므로 순서가 중요.
    if [[ -z $unix ]]; then
        cce_record "$key.order" "$src" 'pam_unix.so 위' 'pam_unix.so 줄 없음' manual
    elif (( number < ${unix%% *} )); then
        cce_record "$key.order" "$src" 'pam_unix.so 위' '위' pass
    else
        cce_record "$key.order" "$src" 'pam_unix.so 위' '아래' fail
    fi
}

# 숫자 비교. 사용: judge 이름 출처 값 비교연산자 기준 설명
judge() {
    if [[ -z $3 ]]; then
        cce_record "$1" "$2" "$6" '설정 없음' fail
    elif ! is_int "$3"; then
        cce_record "$1" "$2" "$6" "$3" manual
    elif [ "$3" "$4" "$5" ]; then
        cce_record "$1" "$2" "$6" "$3" pass
    else
        cce_record "$1" "$2" "$6" "$3" fail
    fi
}

# 값이 필요 없는 옵션(enforce_for_root: root 에게도 적용)이 있는지 확인
flag() {
    if [[ -n $3 ]]; then cce_record "$1" "$2" '설정' '설정' pass
    else cce_record "$1" "$2" '설정' '설정 없음' fail; fi
}

# ---------- 점검 1: 복잡하게 만들기 + 재사용 금지 ----------
check_pam_policy() {
    local quality_files history_conf name pam unix line key src value old found=0
    quality_files=("$ETC"/security/pwquality.conf.d/*.conf "$ETC/security/pwquality.conf")  # 뒤 파일이 우선
    history_conf=$ETC/security/pwhistory.conf

    # 배포판마다 파일 이름이 달름 (Rocky: system-auth, password-auth / Ubuntu: common-password)
    for name in system-auth password-auth common-password; do
        pam=$ETC/pam.d/$name
        [[ -f $pam ]] || continue
        found=1
        unix=$(pam_line "$pam" pam_unix.so)

        # (가) 복잡성 검사 부품: pam_pwquality
        line=$(pam_line "$pam" pam_pwquality.so)
        if check_module "$name.pwquality" "$pam" pam_pwquality.so "$line" "$unix"; then
            [[ -z $(pam_arg "$line" conf) ]] ||
                cce_record "$name.pwquality.conf" "$pam" 'conf= 옵션 없음' '다른 설정 파일 사용' manual
            # dcredit=숫자, ucredit=대문자, lcredit=소문자, ocredit=특수문자 (-1 은 "1개 이상 필수")
            for key in minlen dcredit ucredit lcredit ocredit; do
                src=$pam
                value=$(pam_arg "$line" "$key")
                if [[ -z $value ]]; then
                    src='pwquality.conf, pwquality.conf.d'
                    value=$(conf_get "$key" "${quality_files[@]}")
                fi
                if [[ $key == minlen ]]; then
                    judge "$name.pwquality.$key" "$src" "$value" -ge "$MIN_LEN" "$MIN_LEN 이상"
                else
                    judge "$name.pwquality.$key" "$src" "$value" -le -1 '-1 이하'
                fi
            done
            src=$pam
            value=$(pam_arg "$line" enforce_for_root)
            if [[ -z $value ]]; then
                src='pwquality.conf, pwquality.conf.d'
                value=$(conf_get enforce_for_root "${quality_files[@]}")
            fi
            flag "$name.pwquality.enforce_for_root" "$src" "$value"
        fi

        # (나) 지난 비밀번호 기억 부품: pam_pwhistory
        line=$(pam_line "$pam" pam_pwhistory.so)
        old=$(pam_arg "$unix" remember)
        if [[ -z $line ]] && is_int "${old:-x}" && (( old >= REMEMBER )); then
            cce_record "$name.pwhistory.remember" "$pam (pam_unix.so)" 'pam_pwhistory 적용, root 포함' \
                "pam_unix remember=$old" manual
        elif check_module "$name.pwhistory" "$pam" pam_pwhistory.so "$line" "$unix"; then
            src=$pam
            value=$(pam_arg "$line" remember)
            [[ -n $value ]] || { src=$history_conf; value=$(conf_get remember "$history_conf"); }
            judge "$name.pwhistory.remember" "$src" "$value" -ge "$REMEMBER" "$REMEMBER 이상"
            src=$pam
            value=$(pam_arg "$line" enforce_for_root)
            [[ -n $value ]] || { src=$history_conf; value=$(conf_get enforce_for_root "$history_conf"); }
            flag "$name.pwhistory.enforce_for_root" "$src" "$value"
        fi
    done
    (( found )) || cce_record pam.password_stack "$ETC/pam.d" 'system-auth 또는 common-password' '파일 없음' manual
}

# ---------- 점검 2: 새로 만드는 계정의 기본 사용 기간 ----------
check_login_defs() {
    local src=$ETC/login.defs value
    if [[ ! -r $src ]]; then
        cce_record login_defs "$src" '읽기 가능' '읽을 수 없음' manual
        return
    fi
    value=$(conf_get PASS_MAX_DAYS "$src")
    if is_int "${value:-x}" && (( value < 1 )); then
        cce_record login_defs.PASS_MAX_DAYS "$src" "1~$MAX_DAYS" "$value" fail
    else
        judge login_defs.PASS_MAX_DAYS "$src" "$value" -le "$MAX_DAYS" "1~$MAX_DAYS"
    fi
    value=$(conf_get PASS_MIN_DAYS "$src")
    judge login_defs.PASS_MIN_DAYS "$src" "$value" -ge "$MIN_DAYS" "$MIN_DAYS 이상"
}

# ---------- 점검 3: 이미 있는 계정 (root 포함) ----------
# login.defs 는 새 계정에만 적용되므로, shadow(비밀번호 장부)의 실제 값도 확인해요.
check_accounts() {
    local src=$ETC/shadow user hash last min max rest observed result count=0
    local expected="비밀번호 변경일 있음, 최소 ${MIN_DAYS}일 이상, 최대 ${MAX_DAYS}일 이하"
    if [[ ! -r $src ]]; then
        cce_record shadow "$src" "$expected" '읽을 수 없음' manual
        return
    fi
    while IFS=: read -r user hash last min max rest; do
        [[ $hash == \$* ]] || continue          # 비밀번호로 로그인하는 계정만
        count=$((count + 1))
        observed="최소 ${min:-없음}, 최대 ${max:-없음}"
        result=fail
        if [[ -z $last ]]; then
            observed="변경일 없음, $observed"
        elif [[ $last == 0 ]]; then
            observed="변경 필요 상태(변경일 0), $observed"
        elif is_int "${min:-x}" && is_int "${max:-x}" &&
             (( min >= MIN_DAYS && max >= 1 && max <= MAX_DAYS )); then
            result=pass
        fi
        cce_record "shadow.$user.aging" "$src" "$expected" "$observed" "$result"
    done < "$src"
    (( count )) || cce_record shadow.accounts "$src" "$expected" '비밀번호가 설정된 계정 없음' manual
}

cce_check() {
    cce_root || return
    check_pam_policy
    check_login_defs
    check_accounts
}

cce_run_check "$@"
