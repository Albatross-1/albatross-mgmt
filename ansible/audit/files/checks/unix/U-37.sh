#!/usr/bin/env bash
# /check/U-37.sh
# U-37 crontab 설정파일 권한 설정 미흡
#
# 예약 작업을 등록하는 명령과 설정 파일의 소유자·권한을 확인해요.
# [양호] crontab·at 명령은 root 소유 및 750 이하, 관련 일반 파일은 root 소유 및 640 이하
# [기준] 2026 KISA 상세가이드 80~82쪽
# [실행] sudo bash check/U-37.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux modes || exit 2

cce_title='crontab 설정파일 권한 설정 미흡'
ETC=${ETC_DIR:-/etc}
SPOOL=${SPOOL_DIR:-/var/spool}
BIN=${BIN_DIR:-/usr/bin}

check_scheduled_file() {
    local file=$1 mask=$2 metadata uid gid mode result=fail
    [[ -e $file || -L $file ]] || return 0
    if [[ ! -f $file ]] || ! metadata=$(cce_file_stat "$file" follow); then
        cce_manual scheduler.file "$file" '일반 파일의 소유자와 권한을 확인하지 못했습니다.'
        return
    fi
    read -r uid gid mode <<< "$metadata"
    # 750과 640 마스크에 없는 권한 비트와 SUID·SGID를 허용하지 않아요.
    cce_mode_ok "$uid" "$mode" "$mask" && result=pass
    cce_record scheduler.mode "$file" "root 소유, 권한 $mask 이하" "uid=$uid gid=$gid mode=$mode" "$result"
}

cce_check() {
    local file directory
    cce_root || return
    for directory in "$ETC" "$SPOOL" "$BIN"; do
        if [[ ! -d $directory || ! -r $directory || ! -x $directory ]]; then
            cce_manual scheduler.directory "$directory" '기본 점검 경로를 읽을 수 없습니다.'
        fi
    done
    for file in "$BIN"/{crontab,at}; do
        check_scheduled_file "$file" 750
    done
    for file in "$ETC"/{crontab,cron.allow,cron.deny,at.allow,at.deny}; do
        check_scheduled_file "$file" 640
    done

    # 디렉터리 자체에는 탐색 권한이 필요하므로 640 기준은 그 안의 파일에 적용해요.
    for directory in "$ETC"/cron.{d,hourly,daily,weekly,monthly} \
        "$SPOOL"/cron{,/crontab,/crontabs,/atjobs} "$SPOOL"/at{,/atjobs} "$SPOOL"/atjobs; do
        [[ -e $directory || -L $directory ]] || continue
        if [[ ! -d $directory || ! -r $directory || ! -x $directory ]]; then
            cce_manual scheduler.directory "$directory" '작업 디렉터리 목록을 읽을 수 없습니다.'
            continue
        fi
        for file in "$directory"/* "$directory"/.[!.]* "$directory"/..?*; do
            [[ -d $file ]] && continue
            check_scheduled_file "$file" 640
        done
    done
    if (( ${#cce_facts[@]} == 0 )); then
        cce_record scheduler.files "$ETC, $SPOOL, $BIN" '예약 명령과 설정 파일 권한 제한' '대상 명령과 파일 없음' pass
    fi
}

cce_run_check "$@"
