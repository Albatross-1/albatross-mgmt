#!/usr/bin/env bash
# KISA U-62 로그인 시 경고 메시지 설정
set -uo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux config net ip ftp || exit 2

readonly cce_title='로그인 시 경고 메시지 설정'

# 운영체제나 제품 정보 노출을 먼저 검사한다. 노출 없이 경고가 있으면 양호다.
banner_record() {
    local service=$1 source=$2 message=${3,,} result=fail observed='접근 제한 경고 문구 미확인'
    local warning='unauthori[sz]ed|authori[sz]ed[[:space:]]+(users?|personnel|access|use)|(access|use)[[:space:]]+(is[[:space:]]+)?(restricted|prohibited)|(access|activit(y|ies)|use)[[:space:]]+(may be|are|is)[[:space:]]+(monitored|recorded|logged)|(무단|비인가)[[:space:]]*(접근|접속|사용|이용)|인가된[[:space:]]*사용자|접근[[:space:]]*금지|접속.{0,12}(기록|감시)'
    local disclosure='\\[srvmoon]|\$\{?(mail_version|mail_name|version_number|v)\}?|(kernel|linux|ubuntu|debian|red hat|rocky|centos|openssh|vsftpd|proftpd|sendmail|postfix|exim|bind)[ /:-]+(version[[:space:]]+)?v?[0-9]+\.[0-9]+'
    if [[ $message =~ $disclosure ]]; then
        observed='제품 또는 OS 정보 표시 설정 발견'
    elif [[ $message =~ $warning ]]; then
        observed='접근 제한 경고 문구 확인'
        result=pass
    fi
    cce_record "banner.$service" "$source" '시스템 정보 노출 없는 접근 제한 경고' "$observed" "$result"
}

