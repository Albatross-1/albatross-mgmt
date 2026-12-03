#!/usr/bin/env bash

cce_title='U-25 world writable 파일 점검'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_check() {
  cce_root || return

  local summary_key='file.world_writable.summary'
  local expected='기타 사용자 쓰기 권한이 없거나 설정 사유가 등록됨'
  local scan_file file mode reason
  local found=0 undocumented=0 scan_failed=0
  local -A approved_reasons=()

  # 팀에서 설정 이유를 확인한 파일만 등록한다.
  # approved_reasons["/절대/파일/경로"]='팀에서 확인한 설정 사유'

  scan_file=$(mktemp) || {
    cce_manual "$summary_key" / \
      '점검 목록을 저장할 임시 파일을 만들 수 없습니다.' manual_review_required
    return
  }

  # 커널 가상 파일시스템을 제외하고 일반 파일의 기타 사용자 쓰기 비트를 검사한다.
  if ! cce_cmd find / \
    \( -path /proc -o -path /sys \) -prune -o \
    -type f -perm -0002 -printf '%m\0%p\0' >"$scan_file"; then
    scan_failed=1
  fi

  while IFS= read -r -d '' mode && IFS= read -r -d '' file; do
    (( found += 1 ))
    reason=${approved_reasons[$file]-}

    if [[ -n $reason ]]; then
      cce_fact file.world_writable.permissions "$file" "$expected" \
        "권한 $mode, 등록 사유: $reason" pass
    else
      (( undocumented += 1 ))
      cce_fact file.world_writable.permissions "$file" "$expected" \
        "권한 $mode, 등록된 설정 사유 없음" fail
    fi
  done <"$scan_file"

  rm -f -- "$scan_file"

  if (( undocumented > 0 )); then
    cce_manual "$summary_key" / \
      "발견한 world writable 파일 ${found}개 중 설정 사유 미등록 ${undocumented}개." \
      criteria_not_met
    return 1
  fi

  if (( scan_failed )); then
    cce_manual "$summary_key" / \
      "파일 검색을 완료하지 못했습니다. 발견한 world writable 파일 ${found}개." \
      manual_review_required
    return
  fi

  cce_fact "$summary_key" / "$expected" \
    "world writable 파일 ${found}개, 설정 사유 미등록 0개" pass
  return 0
}

cce_run_check "$@"