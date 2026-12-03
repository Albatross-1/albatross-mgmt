#!/usr/bin/env bash
# KISA U-57 Ftpusers 파일 설정
set -uo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux config net ftp || exit 2

readonly cce_title='Ftpusers 파일 설정'

root_listed() {
    grep -Eq '^[[:space:]]*root[[:space:]]*(#.*)?$' -- "$1"
}

# 익명 계정의 root 사용 여부와 로컬 계정 허용 여부를 먼저 확인한다.
# 반환값 0은 차단 확인, 1은 익명 계정이 root로 설정됨, 2는 수동 확인을 뜻한다.
vsftpd_root_check() {
    local list pam service line file item sense apply word rc
    if ftp_yes anonymous_enable YES && [[ ${ftp_settings[ftp_username]-ftp} == root ]]; then
        return 1
    fi
    if ! ftp_yes local_enable; then
        return 0
    fi
    if ftp_yes userlist_enable; then
        list=$(cce_config_path "${ftp_settings[userlist_file]-}" /etc/vsftpd.user_list /etc/vsftpd/user_list) || return 2
        root_listed "$list"
        rc=$?
        (( rc <= 1 )) || return 2
        # 차단 목록에서는 root가 포함되면, 허용 목록에서는 빠져 있으면 차단된다.
        if { ftp_yes userlist_deny YES && (( rc == 0 )); } ||
            { ! ftp_yes userlist_deny YES && (( rc == 1 )); }; then
            root_source=$list
            return 0
        fi
    fi
    # 사용자 목록에서 차단을 확인하지 못하면 PAM의 pam_listfile 규칙을 확인한다.
    service=${ftp_settings[pam_service_name]-ftp}
    [[ $service =~ ^[a-zA-Z0-9_-]+$ ]] || return 2
    pam=/etc/pam.d/$service
    cce_check_file "$pam" || return 2
    while IFS= read -r line || [[ -n $line ]]; do
        cce_words "$line" || return 2
        [[ ${cce_tokens[0]-} == auth || ${cce_tokens[0]-} == -auth ]] || continue
        [[ ${cce_tokens[1]-} == required || ${cce_tokens[1]-} == requisite ]] || break
        [[ ${cce_tokens[2]-} == pam_listfile.so || ${cce_tokens[2]-} == */pam_listfile.so ]] || continue
        file= item= sense= apply=false
        for word in "${cce_tokens[@]:3}"; do
            case $word in
                file=*) file=${word#*=} ;;
                item=*) item=${word#*=} ;;
                sense=*) sense=${word#*=} ;;
                apply=*) apply=true ;;
            esac
        done
        if [[ $item == user && $sense == deny && $apply == false && $file == /* ]] && cce_check_file "$file" && root_listed "$file"; then
            root_source=$file
            return 0
        fi
    done < "$pam"
    return 2
}

check_ftp_root() {
    local root_source=$ftp_config result=fail observed='차단 설정 미확인' rc
    if [[ $ftp_name == vsftpd ]]; then
        vsftpd_root_check
        rc=$?
        case $rc in 0) result=pass ;; 2) result=manual ;; esac
    else
        # ProFTPD는 RootLogin 설정과 ftpusers 파일에 따른 차단 여부를 확인한다.
        local setting=${ftp_settings[rootlogin]-off} use_list=${ftp_settings[useftpusers]-on}
        if [[ ${setting,,} == off ]]; then
            result=pass
        elif [[ ${use_list,,} == on ]]; then
            root_source=/etc/ftpusers
            if cce_check_file "$root_source" && root_listed "$root_source"; then result=pass; fi
        fi
    fi
    [[ $result != pass ]] || observed=차단
    cce_record ftp.root "$root_source" 'root FTP 로그인 차단' "$observed" "$result"
}

cce_check() {
    ftp_in_use || return
    ftp_each 'rootlogin|useftpusers' check_ftp_root
}

cce_run_check "$@"
