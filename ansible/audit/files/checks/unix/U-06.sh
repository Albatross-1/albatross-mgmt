#!/usr/bin/env bash
# /check/U-06.sh
# U-06 사용자 계정 su 기능 제한
#
# su 는 "다른 계정(특히 대장 root)으로 변신"하는 명령.
#               정해진 모임(그룹)의 사람만 변신할 수 있게 막았는지 확인해요.
# [양호] 아래 둘 중 하나면 돼요.
#        (1) 로그인 규칙(PAM)에 pam_wheel 설정   (2) su 파일을 특정 그룹만 실행(예: 4750)
#        일반 사용자 계정이 하나도 없으면 막을 필요가 없어서 양호
# [실행] sudo bash check/U-06.sh      (확인만 하고 아무것도 바꾸지 않아요)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux accounts modes || exit 2

cce_title='su 기능 제한'
ETC=${ETC_DIR:-/etc}
SU_LIST=${SU_PATHS:-"/usr/bin/su /bin/su"}

# ---------- 결과를 잠깐 모아 두는 상자 ----------
# 두 방식 중 하나만 맞으면 되므로, 끝까지 본 다음에 한꺼번에 기록.
NOTES=()
note() { NOTES+=("$1" "$2" "$3" "$4" "$5"); }   # 이름 출처 기준 확인값 판정

# 계정(passwd)이나 그룹(group) 명단 읽기. 실제 /etc 면 외부 계정까지 포함
db() {
    cat "$ETC/$1" 2>/dev/null
    if [[ $ETC == /etc ]]; then echo; cce_nss_records "$1"; fi
}

# 그룹에 속한 계정 목록. 그룹이 없으면 실패
members() {
    local line gid list x
    line=$(db group | awk -F: -v g="$1" '$1 == g { print; exit }')
    [[ -n $line ]] || return 1
    IFS=: read -r x x gid list <<< "$line"
    { tr ',' '\n' <<< "$list"; db passwd | awk -F: -v g="$gid" '$4 == g { print $1 }'; } |
        awk 'NF && !seen[$0]++' | paste -s -d ',' -
}

