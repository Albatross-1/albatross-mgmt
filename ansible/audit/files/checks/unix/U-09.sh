#!/usr/bin/env bash
# /check/U-09.sh
# U-09 계정이 존재하지 않는 GID 금지
#
# 사람이 한 명도 없는 "빈 모임(그룹)"이 남아 있는지 찾기.
# [취약] check/U-09.conf 에 "remove 그룹이름" 으로 적은 그룹이 남아 있음
# [직접 확인] 일반 그룹 번호(GID_MIN 이상)인데 계정이 없는 그룹, 그룹이 없는 번호를 쓰는 계정
#             (앞으로 쓸 그룹이면 U-09.conf 에 "allow 그룹이름")
# [실행] sudo bash check/U-09.sh      (확인만 하고 아무것도 바꾸지 않아요)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux accounts config || exit 2

cce_title='계정 없는 그룹 제거'
ETC=${ETC_DIR:-/etc}
CONF=${U09_CONF:-"$(dirname -- "${BASH_SOURCE[0]}")/U-09.conf"}

add() { printf -v "$1" '%s' "${!1:+${!1},}$2"; }
in_list() { grep -Fxq -- "$1" <<< "$2"; }

# 그룹마다 "이름 번호 used(사람 있음)/empty(비어 있음)" 를 출력
group_usage() {
    awk -F: 'FNR==NR { if ($1 !~ /^[+#-]/) { user[$1]=1; primary[$4]=1 }; next }
        $1 == "" || $1 ~ /^[+#-]/ { next }
        { kind="empty"
          if ($3 in primary) kind="used"
          n=split($4, m, ","); for (i=1;i<=n;i++) if (m[i] in user) kind="used"
          print $1, $3, kind }' "$ETC/passwd" "$ETC/group"
}

cce_check() {
    cce_root || return
    local group_file=$ETC/group passwd_file=$ETC/passwd file min allow remove name gid kind
    local listed= empty= orphan= nis=
    for file in "$group_file" "$passwd_file"; do
        [[ -r $file ]] || { cce_record "file.${file##*/}" "$file" '읽기 가능' '파일 없음 또는 읽을 수 없음' manual; return; }
    done
    min=$(cce_login_defs_number "$ETC/login.defs" GID_MIN 1000)
    allow=$(cce_config_word_values "$CONF" allow)
    remove=$(cce_config_word_values "$CONF" remove)

    while read -r name gid kind; do
        if in_list "$name" "$remove"; then add listed "$name($gid)"; continue; fi
        [[ $kind == empty ]] || continue
        case "$gid" in 60001|60002|65534|65535|4294967294) continue ;; esac   # 특수 번호는 제외
        [[ $gid =~ ^[0-9]+$ ]] && (( gid >= min )) || continue                # 시스템 그룹은 제외
        in_list "$name" "$allow" || add empty "$name($gid)"
    done < <(group_usage)

    # 계정이 쓰는 그룹 번호인데 그룹 자체가 없는 경우
    orphan=$(awk -F: 'FNR==NR { g[$3]=1; next } $1 !~ /^[+#-]/ && NF >= 7 && !($4 in g) { print $1 "(" $4 ")" }' \
        "$group_file" "$passwd_file" | paste -s -d ',' -)

    [[ -z $listed ]] || cce_record group.remove_listed "$CONF" '삭제 지정 그룹 없음' "남아 있는 삭제 지정 그룹: $listed" fail
    [[ -z $empty ]] || cce_record group.empty "$group_file" '계정 없는 일반 그룹 없음' "계정 없는 그룹: $empty" manual
    [[ -z $orphan ]] || cce_record group.missing_gid "$passwd_file" '모든 기본 GID 의 그룹 있음' "그룹이 없는 GID 를 쓰는 계정: $orphan" manual
    if grep -q '^[+-]' "$group_file"; then nis=1; cce_record group.nis "$group_file" '로컬 그룹' '외부(NIS) 항목 있음' manual; fi
    [[ -n $listed$empty$orphan$nis ]] ||
        cce_record group.review "$group_file (GID >= $min)" '불필요한 그룹 없음' '계정 없는 일반 그룹 없음' pass
}

cce_run_check "$@"
