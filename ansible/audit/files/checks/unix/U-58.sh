#!/usr/bin/env bash
# KISA U-58 불필요한 SNMP 서비스 구동 점검
set -uo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux net || exit 2

readonly cce_title='불필요한 SNMP 서비스 구동 점검'

cce_check() {
    # 실행 및 자동 시작 상태와 SNMP 프로세스 또는 기본 포트의 리스너를 함께 조회한다.
    cce_network boot || return
    cce_service 'snmpd|snmptrapd|snmp|net-snmpd?|snmpdx' 'tcp|udp' '161|162' || return

    # 실행 중이거나 부팅 시 활성화되거나 리스너가 있으면 취약이다.
    local result=pass
    if cce_service_present; then result=fail; fi
    cce_record snmp.service 'systemctl, ss' 'SNMP 서비스 비활성' \
        "활성 유닛 ${#service_active[@]}개, 활성화된 유닛 ${#service_enabled[@]}개, 리스너 ${#service_sockets[@]}개" "$result"
}

cce_run_check "$@"
