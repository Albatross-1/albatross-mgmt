#!/usr/bin/env bash
# /check/U-28.sh
# U-28 접속 IP 및 포트 제한
#
# 서버에 접속할 수 있는 출발지 주소와 목적지 포트가 제한돼 있는지 확인해요.
# [양호] 허용할 출발지 IP와 목적지 포트가 지정되고 나머지 접속은 기본 차단
# [기준] 2026 KISA 상세가이드 56~60쪽
# [실행] sudo bash check/U-28.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux ip || exit 2

cce_title='접속 IP 및 포트 제한'

cce_check() {
    local rules destination source line port first last address_key
    local restricted=0 broad=0 unknown=0 default_block=false
    local expected='기본 인바운드 차단, 허용 규칙에 출발지 IP 및 목적지 포트 지정'
    local inbound='^([[:space:]]*)(.+)[[:space:]]+(ALLOW|LIMIT)[[:space:]]+IN[[:space:]]+(.+)$'
    local endpoint='^([0-9]{1,5})(:([0-9]{1,5}))?(/(tcp|udp))?( \(v6\))?$'
    cce_root || return

    # UFW의 현재 적용 상태를 읽어요. 다른 방화벽의 규칙은 직접 확인해야 해요.
    if ! rules=$(cce_cmd ufw status verbose) || [[ $rules != 'Status: active'$'\n'* ]]; then
        cce_manual firewall.policy 'ufw status verbose' '활성 UFW 정책을 확인하지 못했습니다. firewalld, nftables/iptables, TCP Wrapper 등의 적용 정책을 확인하세요.'
        return
    fi
    while IFS= read -r line; do
        case "$line" in
            'Default: deny (incoming),'*|'Default: reject (incoming),'*)
                default_block=true
                continue ;;
            *' ALLOW IN '*|*' LIMIT IN '*) ;;
            *' ALLOW '*|*' LIMIT '*)
                [[ $line == *' OUT '* || $line == *' FWD '* ]] || ((unknown += 1))
                continue ;;
            *) continue ;;
        esac

        # 기본 출력의 열을 나눠 포트와 출발지 주소를 확인해요.
        if [[ ! $line =~ $inbound ]]; then
            ((unknown += 1))
            continue
        fi
        destination=${BASH_REMATCH[2]}
        destination=${destination%"${destination##*[![:space:]]}"}
        source=${BASH_REMATCH[4]}
        source=${source%%' #'*}
        source=${source%"${source##*[![:space:]]}"}
        source=${source%' (v6)'}
        if [[ $source == Anywhere || $source == 0.0.0.0/0 || $source == ::/0 ]]; then
            ((broad += 1))
        elif [[ $destination == Anywhere || $destination == 'Anywhere (v6)' ]]; then
            ((broad += 1))
        elif [[ $destination =~ $endpoint ]]; then
            first=${BASH_REMATCH[1]}
            last=${BASH_REMATCH[3]:-$first}
            port=$((10#$first))
            if (( port >= 1 && 10#$last >= port && 10#$last <= 65535 )) &&
               address_key=$(cce_ip_key "${source%/*}") && [[ -n $address_key ]] &&
               cce_restricted_source "$source"; then
                ((restricted += 1))
            else
                ((unknown += 1))
            fi
        else
            ((unknown += 1))
        fi
    done <<< "$rules"

    # 예외 차단 규칙이나 정책을 함께 검토해야 하는 구성은 수동 확인으로 남겨요.
    if [[ $default_block == true ]] && (( restricted > 0 && broad == 0 && unknown == 0 )); then
        cce_record firewall.policy UFW "$expected" "기본 인바운드 차단, IP·포트 제한 규칙 ${restricted}개" pass
    else
        cce_manual firewall.policy UFW "기본 인바운드 차단=$default_block, IP·포트 제한=${restricted}개, 넓은 허용=${broad}개, 추가 확인=${unknown}개. 규칙 순서와 다른 방화벽 정책을 확인하세요."
    fi
}

cce_run_check "$@"