# ---------- 점검 1: 일반 사용자 계정이 있는지 ----------
# 결과: USERS = none(없음) / exists(있음) / unknown(모름)
check_users() {
    local src=$ETC/passwd min list
    if [[ ! -r $src ]]; then
        USERS=unknown
        note users.general "$src" '읽기 가능' '파일 없음 또는 읽을 수 없음' manual
        return
    fi
    min=$(cce_login_defs_number "$ETC/login.defs" UID_MIN 1000)   # 일반 계정이 시작되는 번호
    list=$(db passwd | awk -F: -v min="$min" '
        $1 ~ /^[+#-]/ || NF < 7 { next }
        $3 !~ /^[0-9]+$/ || $3+0 < min { next }
        $3 == 60001 || $3 == 60002 || $3 == 65534 || $3 == 65535 || $3 == 4294967294 { next }
        $7 ~ /\/(nologin|false|sync|shutdown|halt)$/ { next }
        !seen[$1]++ { print $1 }' | paste -s -d ',' -)
    if [[ -n $list ]]; then
        USERS=exists
        note users.general "passwd (UID >= $min)" '일반 계정 확인' "일반 계정: $list" pass
    elif grep -q '^[+-]' "$src"; then
        USERS=unknown
        note users.general "$src" '계정 확인 가능' '외부(NIS) 항목이 있어 확인 필요' manual
    else
        USERS=none
        note users.general "passwd (UID >= $min)" '일반 계정 확인' '일반 계정 없음' pass
    fi
}

# ---------- 점검 2: PAM 규칙 ----------
# 파일의 auth 줄을 위에서부터 읽고 "판정|설명|그룹" 한 줄로 알려줌.
parse_pam() {
    awk '
        { sub(/#.*/, "") }
        $1 == "@include" { if ($2 != "su") early = 1; else inc = 1; next }
        $1 != "auth" && $1 != "-auth" { next }
        {
            ctl = $2; i = 3
            if (ctl ~ /^\[/) { while (ctl !~ /\]$/ && i <= NF) ctl = ctl " " $(i++) }
            mod = $i; sub(/.*\//, "", mod)
            if (ctl == "include" || ctl == "substack") {
                if (mod == "su") { inc = 1; if (early) incbad = 1 }
                else if (ctl == "include") early = 1
                next
            }
            if (mod == "pam_wheel.so") {
                group = "wheel"; odd = 0
                for (j = i + 1; j <= NF; j++) {
                    if ($j ~ /^group=/) group = substr($j, 7)
                    if ($j == "deny" || $j == "root_only") odd = 1
                }
                if (ctl == "required" || ctl == "requisite") {
                    if (odd || early) { amb = 1; why = odd ? "deny/root_only 옵션 사용" : "앞선 인증 설정이 제한을 우회할 수 있음"; g = group }
                    else if (!ok) { ok = 1; g = group; line = $0 }
                } else if (ctl ~ /^\[/) { amb = 1; why = "복합 제어값 사용"; g = group }
                next
            }
            if ((ctl == "sufficient" && mod != "pam_rootok.so") || ctl ~ /^\[.*(done|success=[0-9])/) early = 1
        }
        END {
            gsub(/[[:space:]]+/, " ", line)
            if (ok) print "pass|" line "|" g
            else if (amb) print "manual|" why "|" g
            else if (inc && !incbad) print "include|su 설정 포함|"
            else print "fail|제한하는 pam_wheel.so 설정 없음|"
        }' "$1"
}

# 결과: PAM = pass / manual / fail
check_pam() {
    local su=$ETC/pam.d/su sul=$ETC/pam.d/su-l state info group list
    local expected='auth required pam_wheel.so (use_uid 또는 group=)'
    PAM=fail
    if [[ ! -f $su ]]; then note pam.su "$su" "$expected" '파일 없음' fail; return; fi
    if [[ ! -r $su ]]; then PAM=manual; note pam.su "$su" '읽기 가능' '읽을 수 없음' manual; return; fi
    IFS='|' read -r state info group < <(parse_pam "$su")
    [[ $state != include ]] || state=manual
    PAM=$state
    note pam.su "$su" "$expected" "$info" "$state"
    [[ -n $group ]] || return 0

    if list=$(members "$group"); then
        note pam.group "group: $group" '허용 그룹 있음' "구성원: ${list:-없음(root 외 su 불가)}" pass
    else
        [[ $PAM != pass ]] || PAM=manual
        note pam.group "group: $group" '허용 그룹 있음' '그룹 없음' manual
    fi
    # "su -" 명령은 su-l 파일을 쓰므로 거기에도 같은 제한이 걸리는지 확인
    if [[ $PAM == pass && -f $sul ]]; then
        IFS='|' read -r state info group < <(parse_pam "$sul")
        case "$state" in
            pass|include) note pam.su_l "$sul" 'su 설정 포함 또는 자체 제한' "$info" pass ;;
            *) PAM=manual
               note pam.su_l "$sul" 'su 설정 포함 또는 자체 제한' 'su - 에 제한이 적용되는지 확인 필요' manual ;;
        esac
    fi
}

# ---------- 점검 3: su 파일 권한 ----------
# 결과: PERM = pass / manual / fail
check_perm() {
    local path other info uid gid mode group list state text dup
    local expected='특정 그룹만 실행(예: 4750), 다른 사용자 실행 권한 없음'
    local -a done_paths=()
    PERM=
    for path in $SU_LIST; do
        [[ -e $path ]] || continue
        # 같은 파일을 두 번 보지 않기 (/bin 과 /usr/bin 이 같은 곳인 경우)
        dup=0
        for other in "${done_paths[@]}"; do [[ $path -ef $other ]] && dup=1; done
        (( dup == 0 )) || continue
        done_paths+=("$path")

        info=$(cce_file_stat "$path" follow) || { PERM=manual; note su.permission "$path" "$expected" '권한 조회 실패' manual; continue; }
        read -r uid gid mode <<< "$info"               # 주인 번호, 그룹 번호, 권한
        group=$(db group | awk -F: -v g="$gid" '$3 == g { print $1; exit }')
        state=pass text=
        # 허용 틀 7776 은 "그 밖의 사람 실행(1)"만 뺀 값. 틀을 벗어나면 누구나 실행 가능
        if ! cce_mode_ok "$uid" "$mode" 7776 "$uid"; then
            state=fail text='모든 사용자 실행 가능'
        else
            [[ $(ls -ldL "$path") != ??????????+* ]] || { state=manual; text='ACL(추가 권한) 설정 있음'; }
            case "$group" in users|staff|other|nogroup|nobody) state=manual; text='범위가 넓은 그룹' ;; esac
            if [[ -n $group ]] && list=$(members "$group"); then text="${text:+$text, }구성원: ${list:-없음}"
            else state=manual; text="${text:+$text, }그룹 정보 확인 불가"; fi
        fi
        note su.permission "$path" "$expected" "권한 $mode, 그룹=${group:-$gid}, $text" "$state"
        # 하나라도 열려 있으면 fail, 그다음이 manual
        case "$state:$PERM" in
            fail:*) PERM=fail ;;
            manual:|manual:pass) PERM=manual ;;
            pass:) PERM=pass ;;
        esac
    done
    if [[ -z $PERM ]]; then PERM=manual; note su.permission "$SU_LIST" 'su 파일 확인' 'su 파일 없음' manual; fi
}

# ---------- 마지막: 두 방식을 합쳐 판정하고 기록 ----------
cce_check() {
    cce_root || return
    local final method= why i key expected observed result
    check_users
    check_pam
    check_perm

    if [[ $USERS == none ]]; then final=pass why='일반 계정이 없어 제한 불필요'
    elif [[ $PAM == pass || $PERM == pass ]]; then
        final=pass
        [[ $PAM != pass ]] || method='PAM(pam_wheel)'
        [[ $PERM != pass ]] || method="${method:+$method, }su 파일 권한"
        why="$method 방식으로 제한되어 추가 적용 불필요"
    elif [[ $PAM == manual || $PERM == manual || $USERS == unknown ]]; then final=manual
    else final=fail; fi

    for ((i = 0; i < ${#NOTES[@]}; i += 5)); do
        key=${NOTES[i]} expected=${NOTES[i+2]} observed=${NOTES[i+3]} result=${NOTES[i+4]}
        # 전체가 양호면, 안 쓰는 방식의 항목도 양호로 표시 (실제 값은 그대로 남김)
        if [[ $final == pass && $result != pass && $key != users.* ]]; then
            observed="$observed -> $why"
            expected="PAM 또는 파일 권한 중 하나로 제한 (현재 항목 기준: $expected)"
            result=pass
        elif [[ $final == pass && $result != pass ]]; then
            result=pass
        elif [[ $final == manual && $result == fail ]]; then
            result=manual                # 다른 방식을 확인해야 하므로 아직 취약 확정이 아님
        fi
        cce_record "$key" "${NOTES[i+1]}" "$expected" "$observed" "$result"
    done
}

cce_run_check "$@"
