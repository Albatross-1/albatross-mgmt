#!/usr/bin/env bash
# KISA U-66 정책에 따른 시스템 로깅 설정
set -uo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux config || exit 2

readonly cce_title='정책에 따른 시스템 로깅 설정'

readonly cce_usage='[--policy FILE]'
readonly selector_pattern='^([a-zA-Z_0-9*,]+\.([!=]*[a-zA-Z_0-9]+|\*))([;][a-zA-Z_0-9*,]+\.([!=]*[a-zA-Z_0-9]+|\*))*$'

# 설정을 읽기 전에 따옴표 밖의 주석과 빈 줄을 제거한다.
logging_text() {
    cce_check_file "$1" || return 1
    awk '
        {
            quoted=0
            for (i=1; i<=length($0); i++) {
                char=substr($0,i,1)
                if (quoted && char=="\\") { i++; continue }
                if (char=="\"") quoted=!quoted
                if (!quoted && char=="#") break
            }
            line=substr($0,1,i-1)
            sub(/^[[:space:]]+/, "", line); sub(/[[:space:]]+$/, "", line)
            if (length(line)) print line
        }
    ' "$1" 2>/dev/null
}

logging_route() {
    local line=$1 target_pattern='^(-?/[[:alnum:]_./-]+|@{1,2}[^[:space:];]+|\*|:omusrmsg:\*|[[:alnum:]_,-]+)$'
    read -r logging_selector logging_target <<< "$line"
    [[ $logging_selector =~ $selector_pattern ]] || return 1
    logging_selector=${logging_selector,,}
    logging_target=${logging_target%%;*}
    logging_target=${logging_target%"${logging_target##*[![:space:]]}"}
    [[ $logging_target =~ $target_pattern ]] || return 1
    case $logging_target in
        -/*) logging_target=${logging_target#-} ;;
        :omusrmsg:\*) logging_target='*' ;;
    esac
}

# journal persistent는 영구 저널 요구로, 나머지 행은 rsyslog 규칙으로 읽는다.
read_logging_policy() {
    local path=$1 contents line
    contents=$(logging_text "$path") || return 1
    while IFS= read -r line; do
        [[ -n $line ]] || continue
        if [[ $line =~ ^journal[[:space:]]+persistent$ ]]; then
            journal=true
        else
            logging_route "$line" || return 1
            policy_rules["$logging_selector $logging_target"]=1
        fi
    done <<< "$contents"
    [[ $journal == true || ${#policy_rules[@]} -gt 0 ]]
}

logging_include() {
    local line=$1 file mode rest
    local include_pattern='^include[[:space:]]*\((.*)\)$'
    local attribute='^[[:space:]]*(file|mode)[[:space:]]*=[[:space:]]*"([^"\\]*)"'
    [[ $line =~ $include_pattern ]] || return 1
    rest=${BASH_REMATCH[1]}
    file= mode=required
    while [[ $rest == *[![:space:]]* ]]; do
        [[ $rest =~ $attribute ]] || return 1
        case "${BASH_REMATCH[1]}" in
            file) file=${BASH_REMATCH[2]} ;;
            mode) mode=${BASH_REMATCH[2]} ;;
        esac
        rest=${rest#"${BASH_REMATCH[0]}"}
    done
    [[ -n $file ]] && cce_glob "$file" || return 1
    [[ $mode == optional || ${#cce_paths[@]} -gt 0 ]]
}

# Include 파일을 따라가며 정책과 직접 대조할 수 있는 단순 로깅 규칙을 모은다.
read_rsyslog_rules() {
    local path=$1 depth=$2 contents line pending= lower pattern child
    local -a children
    (( depth < 32 )) && contents=$(logging_text "$path") || return 1
    while IFS= read -r line; do
        [[ -n $line ]] || continue
        if [[ -n $pending ]]; then line="$pending $line"; fi
        pending=
        lower=${line,,}
        if [[ $lower =~ ^(include|global|module)[[:space:]]*\( && $line != *\) ]]; then
            pending=$line
            continue
        fi
        case $lower in
            \$includeconfig\ *)
                cce_words "$line" && (( ${#cce_tokens[@]} == 2 )) || return 1
                pattern=${cce_tokens[1]}
                cce_glob "$pattern" || return 1
                if (( ${#cce_paths[@]} == 0 )) && [[ $pattern != *[\*\?\[]* ]]; then return 1; fi
                ;;
            include*)
                logging_include "$line" || return 1
                ;;
            module*|global*)
                [[ $lower =~ ^(global|module)[[:space:]]*\( && ! $lower =~ ruleset[[:space:]]*= ]] || return 1
                continue
                ;;
            \$modload\ *|\$actionfiledefaulttemplate\ *|\$workdirectory\ *|\$fileowner\ *|\$filegroup\ *|\$filecreatemode\ *|\$dircreatemode\ *|\$umask\ *)
                continue
                ;;
            *)
                logging_route "$line" || return 1
                active_rules["$logging_selector $logging_target"]=1
                continue
                ;;
        esac
        children=("${cce_paths[@]}")
        for child in "${children[@]}"; do
            read_rsyslog_rules "$child" "$((depth+1))" || return 1
        done
    done <<< "$contents"
    [[ -z $pending ]]
}

# 디스크에 저장된 저널에서 현재 부팅의 실제 기록을 찾는다.
inspect_journal() {
    local id path entries
    if ! cce_cmd systemctl is-active --quiet systemd-journald.service; then
        cce_manual logging.journal systemd-journald '활성 저널 서비스를 확인하지 못했습니다.'
        return
    fi
    if ! cce_check_file /etc/machine-id || ! read -r id < /etc/machine-id ||
        [[ ! $id =~ ^[a-f0-9]{32}$ ]]; then
        cce_manual logging.journal /etc/machine-id '영구 저널의 시스템 ID를 확인하지 못했습니다.'
        return
    fi
    path=/var/log/journal/$id
    if [[ -d $path ]] &&
        entries=$(cce_cmd journalctl "--directory=$path" --boot -n 1 --output=json --quiet --no-pager) &&
        [[ $entries == \{* ]]; then
        cce_record logging.journal /var/log/journal '현재 부팅의 영구 저널 기록' '기록 확인' pass
    else
        cce_record logging.journal /var/log/journal '현재 부팅의 영구 저널 기록' '기록 미확인' fail
    fi
}

# 실행 중인 rsyslogd의 인자에서 읽을 설정 파일을 찾고 승인 정책과 대조한다.
inspect_rsyslog() {
    local properties pid state field value config elapsed started now rule target metadata size mtime durable=$journal
    local -A active_rules=()
    if ! properties=$(cce_cmd systemctl show rsyslog.service -p ActiveState -p MainPID); then
        cce_manual logging.service systemctl 'rsyslog 실행 상태를 조회하지 못했습니다.'
        return
    fi
    pid= state=
    while IFS== read -r field value; do
        case $field in ActiveState) state=$value ;; MainPID) pid=$value ;; esac
    done <<< "$properties"
    if [[ $state != active || ! $pid =~ ^[1-9][0-9]*$ ]]; then
        cce_record logging.service systemctl 'rsyslog 실행 중' '비활성' fail
        return
    fi
    cce_record logging.service systemctl 'rsyslog 실행 중' '실행 중' pass
    if ! cce_proc_args "$pid" || [[ ${cce_args[0]##*/} != rsyslogd ]] ||
        ! cce_options -f "${cce_args[@]:1}" || (( ${#cce_values[@]} > 1 )) ||
        ! config=$(cce_config_path "${cce_values[0]-}" /etc/rsyslog.conf) ||
        ! read_rsyslog_rules "$config" 0; then
        cce_manual logging.configuration rsyslog '실행 설정의 규칙이나 include를 해석하지 못했습니다.'
        return
    fi
    # 로컬 로그는 데몬이 시작한 뒤에도 갱신된 기록이 있어야 한다.
    elapsed=$(cce_cmd ps -o etimes= -p "$pid")
    elapsed=${elapsed//[[:space:]]/}
    if [[ ! $elapsed =~ ^[0-9]+$ ]] || ! now=$(date +%s); then
        cce_manual logging.service ps 'rsyslog 실행 경과 시간을 확인하지 못했습니다.'
        return
    fi
    started=$((now - 10#$elapsed - 1))
    for rule in "${!policy_rules[@]}"; do
        if [[ ! ${active_rules[$rule]+set} ]]; then
            cce_record logging.rule "$config" "$rule" '정책 규칙 미확인' fail
            continue
        fi
        cce_record logging.rule "$config" "$rule" '정책 규칙과 일치' pass
        target=${rule#* }
        case $target in
            @*) cce_manual logging.delivery "$config" '원격 수집기의 실제 수신 기록을 수동 확인해야 합니다.' ;;
            /dev/*) ;;
            /*)
                durable=true
                metadata=
                if [[ -f $target ]]; then metadata=$(cce_cmd stat -Lc '%s %Y' -- "$target"); fi
                read -r size mtime <<< "$metadata"
                if [[ $size =~ ^[0-9]+$ && $mtime =~ ^-?[0-9]+$ ]] && (( size > 0 && mtime >= started )); then
                    cce_record logging.file "$target" 'rsyslog 시작 이후 기록된 로그 파일' '기록 확인' pass
                else
                    cce_manual logging.file "$target" 'rsyslog 시작 이후 기록을 확인하지 못했습니다.'
                fi
                ;;
        esac
    done
    if [[ $durable == false ]]; then
        cce_manual logging.delivery "$config" '콘솔 또는 원격 수신지의 실제 기록을 수동 확인해야 합니다.'
    fi
}

cce_check() {
    cce_root || return
    local policy= journal=false logging_selector logging_target
    local -A policy_rules=()
    case $#:${1-} in
        0:) ;;
        1:--policy=*) policy=${1#*=} ;;
        2:--policy) policy=$2 ;;
        *) cce_manual check arguments '사용법: --policy FILE' invalid_arguments; return ;;
    esac
    # 조직마다 기록할 이벤트와 저장 위치가 다르므로 승인 정책을 입력받는다.
    if [[ -z $policy ]]; then
        cce_manual logging.policy '--policy' '조직의 로깅 규칙과 저장 목적지를 입력해야 합니다.' logging_policy_review_required
        return
    fi
    if ! read_logging_policy "$policy"; then
        cce_manual logging.policy "$policy" '로깅 정책 파일의 규칙을 확인하지 못했습니다.' invalid_logging_policy
        return
    fi
    [[ $journal == false ]] || inspect_journal
    if (( ${#policy_rules[@]} )); then inspect_rsyslog; fi
}

cce_run_check "$@"
