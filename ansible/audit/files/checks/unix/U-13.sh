#!/usr/bin/env bash
# /check/U-13.sh
# U-13 안전한 비밀번호 암호화 알고리즘 사용
#
# 컴퓨터는 비밀번호를 그대로 적지 않고 "암호문"으로 바꿔서 저장.
#               바꾸는 방법(알고리즘)이 약하면 암호문을 훔친 사람이 비밀번호를 알아낼 수 있어서 조심.
# [암호문 맨 앞 표시]  $1$ = MD5(약함)   $5$ = SHA-256   $6$ = SHA-512   $y$ = yescrypt
# [양호] 저장된 암호문, login.defs 설정, PAM 설정이 모두 SHA-256 / SHA-512 / yescrypt
# [직접 확인] Blowfish($2) 같은 다른 방식, PAM 에 방식이 안 적힘
# [실행] sudo bash check/U-13.sh      (확인만 해요. 암호문은 화면에 출력하지 않음)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_title='안전한 비밀번호 암호화 알고리즘 사용'
ETC=${ETC_DIR:-/etc}
GOOD='SHA-256, SHA-512, yescrypt'

# 암호문의 앞 표시를 보고 "판정|방식 이름"을 알려줌.
hash_type() {
    local value=$1
    # 잠긴 계정은 앞에 ! 가 붙음. 떼고 확인
    while [[ $value == '!'* || $value == '*'* ]]; do value=${value:1}; done
    case "$value" in
        ''|LK|NP|x)      echo 'none|저장된 비밀번호 없음' ;;
        '$5$'?*)         echo 'pass|SHA-256' ;;
        '$6$'?*)         echo 'pass|SHA-512' ;;
        '$y$'?*)         echo 'pass|yescrypt' ;;
        '$1$'?*)         echo 'fail|MD5' ;;
        '$apr1$'?*)      echo 'fail|MD5(apr1)' ;;
        '$sha1'?*)       echo 'fail|SHA-1' ;;
        '$2'[abxy]'$'?*) echo 'manual|Blowfish' ;;
        '$'*)            echo 'manual|기타 방식' ;;
        *)
            if [[ $value =~ ^[./0-9A-Za-z]{13}([./0-9A-Za-z]{11})*$ ]]; then echo 'fail|DES(옛날 방식)'
            else echo 'fail|암호화되지 않았거나 알 수 없는 값'; fi ;;
    esac
}

# 점검 1: 지금 저장되어 있는 암호문
check_hashes() {
    local file user hash rest result name locked found=0
    for file in "$ETC/shadow" "$ETC/passwd"; do
        if [[ ! -r $file ]]; then
            cce_record "${file##*/}.file" "$file" '읽기 가능' '파일 없음 또는 읽을 수 없음' manual
            continue
        fi
        while IFS=: read -r user hash rest || [[ -n $user ]]; do
            case "$user" in ''|\#*|+*|-*) continue ;; esac
            IFS='|' read -r result name <<< "$(hash_type "$hash")"
            [[ $result != none ]] || continue
            found=$((found + 1))
            # 잠긴 계정의 약한 암호문은 지금 로그인할 수 없으니 사람이 판단.
            locked=
            if [[ $hash == '!'* || $hash == '*'* ]]; then
                locked=' (잠긴 계정)'
                [[ $result != fail ]] || result=manual
            fi
            cce_record "${file##*/}.$user" "$file" "$GOOD" "$name$locked" "$result"
        done < "$file"
    done
    (( found )) || cce_record shadow.hashes "$ETC/shadow" "$GOOD" '비밀번호가 저장된 계정 없음' pass
}

# 점검 2: 새 비밀번호에 쓸 기본 방식 (login.defs)
check_login_defs() {
    local src=$ETC/login.defs value result=fail
    if [[ ! -r $src ]]; then
        cce_record login_defs.ENCRYPT_METHOD "$src" '읽기 가능' '파일 없음 또는 읽을 수 없음' manual
        return
    fi
    value=$(awk '{ sub(/#.*/, "") } $1 == "ENCRYPT_METHOD" { v = $2 } END { print v }' "$src")
    case "$value" in SHA256|SHA512|YESCRYPT) result=pass ;; esac
    cce_record login_defs.ENCRYPT_METHOD "$src" 'SHA256, SHA512 또는 YESCRYPT' "${value:-설정 없음}" "$result"
}

# 점검 3: 비밀번호를 바꿀 때 거치는 PAM 설정
check_pam() {
    local name file method found=0
    # Rocky: system-auth, password-auth / Ubuntu: common-password
    for name in system-auth password-auth common-password; do
        file=$ETC/pam.d/$name
        [[ -f $file ]] || continue
        found=1
        # password 줄의 pam_unix.so 에 적힌 방식을 찾음. 여러 줄이면 모두 알려줌.
        while IFS= read -r method; do
            case "$method" in
                sha256|sha512|yescrypt)
                    cce_record "$name.pam_unix" "$file" 'sha256, sha512 또는 yescrypt' "$method" pass ;;
                md5|bigcrypt)
                    cce_record "$name.pam_unix" "$file" 'sha256, sha512 또는 yescrypt' "$method" fail ;;
                none)
                    cce_record "$name.pam_unix" "$file" 'sha256, sha512 또는 yescrypt' '방식 지정 없음 (실제 적용 값 확인)' manual ;;
                missing)
                    cce_record "$name.pam_unix" "$file" 'pam_unix.so password 줄' '줄 없음' manual ;;
                *)
                    cce_record "$name.pam_unix" "$file" 'sha256, sha512 또는 yescrypt' "$method" manual ;;
            esac
        done < <(awk '{ sub(/#.*/, "") }
            ($1 == "password" || $1 == "-password") {
                m = ""; unix = 0
                for (i = 2; i <= NF; i++) {
                    if ($i ~ /(^|\/)pam_unix\.so$/) { unix = 1; continue }
                    if (unix && $i ~ /^(md5|bigcrypt|sha256|sha512|blowfish|gost_yescrypt|yescrypt)$/) m = $i
                }
                if (unix) { print (m == "" ? "none" : m); n++ }
            }
            END { if (!n) print "missing" }' "$file")
    done
    (( found )) || cce_record pam.password_stack "$ETC/pam.d" 'system-auth 또는 common-password' '파일 없음' manual
}

cce_check() {
    cce_root || return
    check_hashes
    check_login_defs
    check_pam
}

cce_run_check "$@"