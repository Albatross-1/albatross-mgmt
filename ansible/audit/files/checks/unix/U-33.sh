#!/usr/bin/env bash
# /check/U-33.sh
# U-33 숨겨진 파일 및 디렉토리 검색 및 제거
#
# 점으로 시작하는 파일과 디렉터리를 찾아 목록을 확인해요.
# [양호] 점검 범위에 불필요하거나 의심스러운 숨김 항목이 없음
# [기준] 2026 KISA 상세가이드 67쪽
# [실행] sudo bash check/U-33.sh [검색할 절대 경로]
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_title='숨겨진 파일 및 디렉토리 검색 및 제거'
cce_usage='사용법: bash check/U-33.sh [검색할 절대 경로]'

cce_check() {
    local root=${1:-/} listing path count=0 scan_failed=false
    if (( $# > 1 )) || [[ $root != /* || ! -d $root || -L $root ]]; then
        cce_manual hidden.scope arguments '실제 디렉터리의 절대 경로 하나를 지정하세요.' invalid_arguments
        return
    fi
    listing=$(mktemp) || {
        cce_manual hidden.scan "$root" '검색 결과를 저장할 임시 파일을 만들 수 없습니다.'
        return
    }

    # 커널 가상 경로를 제외하고 정상 설정 파일도 검토 후보로만 기록해요.
    if ! cce_cmd find "${root%/}/" -mindepth 1 \
        \( -path /proc -o -path /sys -o -path /dev -o -path /run \) -prune -o \
        \( -type f -o -type d \) -name '.*' -print0 >"$listing"; then
        scan_failed=true
    fi
    while IFS= read -r -d '' path; do
        ((count += 1))
        if (( count <= 10 )); then
            cce_manual hidden.candidate "$path" '이 항목이 필요한지 확인하세요.'
        fi
    done <"$listing"
    rm -f -- "$listing"

    if [[ $scan_failed == true ]]; then
        cce_manual hidden.scan "$root" "검색을 완료하지 못했습니다. 발견한 후보 ${count}개."
    elif (( count )); then
        cce_manual hidden.summary "$root" "숨김 파일·디렉터리 후보 ${count}개, 최대 10개 표시."
    else
        cce_record hidden.scan "$root" '의심스러운 숨김 항목 없음' '숨김 파일·디렉터리 없음' pass
    fi
}

cce_run_check "$@"
