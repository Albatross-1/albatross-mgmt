#!/usr/bin/env bash

cce_title='U-16 /etc/passwd 파일 소유자 및 권한 설정'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux modes || exit 2

cce_check() {
  cce_root || return

  local passwd_file='/etc/passwd'
  local expected='root 소유, 권한 0644 이하'
  local metadata uid gid mode observed

  if [[ ! -f $passwd_file ]]; then
    cce_record file.passwd.permissions "$passwd_file" "$expected" '일반 파일을 확인할 수 없음' fail
    return 1
  fi

  metadata=$(cce_file_stat "$passwd_file") || {
    cce_manual file.passwd.permissions "$passwd_file" \
      '파일의 소유자와 권한을 확인할 수 없습니다.' manual_review_required
    return
  }

  read -r uid gid mode <<<"$metadata"
  observed="UID $uid, GID $gid, 권한 $mode"

  if cce_mode_ok "$uid" "$mode" 0644 0; then
    cce_record file.passwd.permissions "$passwd_file" "$expected" "$observed" pass
    return 0
  fi

  cce_record file.passwd.permissions "$passwd_file" "$expected" "$observed" fail
  return 1
}

cce_run_check "$@"