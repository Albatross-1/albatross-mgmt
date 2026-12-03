#!/usr/bin/env bash

cce_title='U-26 /dev에 존재하지 않는 device 파일 점검'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_check() {
  cce_root || return

  local summary_key='file.dev_regular.summary'
  local expected='/dev 점검 범위에 일반 파일 없음'
  local scan_file mode file
  local found=0 scan_failed=0

  scan_file=$(mktemp) || {
    cce_manual "$summary_key" /dev \
      '점검 목록을 저장할 임시 파일을 만들 수 없습니다.' manual_review_required
    return
  }

  if ! cce_cmd find /dev \
    \( -path /dev/mqueue -o -path /dev/shm \) -prune -o \
    -type f -printf '%m\0%p\0' >"$scan_file"; then
    scan_failed=1
  fi

  while IFS= read -r -d '' mode && IFS= read -r -d '' file; do
    (( found += 1 ))
    cce_fact file.dev_regular.path "$file" "$expected" \
      "일반 파일, 권한 $mode" fail
  done <"$scan_file"

  rm -f -- "$scan_file"

  if (( found > 0 )); then
    cce_manual "$summary_key" /dev \
      "점검 범위에서 일반 파일 ${found}개를 발견했습니다." criteria_not_met
    return 1
  fi

  if (( scan_failed )); then
    cce_manual "$summary_key" /dev \
      '/dev 검색을 완료하지 못했습니다.' manual_review_required
    return
  fi

  cce_fact "$summary_key" /dev "$expected" \
    '일반 파일 0개 (/dev/mqueue 및 /dev/shm 제외)' pass
  return 0
}

cce_run_check "$@"