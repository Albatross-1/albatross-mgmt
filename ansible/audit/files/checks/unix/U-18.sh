#!/usr/bin/env bash

cce_title='U-18 /etc/shadow 파일 소유자 및 권한 설정'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux modes || exit 2

cce_check() {
  cce_root || return

  local shadow_file='/etc/shadow'
  local expected='root 소유, 권한 0400 이하'
  local metadata uid gid mode observed

  if [[ ! -f $shadow_file ]]; then
    cce_record file.shadow.permissions "$shadow_file" "$expected" \
      '일반 파일을 확인할 수 없음' fail
    return 1
  fi

  metadata=$(cce_file_stat "$shadow_file") || {
    cce_manual file.shadow.permissions "$shadow_file" \
      '파일의 소유자와 권한을 확인할 수 없습니다.' manual_review_required
    return
  }

  read -r uid gid mode <<<"$metadata"
  observed="UID $uid, GID $gid, 권한 $mode"

  if cce_mode_ok "$uid" "$mode" 0400 0; then
    cce_record file.shadow.permissions "$shadow_file" "$expected" "$observed" pass
    return 0
  fi

  cce_record file.shadow.permissions "$shadow_file" "$expected" "$observed" fail
  return 1
}

cce_run_check "$@"