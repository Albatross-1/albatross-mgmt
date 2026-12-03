#!/usr/bin/env bash
# KISA U-64 주기적 보안 패치 및 벤더 권고사항 적용
set -uo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux config || exit 2

readonly cce_title='주기적 보안 패치 및 벤더 권고사항 적용'

readonly cce_usage='[--policy FILE]'

# os-release에서 현재 배포판 ID와 버전을 추출한다.
read_os_release() {
    local row key value
    os_path=/etc/os-release
    [[ -e $os_path || -L $os_path ]] || os_path=/usr/lib/os-release
    cce_check_file "$os_path" || return 1
    os_id= os_version=
    while IFS= read -r row || [[ -n $row ]]; do
        key=${row%%=*}
        case $key in ID|VERSION_ID) ;; *) continue ;; esac
        cce_words "${row#*=}" && (( ${#cce_tokens[@]} == 1 )) || return 1
        value=${cce_tokens[0]}
        if [[ $key == ID ]]; then os_id=$value; else os_version=$value; fi
    done < "$os_path"
    [[ -n $os_id && -n $os_version ]]
}

# --policy로 받은 JSON에서 승인 기록 한 건과 필수 값의 형식을 확인한다.
read_patch_policy() {
    cce_check_file "$1" || return 1
    jq -ers '
        if length == 1 then .[0] else error("policy") end |
        if type == "object"
            and ([.os_id, .os_version, .kernel_release, .policy_reference, .supported_until, .last_review]
                 | all(type == "string" and test("\\S") and (contains("\u001f") or contains("\u0000") | not)))
            and (.supported_until | test("^[0-9]{4}-[0-9]{2}-[0-9]{2}$"))
            and (.last_review | test("^[0-9]{4}-[0-9]{2}-[0-9]{2}$"))
            and (.review_interval_days | type == "number" and . >= 1 and . == floor)
            and (.vendor_advisories_applied | type == "boolean")
        then [.os_id, .os_version, .kernel_release, .supported_until, .last_review,
              .review_interval_days, .vendor_advisories_applied] | join("\u001f")
        else error("policy") end
    ' -- "$1" 2>/dev/null
}

cce_check() {
    local os_path os_id os_version kernel policy= row reference_id reference_version reference_kernel
    local support review interval applied today review_day age result
    case $#:${1-} in
        0:) ;;
        1:--policy=*) policy=${1#*=} ;;
        2:--policy) policy=$2 ;;
        *) cce_manual check arguments '사용법: --policy FILE' invalid_arguments; return ;;
    esac
    if ! read_os_release || ! kernel=$(uname -r); then
        cce_manual patch.os 'os-release, uname -r' '배포판과 커널을 확인하지 못했습니다.'
        return
    fi
    # 정책 파일이 없으면 현재 서버 정보만 기록하고 패치 이력은 수동 확인한다.
    if [[ -z $policy ]]; then
        cce_record patch.os "$os_path" '배포판 ID와 버전 확인' "$os_id $os_version" pass
        cce_record patch.kernel 'uname -r' '실행 중인 커널 확인' "$kernel" pass
        cce_manual patch.policy '--policy' '패치 주기, 지원 종료일과 벤더 권고사항 검토·적용 기록이 필요합니다.' patch_policy_review_required
        return
    fi
    if ! command -v jq >/dev/null 2>&1; then
        cce_manual patch.policy jq '패치 기록 JSON을 읽으려면 jq가 필요합니다.' command_unavailable
        return
    fi
    if ! row=$(read_patch_policy "$policy"); then
        cce_manual patch.policy "$policy" '패치 검토 기록의 필수 값 또는 날짜 형식을 확인하지 못했습니다.' invalid_patch_policy
        return
    fi
    IFS=$'\x1f' read -r reference_id reference_version reference_kernel support review interval applied <<< "$row"
    today=$(date +%F)
    if [[ $(date -ud "$support" +%F 2>/dev/null) != "$support" || $(date -ud "$review" +%F 2>/dev/null) != "$review" ]] ||
        ! review_day=$(date -ud "$review" +%s 2>/dev/null); then
        cce_manual patch.policy "$policy" '지원 종료일 또는 검토일이 유효하지 않습니다.' invalid_patch_policy
        return
    fi
    age=$(( ($(date -ud "$today" +%s) - review_day) / 86400 ))
    # 현재 OS와 커널을 기록과 대조하고 지원 기간, 검토 주기, 권고사항 적용을 따로 판정한다.
    result=fail; [[ "$os_id $os_version" != "$reference_id $reference_version" ]] || result=pass
    cce_record patch.os "$os_path" "$reference_id $reference_version" "$os_id $os_version" "$result"
    result=fail; [[ $kernel != "$reference_kernel" ]] || result=pass
    cce_record patch.kernel 'uname -r' "$reference_kernel" "$kernel" "$result"
    result=pass; [[ $today != "$support" && $today > "$support" ]] && result=fail
    cce_record patch.support "$policy" '벤더 지원 기간 내' "지원 종료일 $support" "$result"
    result=fail
    if awk -v age="$age" -v interval="$interval" 'BEGIN { exit !(age >= 0 && age <= interval) }'; then result=pass; fi
    cce_record patch.interval "$policy" "승인된 주기 ${interval}일 이내 검토" "최근 검토일 $review" "$result"
    if [[ $applied == true ]]; then
        cce_record patch.advisories "$policy" '벤더 보안 권고사항 적용' '적용 기록 확인' pass
    else
        cce_record patch.advisories "$policy" '벤더 보안 권고사항 적용' '미적용 기록' fail
    fi
}

cce_run_check "$@"
