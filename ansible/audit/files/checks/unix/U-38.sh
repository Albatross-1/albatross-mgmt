#!/usr/bin/env bash
# /check/U-38.sh
# U-38 DoS 공격에 취약한 서비스 비활성화
#
# echo, discard, daytime, chargen 서비스가 활성화됐는지 확인해요.
# [양호] 불필요한 서비스가 비활성화된 상태
# [기준] 2026 KISA 상세가이드 83~85쪽
# [실행] sudo bash check/U-38.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux net || exit 2

cce_title='DoS 공격에 취약한 서비스 비활성화'
ETC=${ETC_DIR:-/etc}

cce_check() {
    local names='echo|discard|daytime|chargen' result=pass
    cce_network boot &&
        cce_service '((in\.)?(echo|discard|daytime|chargen)(d)?)([-_.](tcp|udp|stream|dgram))?' 'tcp|udp' '7|9|13|19' || return
    if cce_service_present; then
        result=fail
    fi
    cce_record dos.legacy 'systemctl, ss' 'echo, discard, daytime, chargen 비활성' \
        "활성 유닛 ${#service_active[@]}개, 자동 시작 유닛 ${#service_enabled[@]}개, 리스너 ${#service_sockets[@]}개" "$result"
    cce_legacy_services "$ETC" "$names|7|9|13|19" dos fail

    # 시간 동기화·이름 조회·모니터링은 필요한 서버도 있어 활성 상태만으로 취약 판정하지 않아요.
    cce_service 'ntp|ntpd|ntpsec|chronyd|named|bind9|dnsmasq|unbound|systemd-resolved|snmpd|snmptrapd' 'tcp|udp' '53|123|161|162' || return
    if cce_service_present; then
        cce_manual dos.additional 'systemctl, ss' 'NTP, DNS 또는 SNMP 관련 서비스가 발견됐습니다. 업무 필요성과 접근 제한을 확인하세요.'
    fi
}

cce_run_check "$@"
