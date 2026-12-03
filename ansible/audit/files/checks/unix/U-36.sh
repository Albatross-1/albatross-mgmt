#!/usr/bin/env bash
# /check/U-36.sh
# U-36 r 계열 서비스 비활성화
#
# rlogin, rsh, rexec가 열려 있거나 자동으로 시작하도록 설정됐는지 확인해요.
# [양호] 불필요한 r 계열 서비스가 비활성화된 상태
# [기준] 2026 KISA 상세가이드 77~79쪽
# [실행] sudo bash check/U-36.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux net || exit 2

cce_title='r 계열 서비스 비활성화'
ETC=${ETC_DIR:-/etc}

cce_check() {
    local names='rlogin|rlogind|rsh|rshd|rexec|rexecd|in\.(rlogind|rshd|rexecd)'
    cce_network boot && cce_service "$names|rlogin-server|rsh-server|rexec-server" tcp '512|513|514' || return

    # 백업·클러스터에서 필요한 서비스인지는 로컬 설정만으로 판단하기 어려워요.
    if cce_service_present; then
        cce_manual rservices.service 'systemctl, ss' "관련 활성 유닛 ${#service_active[@]}개, 자동 시작 유닛 ${#service_enabled[@]}개, 리스너 ${#service_sockets[@]}개. 업무상 사용 여부를 확인하세요."
    else
        cce_record rservices.service 'systemctl, ss' 'r 계열 서비스 비활성' '관련 유닛과 리스너 없음' pass
    fi
    cce_legacy_services "$ETC" "$names|login|shell|exec|512|513|514" rservices manual
}

cce_run_check "$@"
