#!/usr/bin/env bash

cce_title='U-22 /etc/services 파일 소유자 및 권한 설정'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux modes || exit 2

cce_check() {
  cce_root || return

  local file='/etc/services'
  local key='file.services.permissions'
  local expected='root, bin, sys 중 하나가 소유, 권한 0644 이하'
  local target metadata uid gid mode account owner observed

  if ! target=$(cce_cmd readlink -e -- "$file") ||
    [[ ! -f $target ]] ||
    ! metadata=$(cce_file_stat "$target"); then
    cce_manual "$key" "$file" \
      '일반 파일의 소유자와 권한을 확인할 수 없습니다.' manual_review_required
    return
  fi

  read -r uid gid mode <<<"$metadata"
  if [[ ! $uid =~ ^[0-9]+$ || ! $mode =~ ^[0-7]{1,4}$ ]]; then
    cce_manual "$key" "$file" \
      '소유자 또는 권한 형식을 확인할 수 없습니다.' manual_review_required
    return
  fi

  owner=''
  if account=$(cce_cmd getent passwd "$uid"); then
    owner=${account%%:*}
  fi

  observed="소유자 ${owner:-조회 불가} (UID $uid), 권한 $mode"

  if ! cce_mode_ok "$uid" "$mode" 0644 "$uid" ||
    [[ -n $owner && $owner != root && $owner != bin && $owner != sys ]]; then
    cce_record "$key" "$file" "$expected" "$observed" fail
    cce_manual file.services.summary "$file" \
      '파일의 소유자 또는 권한이 기준을 위반했습니다.' criteria_not_met
    return 1
  fi

  if [[ -z $owner ]]; then
    cce_manual "$key" "$file" \
      "UID $uid에 해당하는 소유자 계정을 확인할 수 없습니다." manual_review_required
    return
  fi

  cce_record "$key" "$file" "$expected" "$observed" pass
  return 0
}

cce_run_check "$@"