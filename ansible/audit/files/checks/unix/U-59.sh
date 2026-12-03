#!/usr/bin/env bash
# KISA U-59 안전한 SNMP 버전 사용
set -uo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux config net snmp || exit 2

readonly cce_title='안전한 SNMP 버전 사용'

# v1/v2c 설정이나 Community String 규칙이 있으면 취약으로 기록한다.
# 레거시 규칙이 없을 때는 SNMPv3 사용자 규칙을 확인한다.
check_snmp_version() {
    local source
    local -A reported=()
    if (( ${#snmp_legacy[@]} || ${#snmp_community_sources[@]} )); then
        # 같은 설정 위치가 여러 규칙에서 발견되어도 한 번만 기록한다.
        for source in "${snmp_legacy[@]}" "${snmp_community_sources[@]}"; do
            [[ ! ${reported[$source]+set} ]] || continue
            reported[$source]=1
            cce_record snmp.version "$source" 'SNMPv3 전용' 'v1/v2c 설정 존재' fail
        done
    elif (( ${#snmp_users[@]} )); then
        cce_record snmp.version "${snmp_user_sources[0]}" 'SNMPv3 전용' 'v3 규칙만 확인' pass
    else
        cce_manual snmp.version snmpd.conf 'SNMPv3 접근 규칙을 확인하지 못했습니다.'
    fi
}

cce_check() {
    snmp_each check_snmp_version
}

cce_run_check "$@"
