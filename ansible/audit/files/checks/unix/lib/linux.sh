# 관리용 명령을 검색할 수 있도록 PATH에 시스템 실행 경로를 추가한다.
export PATH="$PATH:/usr/sbin:/sbin"

# 명시적으로 기준을 어긴 근거가 있는지 추적한다.
cce_failed=false
# 수동 확인이 필요할 때 최초 사유 코드를 저장한다.
cce_review_reason=

# 호출자가 수집한 항목의 판정을 집계하고 공통 보고서 근거에 추가한다.
cce_record() {
    # 다섯 번째 인수의 판정에 따라 집계 상태를 반영한다.
    case "$5" in
        # 기준 미충족 근거가 있음을 기록한다.
        fail) cce_failed=true ;;
        # 수동 확인 사유가 비어 있으면 기본 사유를 지정한다.
        manual) cce_review_reason=${cce_review_reason:-manual_review_required} ;;
    esac
    # 인수 전체를 근거 기록 함수로 넘긴다.
    cce_fact "$@"
}

# 확인할 수 없는 항목의 위치와 설명을 보고서에 기록하고 수동 확인 사유를 남긴다.
cce_manual() {
    # 기존 사유를 유지하고 처음 두는 사유는 인수나 기본값을 사용한다.
    cce_review_reason=${cce_review_reason:-${4:-manual_review_required}}
    # 받은 점검 키, 출처, 설명으로 근거 항목을 등록한다.
    cce_fact "$1" "$2" '점검 근거 확인' "$3" fail
}

# Bash의 유효 사용자 ID에서 현재 점검이 root 권한으로 실행되는지 확인한다.
cce_root() {
    # 유효 사용자 ID가 0인지 비교한다.
    if (( EUID != 0 )); then
        # root 권한이 없으면 실행 권한을 수동 확인 사유로 남긴다.
        cce_manual privilege.root EUID 'root 권한으로 실행해야 합니다.' permission_required
        # 호출한 점검이 권한이 필요한 조회를 이어가지 않도록 실패를 반환한다.
        return 1
    fi
}

# 넘겨받은 시스템 조회 명령을 8초 제한으로 실행하고 표준 출력을 돌려준다.
cce_cmd() {
    # 명령 출력의 언어와 색상을 고정하고 입력 대기 및 표준 오류 노출을 막는다.
    LC_ALL=C SYSTEMD_COLORS=0 timeout --foreground 8 "$@" </dev/null 2>/dev/null
}

# 지정한 경로가 읽을 수 있는 일반 파일을 가리키는지 확인한다.
cce_check_file() {
    # 일반 파일 여부와 현재 프로세스의 읽기 권한을 함께 검사한다.
    [[ -f "$1" && -r "$1" ]]
}

# 명시한 설정 파일을 우선 선택하거나 기본 후보를 확인한다.
# 기본 후보가 여러 개면 심볼릭 링크를 해석한 실제 대상이 같은지 확인한다.
cce_config_path() {
    # 명시 경로와 후보, 실제 경로, 선택 결과를 저장할 변수를 준비한다.
    local explicit=$1 candidate resolved selected= target=
    # 명시 경로를 인수 목록에서 빼면 기본 경로 후보만 남는다.
    shift
    # 명령줄에서 설정 경로를 지정했는지 확인한다.
    if [[ -n $explicit ]]; then
        # 절대 경로이면서 읽을 수 있는 설정 파일인지 검사한다.
        [[ $explicit == /* ]] && cce_check_file "$explicit" || return 1
        # 검증한 명시 경로를 출력한다.
        printf '%s\n' "$explicit"
        # 명시 경로를 선택했으므로 기본 후보는 조회하지 않는다.
        return
    fi
    # 기본 설정 경로 후보를 전달받은 순서대로 확인한다.
    for candidate in "$@"; do
        # 파일도 심볼릭 링크도 없는 후보는 건너뛴다.
        [[ -e $candidate || -L $candidate ]] || continue
        # 읽을 수 있는 파일인지 확인하고 링크가 가리키는 실제 경로를 구한다.
        cce_check_file "$candidate" && resolved=$(readlink -f -- "$candidate") || return 1
        # 이미 찾은 대상과 새 후보의 실제 대상이 다르면 선택에 실패한다.
        [[ -z $target || $target == "$resolved" ]] || return 1
        # 다음 후보와 대조할 실제 경로를 저장한다.
        target=$resolved
        # 출력할 후보 경로를 기억한다.
        selected=$candidate
    done
    # 읽을 수 있는 설정 파일이 하나도 없으면 실패한다.
    [[ -n $selected ]] || return 1
    # 선택된 설정 파일의 경로를 출력한다.
    printf '%s\n' "$selected"
}

# 실행 인수와 운영체제를 확인하고 각 항목의 점검을 호출한다.
# 수집한 근거를 보고서로 출력하고 판정에 맞는 종료 코드를 반환한다.
cce_run_check() {
    # 도움말 인수는 시스템 점검 전에 처리한다.
    if [[ ${1-} == --help || ${1-} == -h ]]; then
        # 스크립트 이름, 지원 인수, 항목 제목을 출력한다.
        printf '사용법: %s%s\n%s\n' "${0##*/}" "${cce_usage:+ $cce_usage}" "$cce_title"
        # 도움말을 출력했으므로 성공 코드로 종료한다.
        exit 0
    fi
    # uname으로 현재 운영체제가 Linux인지 확인한다.
    if [[ $(uname -s) != Linux ]]; then
        # 지원하지 않는 운영체제면 해당 사유를 보고서에 기록한다.
        cce_manual check OS 'Linux 환경이 필요합니다.' unsupported_os
    # 별도 인수를 받지 않는 항목에 인수가 전달됐는지 검사한다.
    elif (( $# )) && [[ -z ${cce_usage-} ]]; then
        # 지원하지 않는 인수가 있으면 보고서에 사유를 남긴다.
        cce_manual check arguments '지원하지 않는 인수입니다.' invalid_arguments
    # 운영체제와 인수 검사에 통과하면 실제 점검으로 넘어간다.
    else
        # 각 스크립트에 선언된 점검 함수에 원래 인수를 전달한다.
        cce_check "$@"
    fi
    # 명시적인 기준 미충족 근거를 먼저 확인한다.
    if [[ $cce_failed == true ]]; then
        # 미충족 결과와 사유를 보고서로 출력한다.
        cce_finish fail criteria_not_met "$cce_title 점검 기준 미충족"
        # 기준 미충족을 종료 코드 1로 알린다.
        exit 1
    fi
    # 수동 확인 사유가 있거나 점검 근거가 없는지 확인한다.
    if [[ -n $cce_review_reason || ${#cce_facts[@]} == 0 ]]; then
        # 판정 근거가 부족한 상태와 사유를 보고서에 담는다.
        cce_finish fail "${cce_review_reason:-manual_review_required}" "$cce_title 판정에 필요한 근거를 확인하지 못했습니다."
        # 수동 확인 또는 실행 오류를 종료 코드 2로 알린다.
        exit 2
    fi
    # 미충족과 수동 확인 사유가 없으면 기준 충족 보고서를 출력한다.
    cce_finish pass criteria_met "$cce_title 점검 기준 충족"
    # 기준 충족을 종료 코드 0으로 알린다.
    exit 0
}
