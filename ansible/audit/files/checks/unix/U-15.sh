#!/usr/bin/env bash

cce_title='U-15 파일 및 디렉터리 소유자 설정'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_check() {
  cce_root || return

  local scan_file scan_failed=false kind path
  local missing_owner=0 missing_group=0
  local owner_example='' group_example=''

  scan_file=$(mktemp) || {
    cce_manual file.ownership.scan / '검색 결과를 저장할 임시 파일을 만들 수 없습니다.' manual_review_required
    return
  }

  # 가이드의 -xdev 범위를 따르며 파일명 구분에는 NUL을 사용한다.
  if ! cce_cmd find / -xdev \( -type f -o -type d \) \
    \( -nouser -printf 'owner\0%p\0' , -nogroup -printf 'group\0%p\0' \) \
    >"$scan_file" 2>/dev/null; then
    scan_failed=true
  fi

  while IFS= read -r -d '' kind && IFS= read -r -d '' path; do
    case $kind in
      owner)
        (( missing_owner += 1 ))
        owner_example=${owner_example:-$path}
        ;;
      group)
        (( missing_group += 1 ))
        group_example=${group_example:-$path}
        ;;
    esac
  done <"$scan_file"
  rm -f -- "$scan_file"

  if (( missing_owner > 0 )); then
    cce_fact file.ownership.owner / '소유자 없는 파일 및 디렉터리 없음' "${missing_owner}개 (예: ${owner_example})" fail
    return 1
  fi

  if [[ $scan_failed == true ]]; then
    cce_manual file.ownership.scan / '일부 경로를 검색하지 못해 소유자 존재 여부를 확정할 수 없습니다.' manual_review_required
    return
  fi

  # 판정은 가이드의 소유자 기준을 적용하고, 그룹은 검토할 근거로 남긴다.
  if (( missing_group > 0 )); then
    cce_fact file.ownership.owner / '소유자 없는 파일 및 디렉터리 없음' "소유자 없음 0개, 그룹 없음 ${missing_group}개 (예: ${group_example})" pass
  else
    cce_fact file.ownership.owner / '소유자 없는 파일 및 디렉터리 없음' '소유자 없음 0개, 그룹 없음 0개' pass
  fi
}

cce_run_check "$@"