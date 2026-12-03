#!/usr/bin/env bash
# /check/U-27.sh
# U-27 $HOME/.rhosts, hosts.equiv 사용 금지
#
# 신뢰 파일은 지정된 호스트나 계정의 r 계열 서비스 로그인을 허용해요.
# [양호] rlogin, rsh, rexec 미사용 또는 신뢰 파일이 없거나 안전하게 설정된 상태
#        파일이 있으면 root 또는 해당 계정 소유, 권한 600 이하, + 신뢰 옵션 없음
# [기준] 2026 KISA 상세가이드 54~55쪽
# [실행] sudo bash check/U-27.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux net accounts modes || exit 2

cce_title='$HOME/.rhosts, hosts.equiv 사용 금지'

# 파일이 없으면 신뢰 설정도 없다. 링크는 실제 대상의 속성을 확인한다.
check_trust_file() {
    local file=$1 account_uid=$2 metadata uid gid mode content result
    if [[ ! -e $file && ! -L $file ]]; then
        # 상위 디렉터리를 조회할 수 없으면 파일 부재로 단정하지 않는다.
        if [[ ! -d ${file%/*} || ! -x ${file%/*} ]]; then
            cce_manual trust.file "$file" '홈 디렉터리가 없거나 접근할 수 없어 파일 부재를 확인하지 못했습니다.'
        else
            cce_record trust.file "$file" '파일 없음 또는 안전한 신뢰 설정' '파일 없음' pass
        fi
        return
    fi
    if [[ ! -f $file || ! -r $file ]]; then
        cce_manual trust.file "$file" '읽을 수 있는 일반 파일이 아닙니다.'
        return
    fi
    if ! metadata=$(cce_file_stat "$file" follow); then
        cce_manual trust.metadata "$file" '파일 소유자와 권한을 조회하지 못했습니다.'
        return
    fi
    read -r uid gid mode <<< "$metadata"
    result=fail
    if cce_mode_ok "$uid" "$mode" 0600 0 ||
        cce_mode_ok "$uid" "$mode" 0600 "$account_uid"; then
        result=pass
    fi
    cce_record trust.metadata "$file" 'root 또는 해당 계정 소유, 권한 600 이하' "uid=$uid mode=$mode" "$result"

    # 주석은 제외하되 +, +사용자, +@netgroup 등 양의 신뢰 옵션을 탐지한다.
    # 호스트 이름 내부의 +는 전체 허용 옵션으로 해석하지 않는다.
    if ! content=$(cce_cmd awk '
        { sub(/#.*/, "") }
        { for (i = 1; i <= NF; i++) if ($i ~ /^\+/) count++ }
        END { print count + 0 }
    ' "$file"); then
        cce_manual trust.entries "$file" '신뢰 설정 내용을 읽지 못했습니다.'
        return
    fi
    result=pass
    (( content > 0 )) && result=fail
    cce_record trust.entries "$file" '활성 설정에 + 신뢰 옵션 없음' "+ 옵션 ${content}개" "$result"
}

cce_check() {
    cce_network boot &&
        cce_service 'rlogin|rlogind|rsh|rshd|rexec|rexecd|in\.rlogind|in\.rshd|in\.rexecd' tcp '512|513|514' || return

    if ! cce_service_present; then
        # 범용 슈퍼서버의 자동 시작만으로 개별 r 서비스 미사용을 단정할 수 없다.
        cce_service 'inetd|xinetd|openbsd-inetd|inetutils-inetd' tcp '512|513|514' || return
        if cce_service_present; then
            cce_manual trust.service 'systemctl, ss' 'inetd/xinetd의 개별 rlogin·rsh·rexec 서비스 설정을 수동 확인해야 합니다.'
            return
        fi
        cce_record trust.service 'systemctl, ss' 'rlogin, rsh, rexec 미사용' '관련 활성/자동 시작 유닛 및 TCP 512~514 리스너 없음' pass
        return
    fi

    local records name password uid gid gecos home shell
    if ! records=$(cce_nss_records passwd) || [[ -z $records ]]; then
        cce_manual trust.accounts 'getent passwd' '계정 및 홈 디렉터리 목록을 조회하지 못했습니다.'
        return
    fi
    check_trust_file /etc/hosts.equiv 0
    # 시스템 계정과 root도 포함한다. 로그인 셸에 따른 제외는 하지 않는다.
    while IFS=: read -r name password uid gid gecos home shell; do
        if [[ ! $uid =~ ^[0-9]+$ || $home != /* ]]; then
            cce_manual trust.home "getent passwd: $name" 'UID 또는 절대 경로 홈 디렉터리를 확인할 수 없습니다.'
            continue
        fi
        check_trust_file "${home%/}/.rhosts" "$uid"
    done <<< "$records"
}

cce_run_check "$@"
