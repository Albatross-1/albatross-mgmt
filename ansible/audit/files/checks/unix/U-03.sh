#!/usr/bin/env bash
# /check/U-03.sh
# U-03 계정 잠금 임계값 설정
#
# 비밀번호를 여러 번 틀리면 계정을 "잠시 잠그는지" 확인.
#               (누가 비밀번호를 계속 찍어 보는 것을 막기 위해서)
# [양호] 잠금 횟수(deny)가 1~10    [취약] 설정 없음/ 0 / 10 초과
# [실행] sudo bash check/U-03.sh      (확인만 하고 아무것도 안바꿈)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_title='계정 잠금 임계값 설정'
ETC=${ETC_DIR:-/etc}
MAX=10           # 이 횟수 이하로 잠가야함

# "키 = 값" 모양의 파일에서 마지막 값을 읽어요. (주석은 무시)
get_kv() {
    awk -v k="$2" '{ sub(/#.*/, "") }
        index($0, "=") {
            n = substr($0, 1, index($0, "=") - 1); x = substr($0, index($0, "=") + 1)
            gsub(/[ \t\r]/, "", n); gsub(/[ \t\r]/, "", x)
            if (n == k) v = x
        } END { print v }' "$1"
}

# 잠금 횟수가 기준(1~10)에 적합한지 판정. 사용: judge 이름 출처 값
judge() {
    local expected="1~$MAX"
    case "$3" in
        '')       cce_record "$1" "$2" "$expected" '미설정' fail ;;
        *[!0-9]*) cce_record "$1" "$2" "$expected" "숫자가 아닌 값($3)" manual ;;
        *)
            if (( 10#$3 >= 1 && 10#$3 <= MAX )); then cce_record "$1" "$2" "$expected" "$3" pass
            else cce_record "$1" "$2" "$expected" "$3 (기준 범위 아님)" fail; fi ;;
    esac
}

cce_check() {
    cce_root || return
    local name file lines line value src conf_file module found=0

    # Rocky: system-auth, password-auth(SSH용) / Ubuntu: common-auth
    for name in system-auth password-auth common-auth; do
        file=$ETC/pam.d/$name
        [[ -f $file ]] || continue
        found=1
        if [[ ! -r $file ]]; then
            cce_record "$name" "$file" '읽기 가능' '권한 없음' manual
            continue
        fi

        # 로그인(auth) 줄 중에서 "잠금 담당 부품"이 있는 줄만 골라냄.
        lines=$(awk '{ sub(/#.*/, "") }
            ($1 == "auth" || $1 == "-auth") && /pam_(faillock|tally2?)\.so/' "$file")
        if [[ -z $lines ]]; then
            cce_record "$name.lock_module" "$file" '잠금 부품 적용' '미적용' fail
            continue
        fi

        # pam_faillock 은 authfail 줄 카운트로 실패 횟수를 실제로 샘.
        if [[ $lines == *pam_faillock* && $lines != *authfail* ]]; then
            cce_record "$name.faillock_authfail" "$file" 'authfail 줄 있음' '없음 (실제 잠금 동작 확인 필요)' manual
        fi

        # 줄마다 deny 값을 확인해요. 줄에 직접 적은 값이 설정 파일보다 우선.
        while IFS= read -r line; do
            value=$(awk '{ for (i = 1; i <= NF; i++) if ($i ~ /^deny=/) { split($i, a, "="); v = a[2] } } END { print v }' <<< "$line")
            src=$file
            if [[ -z $value && $line == *pam_faillock* ]]; then
                # conf= 로 다른 설정 파일을 지정했는지 확인
                conf_file=$(awk '{ for (i = 1; i <= NF; i++) if ($i ~ /^conf=/) { split($i, a, "="); print a[2] } }' <<< "$line")
                conf_file=${conf_file:-$ETC/security/faillock.conf}
                if [[ -r $conf_file ]]; then value=$(get_kv "$conf_file" deny); src="$file -> $conf_file"; fi
            fi
            [[ $line =~ pam_(faillock|tally2?)\.so ]] && module=${BASH_REMATCH[0]}
            judge "$name.$module:deny" "$src" "$value"
        done <<< "$lines"
    done
    (( found )) || cce_record pam_file "$ETC/pam.d" '로그인 설정 파일 있음' '없음' manual
}

cce_run_check "$@"
