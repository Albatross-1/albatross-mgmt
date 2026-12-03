#!/usr/bin/env bash
# /check/U-35.sh
# U-35 공유 서비스에 대한 익명 접근 제한 설정
#
# 로그인 없이 FTP, NFS, Samba 공유에 접근할 수 있는 설정이 있는지 확인해요.
# [양호] 공유 서비스를 사용하지 않거나 익명 접근이 비활성화된 상태
# [기준] 2026 KISA 상세가이드 70~73쪽(Linux)
# [실행] sudo bash check/U-35.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux config net ftp || exit 2

cce_title='공유 서비스에 대한 익명 접근 제한 설정'

check_ftp_anonymous() {
    local value
    if [[ $ftp_name == vsftpd ]]; then
        value=${ftp_settings[anonymous_enable]-YES}
        case "${value^^}" in
            YES) cce_record ftp.anonymous "$ftp_config" 'anonymous_enable=NO' 'anonymous_enable=YES 또는 기본값' fail ;;
            NO) cce_record ftp.anonymous "$ftp_config" 'anonymous_enable=NO' 'anonymous_enable=NO' pass ;;
            *) cce_manual ftp.anonymous "$ftp_config" 'anonymous_enable 값을 해석하지 못했습니다.' ;;
        esac
    else
        # 공통 파서가 모든 Include에서 Anonymous 블록을 만나면 수동 확인으로 넘겨요.
        cce_record ftp.anonymous "$ftp_config" 'Anonymous 블록 없음' 'Anonymous 블록 없음' pass
    fi
}

check_nfs_anonymous() {
    local exports
    local anonymous='[(,](anonuid=|anongid=|all_squash[,)]|sec=none[:,)])'
    cce_service 'nfs|nfs-server|nfs-kernel-server|nfsd|rpc\.nfsd' 'tcp|udp' 2049 || return
    if ! cce_service_present; then
        cce_record nfs.service 'systemctl, ss' 'NFS 미사용 또는 익명 접근 제한' 'NFS 비활성' pass
    elif ! exports=$(cce_cmd exportfs -v) || [[ -z $exports ]]; then
        cce_manual nfs.anonymous 'exportfs -v' '활성 내보내기를 확인하지 못했습니다. exports 및 exports.d를 확인하세요.'
    elif [[ $exports =~ $anonymous ]]; then
        cce_record nfs.anonymous 'exportfs -v' '익명 UID·GID 지정, all_squash, sec=none 없음' '익명 옵션 발견' fail
    else
        cce_record nfs.anonymous 'exportfs -v' '익명 UID·GID 지정, all_squash, sec=none 없음' '익명 옵션 없음' pass
    fi
}

check_samba_anonymous() {
    local settings guest usershares
    cce_service 'smb|smbd|samba|samba-ad-dc' tcp '139|445' || return
    if ! cce_service_present; then
        cce_record samba.service 'systemctl, ss' 'Samba 미사용 또는 익명 접근 제한' 'Samba 비활성' pass
    elif ! settings=$(cce_cmd testparm -sv) || [[ -z $settings ]]; then
        cce_manual samba.anonymous 'testparm -sv' '기본 Samba 설정을 확인하지 못했습니다.'
    else
        guest=$(awk -F= 'tolower($1) ~ /^[[:space:]]*(guest ok|guest only)[[:space:]]*$/ &&
                          tolower($2) ~ /^[[:space:]]*(yes|true|1)[[:space:]]*$/ { print NR }' <<< "$settings")
        usershares=$(awk -F= 'tolower($1) ~ /^[[:space:]]*usershare allow guests[[:space:]]*$/ &&
                               tolower($2) ~ /^[[:space:]]*(yes|true|1)[[:space:]]*$/ { print NR }' <<< "$settings")
        if [[ -n $guest ]]; then
            cce_record samba.anonymous 'testparm -sv' 'guest ok 및 guest only 비활성' '게스트 공유 설정 발견' fail
        elif [[ -n $usershares ]]; then
            cce_manual samba.anonymous 'testparm -sv' '사용자가 만든 공유의 게스트 접근을 확인하세요.'
        else
            cce_record samba.anonymous 'testparm -sv' '게스트 공유 비활성' '기본 설정에서 게스트 공유 설정 없음' pass
        fi
    fi
}

cce_check() {
    # ftp_in_use가 수집한 서비스 정보를 NFS와 Samba 점검에도 사용해요.
    unset network_sockets
    if ftp_in_use; then
        ftp_each 'anonymous_enable' check_ftp_anonymous
    fi
    [[ ${network_sockets+x} ]] || return
    check_nfs_anonymous
    check_samba_anonymous
}

cce_run_check "$@"
