#!/usr/bin/env bash
# KISA U-54 암호화되지 않는 FTP 서비스 비활성화
set -uo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux config net ftp || exit 2

readonly cce_title='암호화되지 않는 FTP 서비스 비활성화'

# 접속 가능한 계정에 대해 로그인과 데이터 전송 모두에 TLS를 강제하는지 확인한다.
check_ftp_tls() {
    local tls=fail engine required options observed='TLS 강제 미확인'
    if [[ $ftp_name == vsftpd ]]; then
        # 사용자별 설정이 있으면 공통 설정만으로 TLS 강제 여부를 판정하기 어렵다.
        if [[ -n ${ftp_settings[user_config_dir]-} ]]; then
            cce_manual ftp.tls "$ftp_config" '사용자별 TLS 정책을 확인해야 합니다.'
            return
        fi
        if ftp_yes ssl_enable &&
            { ! ftp_yes local_enable || { ftp_yes force_local_logins_ssl YES && ftp_yes force_local_data_ssl YES; }; } &&
            { ! ftp_yes anonymous_enable YES || { ftp_yes allow_anon_ssl && ftp_yes force_anon_logins_ssl && ftp_yes force_anon_data_ssl; }; }; then
            tls=pass
        fi
    else
        engine=${ftp_settings[tlsengine]-off}
        required=${ftp_settings[tlsrequired]-off}
        options=${ftp_settings[tlsoptions]-}
        if [[ ${engine,,} == on && ( ${required,,} == auth+data || ( ${required,,} == on && " ${options,,} " != *' allowperuser '* ) ) ]]; then
            tls=pass
        fi
    fi
    [[ $tls != pass ]] || observed='TLS 강제'
    cce_record ftp.tls "$ftp_config" '모든 FTP 인증과 데이터에 TLS 강제' "$observed" "$tls"
}

cce_check() {
    # 공통 함수가 FTP 사용 여부를 확인하고, 실행 중인 데몬의 설정을 점검한다.
    ftp_in_use || return
    ftp_each 'tlsengine|tlsrequired|tlsoptions' check_ftp_tls
}

cce_run_check "$@"
