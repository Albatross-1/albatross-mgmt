#!/usr/bin/env bash

cce_title='U-21 /etc/(r)syslog.conf 파일 소유자 및 권한 설정'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux modes || exit 2

cce_check() {
  cce_root || return

  local expected='root, bin, sys 중 하나가 소유, 권한 0640 이하'
  local summary_key='file.syslog_config.summary'
  local file target metadata uid gid mode account owner observed
  local checked=0 failed=0 incomplete=0

  for file in /etc/syslog.conf /etc/rsyslog.conf; do
    if [[ ! -e $file && ! -L $file ]]; then
      continue
    fi

    if ! target=$(cce_cmd readlink -e -- "$file") ||
      [[ ! -f $target ]] ||
      ! metadata=$(cce_file_stat "$target"); then
      incomplete=1
      cce_fact file.syslog_config.unverified "$file" "$expected" \
        '일반 파일의 소유자와 권한을 확인할 수 없음' manual
      continue
    fi

    read -r uid gid mode <<<"$metadata"
    if [[ ! $uid =~ ^[0-9]+$ || ! $mode =~ ^[0-7]{1,4}$ ]]; then
      incomplete=1
      cce_fact file.syslog_config.unverified "$file" "$expected" \
        '소유자 또는 권한 형식을 확인할 수 없음' manual
      continue
    fi

    owner=''
    if account=$(cce_cmd getent passwd "$uid"); then
      owner=${account%%:*}
    fi

    observed="소유자 ${owner:-계정 조회 불가} (UID $uid), 권한 $mode"
    (( checked += 1 ))

    if [[ $owner == root || $owner == bin || $owner == sys ]] &&
      cce_mode_ok "$uid" "$mode" 0640 "$uid"; then
      cce_record file.syslog_config.permissions "$file" "$expected" "$observed" pass
    else
      cce_record file.syslog_config.permissions "$file" "$expected" "$observed" fail
      (( failed += 1 ))
    fi
  done

  if (( failed > 0 )); then
    cce_manual "$summary_key" /etc \
      "점검한 파일 ${checked}개 중 ${failed}개가 소유자 또는 권한 기준을 위반했습니다." \
      criteria_not_met
    return 1
  fi

  if (( incomplete || checked == 0 )); then
    cce_manual "$summary_key" /etc \
      "확인한 설정 파일 ${checked}개. 전체 판정을 확정할 수 없습니다." \
      manual_review_required
    return
  fi

  return 0
}

cce_run_check "$@"