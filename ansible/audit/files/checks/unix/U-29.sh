#!/usr/bin/env bash
# /check/U-29.sh
# U-29 hosts.lpd 파일 소유자 및 권한 설정
#
# hosts.lpd는 인쇄 서비스를 이용할 수 있는 호스트를 적어 두는 파일이에요.
# [양호] 파일이 없거나 root 소유이며 권한이 600 이하
# [기준] 2026 KISA 상세가이드 61쪽
# [실행] sudo bash check/U-29.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux modes || exit 2

cce_title='hosts.lpd 파일 소유자 및 권한 설정'
ETC=${ETC_DIR:-/etc}

cce_check() {
    local file=$ETC/hosts.lpd metadata uid gid mode result=fail
    local expected='파일 없음 또는 root 소유 및 권한 600 이하'

    # 설정 디렉터리에 접근하지 못하면 파일이 없다고 판정할 수 없어요.
    if [[ ! -d $ETC || ! -x $ETC ]]; then
        cce_manual lpd.file "$file" '설정 디렉터리에 접근할 수 없습니다.'
    elif [[ ! -e $file && ! -L $file ]]; then
        cce_record lpd.file "$file" "$expected" '파일 없음' pass
    elif [[ ! -f $file ]] || ! metadata=$(cce_file_stat "$file" follow); then
        cce_manual lpd.file "$file" '일반 파일의 소유자와 권한을 확인할 수 없습니다.'
    else
        # 링크라면 인쇄 서비스가 읽는 대상 파일의 권한을 확인해요.
        read -r uid gid mode <<< "$metadata"
        cce_mode_ok "$uid" "$mode" 0600 && result=pass
        cce_record lpd.metadata "$file" "$expected" "uid=$uid mode=$mode" "$result"
    fi
}

cce_run_check "$@"
