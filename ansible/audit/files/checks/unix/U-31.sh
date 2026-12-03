#!/usr/bin/env bash
# /check/U-31.sh
# U-31 홈 디렉토리 소유자 및 권한 설정
#
# 계정의 홈 디렉터리를 그 계정이 소유하고 다른 사용자가 쓸 수 없는지 확인해요.
# [양호] 홈 디렉터리 소유 UID가 계정 UID와 같고 그룹·기타 쓰기 비트가 없음
# [기준] 2026 KISA 상세가이드 65쪽
# [실행] sudo bash check/U-31.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux accounts modes || exit 2

cce_title='홈 디렉토리 소유자 및 권한 설정'

cce_check() {
    local records name password uid gid gecos home shell metadata owner mode result
    local expected='계정 본인 소유, 그룹과 기타 사용자 쓰기 권한 없음'
    local checked=0
    if ! records=$(cce_nss_records passwd) || [[ -z $records ]]; then
        cce_manual home.accounts 'getent passwd' '계정 목록을 읽지 못했습니다.'
        return
    fi

    # 로그인 차단 계정의 서비스용 경로는 일반 홈 디렉터리 점검에서 제외해요.
    while IFS=: read -r name password uid gid gecos home shell; do
        cce_no_login_shell "$shell" && continue
        ((checked += 1))
        if [[ ! $uid =~ ^[0-9]+$ || $home != /* || ! -d $home ]] ||
           ! metadata=$(cce_file_stat "$home" follow); then
            cce_manual home.metadata "$name" '홈 디렉터리의 소유자와 권한을 확인하지 못했습니다.'
            continue
        fi
        read -r owner gid mode <<< "$metadata"
        result=fail
        # 7755 마스크는 그룹 쓰기(0020)와 기타 쓰기(0002)만 제외해요.
        cce_mode_ok "$owner" "$mode" 7755 "$uid" && result=pass
        cce_record home.metadata "$home" "$expected" "계정=$name uid=$owner mode=$mode" "$result"
    done <<< "$records"
    if (( checked == 0 )); then
        cce_record home.accounts 'getent passwd' '로그인 가능한 계정의 홈 점검' '대상 계정 없음' pass
    fi
}

cce_run_check "$@"
