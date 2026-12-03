#!/usr/bin/env bash
# KISA U-65 NTP 및 시각 동기화 설정
set -uo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux ip || exit 2

readonly cce_title='NTP 및 시각 동기화 설정'

readonly cce_usage='[--approved-source SOURCE ...]'

# 실행 중인 데몬의 상태 명령으로 현재 선택된 동기화 피어를 찾는다.
ntp_source() {
    local daemon=$1 data track
    ntp_address= ntp_name=
    case $daemon in
        chrony)
            data=$(cce_cmd chronyc -n sources) && track=$(cce_cmd chronyc -n tracking) || return 1
            if grep -Eq '^Leap status[[:space:]]*:[[:space:]]*(Normal|Insert second|Delete second)[[:space:]]*$' <<< "$track"; then
                ntp_address=$(awk '$1 == "^*" || $1 == "=*" {print $2; exit}' <<< "$data")
            fi
            ;;
        ntpd)
            data=$(cce_cmd ntpq -pn) || return 1
            ntp_address=$(awk '
                /^\*/ && NF >= 7 && $3 ~ /^[0-9]+$/ && $3 > 0 && $3 < 16 &&
                $4 ~ /^[usbBM]$/ && $7 ~ /^[0-7]+$/ && $7+0 > 0 {print substr($1,2); exit}
            ' <<< "$data")
            ;;
        timesyncd)
            data=$(cce_cmd timedatectl show --property=NTPSynchronized --value) || return 1
            [[ $data == yes ]] || return 0
            data=$(cce_cmd timedatectl show-timesync --property=ServerName --property=ServerAddress) || return 1
            ntp_address=$(awk -F= '$1=="ServerAddress" {print $2; exit}' <<< "$data")
            ntp_name=$(awk -F= '$1=="ServerName" {print $2; exit}' <<< "$data")
            ;;
    esac
}

# IP 표기를 통일하고 호스트명은 대소문자와 끝의 점을 무시해 승인 목록과 대조한다.
ntp_approved() {
    local requested key name=${ntp_name%.}
    for requested in "${approved[@]}"; do
        if key=$(cce_ip_key "$requested"); then
            [[ $key != "$peer_key" ]] || return 0
        elif [[ -n $ntp_name ]]; then
            requested=${requested%.}
            [[ ${name,,} != "${requested,,}" ]] || return 0
        fi
    done
    return 1
}

cce_check() {
    local -a approved=()
    local output unit service candidate ntp_address ntp_name peer_key first
    local -A services=()
    while (( $# )); do
        case $1 in
            --approved-source)
                if (( $# < 2 )); then
                    cce_manual check arguments '사용법: --approved-source SOURCE' invalid_arguments
                    return
                fi
                approved+=("$2")
                shift
                ;;
            --approved-source=*) approved+=("${1#*=}") ;;
            *) cce_manual check arguments '사용법: --approved-source SOURCE' invalid_arguments; return ;;
        esac
        shift
    done
    if ! output=$(cce_cmd systemctl list-units --type=service --state=active --plain --no-legend --no-pager --full); then
        cce_manual ntp.service systemctl '활성 시각 동기화 서비스를 조회하지 못했습니다.' command_failed
        return
    fi
    while read -r unit _; do
        case $unit in
            chronyd.service|chrony.service) services[chrony]=1 ;;
            ntpd.service|ntp.service|ntpsec.service) services[ntpd]=1 ;;
            systemd-timesyncd.service) services[timesyncd]=1 ;;
        esac
    done <<< "$output"
    # 동기화 데몬이 없거나 여러 종류가 활성화되어 있으면 취약으로 기록한다.
    if (( ${#services[@]} != 1 )); then
        cce_record ntp.service systemctl '활성 시각 동기화 서비스 1개' "활성 서비스 ${#services[@]}개" fail
        return
    fi
    for service in "${!services[@]}"; do
        if ! ntp_source "$service"; then
            cce_manual ntp.source "$service" '동기화 상태를 조회하지 못했습니다.' command_failed
            return
        fi
    done
    # 실제 동기화에 쓸 네트워크 피어인지 확인한다. 로컬 및 멀티캐스트 주소는 제외한다.
    if ! peer_key=$(cce_ip_key "$ntp_address") || cce_loopback "$ntp_address" ||
        [[ $peer_key == 0.0.0.0 || $peer_key == 00000000000000000000000000000000 || $peer_key == ff* ]]; then
        cce_record ntp.source "$service" '실제 동기화 중인 NTP 서버 또는 피어' '동기화된 네트워크 피어 없음' fail
        return
    fi
    if [[ $peer_key == *.* ]]; then
        first=${peer_key%%.*}
        if (( first >= 224 && first <= 239 )); then
            cce_record ntp.source "$service" '실제 동기화 중인 NTP 서버 또는 피어' '유효한 NTP 피어 없음' fail
            return
        fi
    fi
    cce_record ntp.source "$service" '실제 동기화 중인 NTP 서버 또는 피어' "$ntp_address" pass
    # 승인 목록이 없으면 발견한 피어를 기록하고 승인 여부는 수동 확인한다.
    if (( ${#approved[@]} == 0 )); then
        cce_manual ntp.approval '--approved-source' '승인된 NTP 서버 목록이 필요합니다.' ntp_approval_required
        return
    fi
    if [[ $service == chrony ]] && ! ntp_approved; then
        ntp_name=$(cce_cmd chronyc -n sourcename "$ntp_address") || ntp_name=
    fi
    if ntp_approved; then
        cce_record ntp.approval '--approved-source' '승인 목록에 등록된 NTP 피어' '승인 목록 일치' pass
    else
        cce_record ntp.approval '--approved-source' '승인 목록에 등록된 NTP 피어' '승인 목록에서 확인 불가' fail
    fi
}

cce_run_check "$@"
