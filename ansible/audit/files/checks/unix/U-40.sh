#!/usr/bin/env bash
# KISA U-40 NFS 접근 통제
set -uo pipefail

# BEGIN CCE LIBS: result linux net modes

# result
cce_facts=()

# 판정은 보고서와 개별 근거에서 모두 pass 또는 fail로 기록한다.
cce_set_result() {
    case "${1,,}" in
        pass|met) printf -v "$2" '%s' pass ;;
        *) printf -v "$2" '%s' fail ;;
    esac
}

cce_json_quote() {
    local LC_ALL=C value=$1 prefix byte escape control=$'[\x01-\x1f]'
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    # 남아 있는 제어 문자를 찾아 같은 바이트를 한 번에 이스케이프한다.
    while [[ $value == *$control* ]]; do
        prefix=${value%%$control*}
        byte=${value#"$prefix"}
        byte=${byte:0:1}
        printf -v escape '\\u%04x' "'$byte"
        value=${value//"$byte"/"$escape"}
    done
    printf -v "$2" '"%s"' "$value"
}

# 근거 이름, 조회한 곳, 기준, 실제 확인한 값, 판정 순서로 받는다.
cce_fact() {
    (( $# == 5 )) || return 2
    local key source expected observed result fact
    cce_json_quote "$1" key
    cce_json_quote "$2" source
    cce_json_quote "$3" expected
    cce_json_quote "$4" observed
    cce_set_result "$5" result
    printf -v fact '{"key":%s,"source":%s,"expected":%s,"observed":%s,"result":"%s"}' \
        "$key" "$source" "$expected" "$observed" "$result"
    cce_facts+=("$fact")
}

cce_finish() {
    local code=${0##*/} title status reason summary IFS=,
    code=${code%.sh}
    cce_json_quote "${cce_title:-$code}" title
    cce_json_quote "$code" code
    cce_set_result "$1" status
    cce_json_quote "$2" reason
    cce_json_quote "$3" summary
    printf '{"schema_version":1,"code":%s,"scope":"Linux","title":%s,"status":"%s","reason_code":%s,"evidence":%s,"evidence_items":[%s]}\n' \
        "$code" "$title" "$status" "$reason" "$summary" "${cce_facts[*]}"
}

# linux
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

# net
# ss로 로컬 TCP·UDP 리스너를 보고 systemctl로 서비스·소켓 유닛을 조회한다.
# boot를 받으면 설치된 유닛의 자동 시작 상태도 수집한다.
cce_network() {
    # 프로세스 정보까지 읽을 수 있도록 root 권한을 확인한다.
    cce_root || return 1
    # 리스너와 유닛 목록을 저장할 변수를 준비한다.
    local sockets active boot=
    # 리스닝 포트, 주소, 소유 프로세스가 담긴 ss 출력을 읽는다.
    if ! sockets=$(cce_cmd ss -H -lnutp); then
        # 리스너 정보를 읽지 못한 사유를 보고서에 기록한다.
        cce_manual service.listeners ss '로컬 리스너를 조회하지 못했습니다.' command_failed
        # 리스너가 없는 상황과 조회 자체가 실패한 상황을 구분한다.
        return 1
    fi
    # systemd가 관리하는 서비스와 소켓의 현재 상태를 조회한다.
    if ! active=$(cce_cmd systemctl list-units --type=service,socket --all --plain --no-legend --no-pager --full); then
        # 유닛 목록을 읽지 못한 사유를 보고서에 기록한다.
        cce_manual service.active systemctl '활성 유닛을 조회하지 못했습니다.' command_failed
        # 현재 상태를 모르면 서비스 판정을 중단한다.
        return 1
    fi
    # 호출자가 boot 상태 수집을 요청했을 때만 설치 상태를 조회한다.
    if [[ ${1-} == boot ]] &&
        # 설치된 서비스·소켓 유닛과 활성화 상태를 읽는다.
        ! boot=$(cce_cmd systemctl list-unit-files --type=service,socket --no-legend --no-pager --full); then
        # 유닛 설치 상태를 읽지 못한 사유를 보고서에 기록한다.
        cce_manual service.enabled systemctl '설치된 유닛을 조회하지 못했습니다.' command_failed
        # 요청한 자동 시작 상태를 확보하지 못하면 실패한다.
        return 1
    fi
    # 서비스별 점검에서 사용할 리스너 원문을 보관한다.
    network_sockets=$sockets
    # 현재 systemd 유닛 상태를 서비스 검색에 넘긴다.
    network_active=$active
    # 설치된 유닛의 상태를 저장한다. boot 요청이 없으면 빈 값이다.
    network_boot=$boot
}

# ss 출력 한 줄에서 프로토콜, 로컬 주소와 포트, 소유 프로세스를 추출한다.
cce_socket() {
    # 읽은 필드 중 판정에 직접 쓰지 않는 값은 지역 변수에 받는다.
    local socket_state rx tx local_address peer
    # 고정 필드를 분리하고 마지막 변수에 프로세스 목록 전체를 담는다.
    read -r socket_protocol socket_state rx tx local_address peer socket_processes <<< "$1"
    # 로컬 주소에 포트를 구분하는 콜론이 있는지 검사한다.
    if [[ $local_address != *:* ]]; then
        # 주소와 포트를 분리할 수 없으면 실패한다.
        return 1
    fi
    # 마지막 콜론 뒤를 포트로 저장한다.
    socket_port=${local_address##*:}
    # 마지막 콜론 앞을 로컬 주소로 저장한다.
    socket_address=${local_address%:*}
    # 대괄호로 감싼 주소의 시작 괄호를 벗긴다.
    socket_address=${socket_address#\[}
    # 주소 끝의 닫는 대괄호도 벗긴다.
    socket_address=${socket_address%\]}
    # 포트가 숫자로만 구성됐으면 파싱에 성공한다.
    [[ $socket_port =~ ^[0-9]+$ ]]
}

# 수집해 둔 systemctl 및 ss 출력에서 이름, 프로토콜, 포트에 맞는 서비스와 리스너를 고른다.
cce_service() {
    # 서비스 선택 패턴과 유닛·리스너의 필드를 담을 변수를 선언한다.
    local names=$1 protocols=$2 ports=$3 unit load state rest line base
    # 현재 가동 상태가 확인된 유닛 배열을 비운다.
    service_active=()
    # 자동 시작 후보 유닛 배열을 비운다.
    service_enabled=()
    # 관련 리스너 배열을 비운다.
    service_sockets=()
    # 현재 유닛 목록에서 유닛 이름과 상태를 줄 단위로 읽는다.
    while read -r unit load state rest; do
        # 서비스 또는 소켓 확장자를 제거한다.
        base=${unit%.*}
        # 이름이 맞고 inactive·failed 상태가 아닌 유닛을 추가한다.
        [[ ${base%%@*} =~ ^($names)$ && $state != inactive && $state != failed ]] && service_active+=("$unit")
    # 앞서 수집한 현재 유닛 목록을 입력으로 사용한다.
    done <<< "$network_active"
    # 설치된 유닛의 이름과 활성화 상태를 읽는다.
    while read -r unit state rest; do
        # 자동 시작 후보의 이름도 확장자 없이 비교한다.
        base=${unit%.*}
        # 이름이 맞는 유닛 중 비활성화·마스킹 등 제외 상태를 건너뛴다.
        if [[ ${base%%@*} =~ ^($names)$ && ! $state =~ ^(disabled|masked|masked-runtime|static|alias|indirect)$ ]]; then
            # 남은 유닛을 자동 시작 후보로 기록한다.
            service_enabled+=("$unit")
        fi
    # 앞서 수집한 유닛 설치 목록을 입력으로 사용한다.
    done <<< "$network_boot"
    # 수집한 리스너를 한 줄씩 판정한다.
    while IFS= read -r line; do
        # 출력에 빈 줄이 있으면 건너뛴다.
        [[ -n $line ]] || continue
        # 리스너 한 줄을 프로토콜, 주소, 포트, 프로세스로 나눈다.
        if ! cce_socket "$line"; then
            # 예상과 다른 ss 출력 형식은 수동 확인 사유로 남긴다.
            cce_manual service.listeners ss '리스너 출력 형식을 해석할 수 없습니다.'
            # 파싱 오류가 있으면 서비스 분류를 중단한다.
            return 1
        fi
        # 프로토콜이 맞고 포트나 데몬 이름 중 하나가 일치하는지 확인한다.
        if [[ $socket_protocol =~ ^($protocols)$ && ( $socket_port =~ ^($ports)$ || $socket_processes =~ \"($names)\",pid= ) ]]; then
            # 조건을 충족하는 리스너의 원문을 저장한다.
            service_sockets+=("$line")
        fi
    # 앞서 수집한 ss 결과를 입력으로 사용한다.
    done <<< "$network_sockets"
}

# ss의 프로세스 필드에서 요청한 이름에 해당하는 프로세스명과 PID를 뽑는다.
cce_socket_pids() {
    # 프로세스명과 PID를 캡처할 패턴을 만들고 검색할 필드를 가져온다.
    local names=$1 match='[(]"([^"]+)",pid=([0-9]+),' entry=$socket_processes
    # 한 번 일치한 원문과 캡처 값을 받을 변수를 선언한다.
    local process pid prefix
    # 이번 결과를 담을 프로세스 배열을 초기화한다.
    cce_pids=()
    # 남은 문자열에서 다음 프로세스 항목을 찾는다.
    while [[ $entry =~ $match ]]; do
        # 검색 문자열에서 제거할 일치 항목 전체를 저장한다.
        prefix=${BASH_REMATCH[0]}
        # 첫 번째 캡처에서 프로세스 이름을 꺼낸다.
        process=${BASH_REMATCH[1]}
        # 두 번째 캡처에서 PID를 꺼낸다.
        pid=${BASH_REMATCH[2]}
        # 요청한 이름과 일치하면 이름:PID 형태로 추가한다.
        [[ $process =~ ^($names)$ ]] && cce_pids+=("$process:$pid")
        # 처리한 항목까지 잘라 다음 프로세스를 검색한다.
        entry=${entry#*"$prefix"}
    done
}

# 이미 수집한 가동 유닛, 자동 시작 유닛, 리스너 중 하나라도 있는지 확인한다.
cce_service_present() {
    # 세 배열의 항목 수를 합산해 서비스 사용 흔적이 있는지 판단한다.
    (( ${#service_active[@]} + ${#service_enabled[@]} + ${#service_sockets[@]} > 0 ))
}

# modes
# 호출자가 전달한 파일 소유자 UID와 권한을 기대 UID 및 허용 마스크와 대조한다.
# 기대 UID를 생략하면 root의 UID 0을 사용한다.
cce_mode_ok() {
    # 실제 UID, 권한, 마스크와 선택적인 기대 UID를 받는다.
    (( $# == 3 || $# == 4 )) || return 1
    # 소유자가 일치하고 권한과 마스크가 모두 유효한 8진수인지 확인한다.
    [[ $1 =~ ^[0-9]+$ && $1 == "${4-0}" && $2 =~ ^[0-7]{1,4}$ && $3 =~ ^[0-7]{1,4}$ ]] || return 1
    # 허용 마스크에 없는 권한 비트가 하나라도 켜져 있으면 실패한다.
    (( (8#$2 & ~8#$3) == 0 ))
}

# GNU stat으로 지정 경로의 숫자 UID, GID, 8진수 권한을 한 줄로 출력한다.
# 기본값은 심볼릭 링크 자체이며 follow를 지정하면 링크의 대상을 조회한다.
cce_file_stat() {
    # 경로 하나와 선택적인 링크 조회 방식을 받는다.
    (( $# == 1 || $# == 2 )) && [[ -n $1 ]] || return 2
    # 링크를 따라갈지에 따라 stat에 전달할 옵션을 구성한다.
    local -a options=()
    # 지정된 두 가지 조회 방식만 허용한다.
    case ${2-nofollow} in
        # GNU stat의 기본 동작은 최종 링크 자체를 조회한다.
        nofollow) ;;
        # 최종 링크가 가리키는 대상의 속성을 조회한다.
        follow) options+=(-L) ;;
        # 해석할 수 없는 링크 모드를 사용 오류로 반환한다.
        *) return 2 ;;
    esac
    # 파일 이름은 출력하지 않고 속성 필드만 공백으로 구분한다.
    cce_cmd stat "${options[@]}" -c '%u %g %a' -- "$1" || return 1
}

# END CCE LIBS

readonly cce_title='NFS 접근 통제'

cce_check() {
    cce_network boot && cce_service 'nfs-server|nfs-kernel-server|nfsd|nfs' 'tcp|udp' '2049' || return

    local exports=/etc/exports line rest target host fail_msg=() uid gid mode
    local -a active_rules=()

    if [[ -e $exports ]]; then
        if ! read -r uid gid mode < <(cce_file_stat "$exports" follow); then
            cce_manual nfs.exports_stat "$exports" '/etc/exports 권한을 확인하지 못했습니다.'
            return
        fi
        while IFS= read -r line; do
            line=${line#"${line%%[![:space:]]*}"}
            [[ -n $line && $line != \#* ]] || continue
            active_rules+=("$line")
        done < "$exports"
    fi

    if ! cce_service_present && (( ${#active_rules[@]} == 0 )); then
        cce_record nfs.access 'systemctl, ss, /etc/exports' 'NFS 미사용 또는 접근 제한' 'NFS 비활성 및 공유 설정 없음' pass
        return
    fi

    if [[ -e $exports ]]; then
        if cce_mode_ok "$uid" "$mode" 0644 0; then
            cce_record nfs.exports_mode "$exports" 'root 소유, 644 이하' "uid=$uid mode=$mode" pass
        else
            cce_record nfs.exports_mode "$exports" 'root 소유, 644 이하' "uid=$uid mode=$mode" fail
        fi
    fi

    for line in "${active_rules[@]}"; do
        read -r _ rest <<< "$line"
        for target in $rest; do
            host=${target%%(*}
            if [[ $host == '*' ]]; then
                fail_msg+=("전체 호스트(*) 허용: $line")
            fi
            if [[ $target == *no_root_squash* ]]; then
                fail_msg+=("no_root_squash 설정: $line")
            fi
        done
    done

    if (( ${#fail_msg[@]} > 0 )); then
        cce_record nfs.exports_rules "$exports" '허용 호스트 제한 및 root_squash 적용' "${fail_msg[*]}" fail
    else
        cce_record nfs.exports_rules "$exports" '허용 호스트 제한 및 root_squash 적용' "공유 규칙 ${#active_rules[@]}건 제한 확인" pass
    fi
}

cce_run_check "$@"
