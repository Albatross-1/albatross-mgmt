#!/usr/bin/env bash
# KISA U-60 SNMP Community String 복잡성 설정
set -uo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux config net snmp || exit 2

readonly cce_title='SNMP Community String 복잡성 설정'

# Community String과 SNMPv3 암호의 복잡도를 확인하고 결과에는 충족 여부만 남긴다.
snmp_secret_strength() {
    local key=$1 source=$2 value=$3 result=fail observed='복잡도 미충족'
    local LC_ALL=C len=0 index byte
    # UTF-8의 연속 바이트를 제외해 암호 길이를 문자 수로 센다.
    for ((index=0; index<${#value}; index++)); do
        byte=${value:index:1}
        if [[ $byte < $'\x80' || $byte > $'\xbf' ]]; then len=$((len+1)); fi
    done
    if [[ ${value,,} != public && ${value,,} != private && $value == *[a-zA-Z]* && $value == *[0-9]* ]] &&
        { (( len >= 10 )) || { (( len >= 8 )) && [[ $value == *[[:punct:]]* ]]; }; }; then
        result=pass
        observed='복잡도 충족'
    fi
    cce_record "$key" "$source" '영문·숫자 10자 이상 또는 영문·숫자·특수문자 8자 이상, 기본값 금지' "$observed" "$result"
}

check_snmp_complexity() {
    local index matching count item source
    for index in "${!snmp_secrets[@]}"; do
        snmp_secret_strength snmp.community "${snmp_community_sources[index]}" "${snmp_secrets[index]}"
    done
    if (( ${#snmp_secrets[@]} + ${#snmp_users[@]} == 0 )); then
        cce_manual snmp.credentials snmpd.conf '사용 중인 인증 설정을 확인하지 못했습니다.'
    fi
    for index in "${!snmp_users[@]}"; do
        source=${snmp_user_sources[index]}
        if [[ ${snmp_levels[index]} == noauth ]]; then
            cce_record snmp.passphrase "$source" 'SNMPv3 인증 적용' '인증 없는 접근 허용' fail
            continue
        fi
        # 사용자와 일치하는 createUser 설정에서 인증 암호와 암호화 암호를 찾는다.
        count=0
        matching=0
        for item in "${!snmp_creators[@]}"; do
            if [[ ${snmp_creators[item]} == "${snmp_users[index]}" ]]; then
                count=$((count+1))
                matching=$item
            fi
        done
        # 원본 암호 설정을 하나로 확인할 수 없거나 키만 있으면 수동 확인으로 남긴다.
        if (( count != 1 )) || [[ ${snmp_keys[matching]} == true ]]; then
            cce_manual snmp.passphrase "$source" 'SNMPv3 원본 인증 암호의 복잡도는 등록 근거에서 수동 확인해야 합니다.'
            continue
        fi
        source=${snmp_creation_sources[matching]}
        snmp_secret_strength snmp.passphrase "$source" "${snmp_auth[matching]}"
        if [[ -n ${snmp_has_priv[matching]} ]]; then
            snmp_secret_strength snmp.privacy_passphrase "$source" "${snmp_priv[matching]}"
        elif [[ ${snmp_levels[index]} == priv ]]; then
            cce_record snmp.privacy_passphrase "$source" 'SNMPv3 암호화 자격 설정' '암호화 설정 없음' fail
        fi
    done
}

cce_check() {
    snmp_each check_snmp_complexity
}

cce_run_check "$@"