banner_file() {
    local service=$1 file=$2 message=
    if [[ $file != /* ]]; then
        cce_manual "banner.$service" "$service" '경고 배너 파일의 절대 경로를 확인하지 못했습니다.'
        return
    fi
    if [[ -e $file || -L $file ]] &&
        { ! cce_check_file "$file" || ! message=$(cat -- "$file" 2>/dev/null); }; then
        cce_manual "banner.$service" "$file" '경고 배너 파일을 읽지 못했습니다.'
        return
    fi
    banner_record "$service" "$file" "$message"
}

banner_unused() {
    cce_service_present && return 1
    cce_record "banner.$1" 'ss, systemctl' '서비스 미사용 또는 경고 배너 설정' '서비스 미사용' pass
}

banner_pids() {
    local line entry
    local -A found=()
    banner_entries=()
    for line in "${service_sockets[@]}"; do
        cce_socket "$line" || continue
        cce_socket_pids "$1"
        for entry in "${cce_pids[@]}"; do
            [[ ! ${found[$entry]+set} ]] || continue
            found[$entry]=1
            banner_entries+=("$entry")
        done
    done
}

# Include와 Match 블록에 적힌 배너 파일도 후보에 포함한다.
ssh_banner_files() {
    local file=$1 depth=$2 line token child directive
    local -a children
    local pattern='^[[:space:]]*([Ii][Nn][Cc][Ll][Uu][Dd][Ee]|[Bb][Aa][Nn][Nn][Ee][Rr])([[:space:]]|=)[[:space:]=]*(.*)$'
    (( depth < 32 )) && cce_check_file "$file" || return 1
    while IFS= read -r line || [[ -n $line ]]; do
        [[ $line =~ $pattern ]] || continue
        directive=${BASH_REMATCH[1],,}
        cce_words "${BASH_REMATCH[3]}" || return 1
        if [[ $directive == banner ]]; then
            [[ -n ${cce_tokens[0]-} ]] || return 1
            candidates["${cce_tokens[0]}"]=1
        else
            for token in "${cce_tokens[@]}"; do
                [[ $token == /* ]] || token=/etc/ssh/$token
                cce_glob "$token" || return 1
                children=("${cce_paths[@]}")
                for child in "${children[@]}"; do
                    ssh_banner_files "$child" "$((depth+1))" || return 1
                done
            done
        fi
    done < "$file"
}

# 리스너의 실행 인자로 설정 파일과 옵션을 찾아 sshd -T에 적용한다.
ssh_banner_instance() {
    local pid=$1 title='^sshd: (.*) \[listener\]' value config effective ssh_output
    local -a flags=()
    local -A candidates=()
    if [[ $pid == socket ]]; then
        cce_args=(sshd)
    else
        cce_proc_args "$pid" || return 1
        if [[ ${cce_args[0]} =~ $title ]]; then
            cce_words "${BASH_REMATCH[1]}" || return 1
            cce_args=("${cce_tokens[@]}")
        fi
    fi
    [[ ${cce_args[0]##*/} == sshd ]] || return 1
    cce_options -f "${cce_args[@]:1}" && (( ${#cce_values[@]} <= 1 )) || return 1
    config=$(cce_config_path "${cce_values[0]-}" /etc/ssh/sshd_config) || return 1
    cce_options -o "${cce_args[@]:1}" || return 1
    for value in "${cce_values[@]}"; do
        [[ ${value,,} != include* ]] || return 1
        flags+=(-o "$value")
    done
    ssh_output=$(cce_cmd sshd -T -f "$config" "${flags[@]}") || return 1
    effective=$(awk '/^banner /{sub(/^banner /,""); print; exit}' <<< "$ssh_output")
    candidates["${effective:-none}"]=1
    ssh_banner_files "$config" 0 || return 1
    for value in "${!candidates[@]}"; do
        if [[ ${value,,} == none ]]; then
            banner_record ssh "$config" ''
        else
            banner_file ssh "$value"
        fi
    done
}

check_ssh_banner() {
    cce_service 'ssh|sshd|sshd-session' tcp 22 || return
    banner_unused ssh && return
    local entry unit
    banner_pids sshd
    # ssh.socket 등 소켓만 활성 상태라면 기본 설정으로 조회를 시도한다.
    if (( ${#banner_entries[@]} == 0 )); then
        for unit in "${service_active[@]}"; do
            if [[ $unit == *.socket ]]; then
                banner_entries=(sshd:socket)
                break
            fi
        done
    fi
    if (( ${#banner_entries[@]} == 0 )); then
        cce_manual banner.ssh ss 'OpenSSH 리스너를 확인하지 못했습니다.'
    fi
    for entry in "${banner_entries[@]}"; do
        ssh_banner_instance "${entry#*:}" || cce_manual banner.ssh sshd '현재 OpenSSH 배너 설정을 읽지 못했습니다.'
    done
}

# telnetd의 실행 옵션에서 배너 경로를 찾고, 지정이 없으면 /etc/issue.net을 확인한다.
check_telnet_banner() {
    local names='telnet|telnetd|in\.telnetd|inetutils-telnetd'
    cce_service "$names" tcp 23 || return
    banner_unused telnet && return
    local entry arg path
    local -A paths=()
    banner_pids "$names"
    if (( ${#banner_entries[@]} == 0 )); then
        banner_pids 'inetd|xinetd'
        if (( ${#banner_entries[@]} + ${#service_active[@]} == 0 )); then
            cce_manual banner.telnet ss 'Telnet 배너를 제공하는 리스너를 확인하지 못했습니다.'
            return
        fi
        banner_file telnet /etc/issue.net
        return
    fi
    for entry in "${banner_entries[@]}"; do
        if ! cce_proc_args "${entry#*:}" || ! cce_options -b "${cce_args[@]:1}"; then
            cce_manual banner.telnet telnetd '실행 중인 Telnet 설정을 확인하지 못했습니다.'
            continue
        fi
        for arg in "${cce_args[@]:1}"; do
            case $arg in
                -h*|--no-banner*) cce_manual banner.telnet telnetd '기본 배너를 끄는 실행 옵션을 수동 확인해야 합니다.'; continue 2 ;;
                --banner=*) cce_values+=("${arg#*=}") ;;
            esac
        done
        (( ${#cce_values[@]} )) || cce_values=(/etc/issue.net)
        for path in "${cce_values[@]}"; do
            if [[ -n $path ]]; then paths[$path]=1; fi
        done
    done
    for path in "${!paths[@]}"; do banner_file telnet "$path"; done
}

# vsftpd의 배너 파일·문구 또는 ProFTPD의 DisplayLogin 설정을 읽는다.
check_ftp_banner_instance() {
    local file
    if [[ $ftp_name == vsftpd ]]; then
        file=${ftp_settings[banner_file]-}
        if [[ -n $file ]]; then
            banner_file ftp "$file"
        else
            banner_record ftp "$ftp_config" "${ftp_settings[ftpd_banner]-}"
        fi
    else
        file=${ftp_settings[displaylogin]-}
        if [[ -n $file ]]; then
            banner_file ftp "$file"
        else
            banner_record ftp "$ftp_config" ''
        fi
    fi
}

check_ftp_banner() {
    cce_service "$ftp_names" tcp '21|990' || return
    banner_unused ftp && return
    ftp_each displaylogin check_ftp_banner_instance
}

# Postfix 기본 배너와 master.cf의 서비스별 재정의 값을 모두 확인한다.
postfix_warning() {
    local output line
    output=$(cce_cmd postconf "$@" -h -x smtpd_banner) || return 1
    banner_record smtp 'postconf smtpd_banner' "$output"
    output=$(cce_cmd postconf "$@" -P -x) || return 1
    while IFS= read -r line; do
        if [[ $line =~ /smtpd_banner[[:space:]]*= ]]; then
            banner_record smtp 'postfix master.cf' "${line#*=}"
        fi
    done <<< "$output"
}

# 활성 유닛이나 리스너에서 메일 데몬을 찾아 데몬별로 배너를 조회한다.
check_smtp_banner() {
    cce_service 'postfix|smtp|smtpd|sendmail|exim|exim4' tcp '25|465|587' || return
    banner_unused smtp && return
    local unit entry pid program output path directory line handled=false
    local -A backends=() dirs=() detected=()
    for unit in "${service_active[@]}"; do
        program=${unit%.*}
        program=${program%%@*}
        case "$program" in postfix|sendmail|exim|exim4) backends[$program]=1 ;; esac
    done
    banner_pids 'master|sendmail|exim|exim4'
    for entry in "${banner_entries[@]}"; do
        program=${entry%:*}
        pid=${entry#*:}
        if [[ $program == master ]]; then
            path=$(readlink -- "/proc/$pid/exe" 2>/dev/null) || continue
            [[ $path == */postfix/* ]] || continue
            program=postfix
            directory=$(cce_proc_env "$pid" MAIL_CONFIG) || {
                cce_manual banner.smtp postfix 'Postfix 설정 경로를 확인하지 못했습니다.'
                continue
            }
            if [[ -n $directory ]]; then dirs[$directory]=1; else dirs[default]=1; fi
        fi
        backends[$program]=1
        detected[$entry]=1
    done
    if [[ ${backends[postfix]+set} ]]; then
        (( ${#dirs[@]} )) || dirs[default]=1
        for directory in "${!dirs[@]}"; do
            if [[ $directory == default ]]; then
                postfix_warning || cce_manual banner.smtp postconf 'Postfix 경고 배너 설정을 조회하지 못했습니다.'
            elif [[ $directory == /* ]]; then
                postfix_warning -c "$directory" || cce_manual banner.smtp postconf 'Postfix 경고 배너 설정을 조회하지 못했습니다.'
            else
                cce_manual banner.smtp postconf 'Postfix 설정 경로가 상대 경로입니다.'
            fi
        done
        handled=true
    fi
    if [[ ${backends[sendmail]+set} ]]; then
        if path=$(cce_config_path '' /etc/mail/sendmail.cf /etc/sendmail.cf) &&
            output=$(awk '/^[[:space:]]*O[[:space:]]+SmtpGreetingMessage[[:space:]]*=/{sub(/^[^=]*=/,""); value=$0} END{print value}' "$path" 2>/dev/null); then
            banner_record smtp "$path" "$output"
        else
            cce_manual banner.smtp sendmail 'Sendmail 설정을 읽지 못했습니다.'
        fi
        handled=true
    fi
    for program in exim exim4; do
        [[ ${backends[$program]+set} ]] || continue
        if output=$(cce_cmd "$program" -bP smtp_banner); then
            banner_record smtp "$program" "${output#*=}"
        else
            cce_manual banner.smtp "$program" 'Exim 경고 배너 설정을 조회하지 못했습니다.'
        fi
        handled=true
    done
    for line in "${service_sockets[@]}"; do
        cce_socket "$line" || continue
        cce_socket_pids 'master|sendmail|exim|exim4|smtpd'
        for entry in "${cce_pids[@]}"; do
            if [[ ${detected[$entry]+set} || ( $entry == smtpd:* && ${backends[postfix]+set} ) ]]; then
                continue 2
            fi
        done
        cce_manual banner.smtp ss "TCP $socket_port 리스너의 SMTP 배너를 확인하지 못했습니다."
    done
    [[ $handled == true ]] || cce_manual banner.smtp ss 'SMTP 서비스를 확인하지 못했습니다.'
}

check_dns_banner() {
    cce_service 'named|named-chroot|bind9|unbound|dnsmasq' 'tcp|udp' 53 || return
    local line entry path output
    local -a sockets=()
    local -A checked=()
    local version='^[[:space:]]*version[[:space:]]+"([^"]*)"[[:space:]]*;'
    # 로컬 이름 조회에 쓰는 systemd-resolved의 루프백 리스너는 제외한다.
    for line in "${service_sockets[@]}"; do
        cce_socket "$line" || continue
        if cce_loopback "$socket_address" && [[ $socket_processes == *'"systemd-resolve",pid='* ]]; then
            continue
        fi
        sockets+=("$line")
    done
    service_sockets=("${sockets[@]}")
    banner_unused dns && return
    banner_pids named
    if (( ${#banner_entries[@]} == 0 )); then
        cce_manual banner.dns ss 'BIND 리스너를 확인하지 못했습니다.'
        return
    fi
    for line in "${service_sockets[@]}"; do
        cce_socket "$line" || continue
        cce_socket_pids named
        if (( ${#cce_pids[@]} == 0 )); then cce_manual banner.dns ss 'BIND 이외의 DNS 리스너를 수동 확인해야 합니다.'; fi
    done
    for entry in "${banner_entries[@]}"; do
        # 실행 인자에서 BIND 설정을 찾고 chroot는 수동 확인으로 남긴다.
        if ! cce_proc_args "${entry#*:}" || ! cce_options -t "${cce_args[@]:1}" ||
            (( ${#cce_values[@]} )) || ! cce_options -c "${cce_args[@]:1}" ||
            (( ${#cce_values[@]} > 1 )) ||
            ! path=$(cce_config_path "${cce_values[0]-}" /etc/named.conf /etc/bind/named.conf); then
            cce_manual banner.dns named 'BIND 설정 경로 또는 chroot를 수동 확인해야 합니다.'
            continue
        fi
        [[ ! ${checked[$path]+set} ]] || continue
        checked[$path]=1
        if ! output=$(cce_cmd named-checkconf -p -x "$path"); then
            cce_manual banner.dns named-checkconf 'BIND 버전 표시 설정을 조회하지 못했습니다.'
            continue
        fi
        local message=
        while IFS= read -r line; do
            if [[ $line =~ $version ]]; then message=${BASH_REMATCH[1]}; break; fi
        done <<< "$output"
        banner_record dns "$path" "$message"
    done
}

# 콘솔 파일과 사용 중인 서비스의 배너를 차례로 확인한다.
cce_check() {
    cce_network || return
    banner_file console /etc/issue
    banner_file console /etc/motd
    check_ssh_banner
    check_telnet_banner
    check_ftp_banner
    check_smtp_banner
    check_dns_banner
}

cce_run_check "$@"
