#!/usr/bin/env bash
# /check/U-10.sh
# U-10 동일한 UID 금지
#
# UID 는 계정의 "학번" 같은 번호. 두 계정이 같은 번호를 쓰면
#               누가 한 일인지 구분할 수 없음. 겹치는 번호가 있는지 확인.
# [취약] /etc/passwd 에 같은 UID 를 가진 계정이 둘 이상
# [실행] sudo bash check/U-10.sh      (확인만 하고 아무것도 바꾸지 않음)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_title='동일한 UID 금지'
ETC=${ETC_DIR:-/etc}

cce_check() {
    cce_root || return
    local src=$ETC/passwd duplicated invalid
    if [[ ! -r $src || ! -s $src ]]; then
        cce_record passwd.accounts "$src" '계정 명단 읽기' '파일이 없거나 비어 있음' manual
        return
    fi
    # 번호별로 계정을 모은 뒤, 두 명 이상인 번호만 출력
    duplicated=$(awk -F: '$1 == "" || $1 ~ /^[+#-]/ || $3 !~ /^[0-9]+$/ { next }
        { id=$3+0; n[id]++; who[id]=who[id] (who[id]=="" ? "" : ",") $1; if (n[id]==2) order[++c]=id }
        END { for (i=1;i<=c;i++) printf "%sUID %d: %s", (i>1 ? " / " : ""), order[i], who[order[i]] }' "$src")
    # 번호가 이상하거나 외부(NIS) 항목인 줄
    invalid=$(awk -F: '$1 ~ /^[+-]/ || ($0 !~ /^[[:space:]]*(#|$)/ && $3 !~ /^[0-9]+$/) { print $1 }' "$src" | paste -s -d ',' -)

    [[ -z $duplicated ]] || cce_record passwd.duplicate_uid "$src" 'UID 중복 없음' "$duplicated" fail
    [[ -z $invalid ]] || cce_record passwd.invalid_entry "$src" '숫자 UID 의 로컬 계정' "NIS 항목 또는 UID 형식 오류: $invalid" manual
    [[ -n $duplicated$invalid ]] || cce_record passwd.unique_uid "$src" 'UID 중복 없음' '중복 없음' pass
}

cce_run_check "$@"
