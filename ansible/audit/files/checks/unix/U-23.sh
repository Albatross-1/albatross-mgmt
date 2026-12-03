#!/usr/bin/env bash

cce_title='U-23 SUID, SGID, Sticky bit 설정 파일 점검'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux || exit 2

cce_check() {
  cce_root || return

  local expected='승인되지 않은 SUID·SGID 설정 없음'
  local summary_key='file.special_mode.summary'
  local scan_file mode file approved_mode
  local scanned=0 failed=0 scan_failed=0
  local -A approved_modes=()

  # 팀에서 승인한 파일의 절대 경로와 정확한 권한을 등록한다.
  # 형식: approved_modes["/절대/경로"]=4755

  scan_file=$(mktemp) || {
    cce_manual "$summary_key" / \
      '점검 목록을 저장할 임시 파일을 만들 수 없습니다.' manual_review_required
    return
  }

  if ! cce_cmd find / -xdev -uid 0 -type f \
    \( -perm -04000 -o -perm -02000 \) \
    -printf '%m\0%p\0' >"$scan_file"; then
    scan_failed=1
  fi

  while IFS= read -r -d '' mode && IFS= read -r -d '' file; do
    (( scanned += 1 ))
    approved_mode=${approved_modes[$file]-}

    if [[ $mode == "$approved_mode" ]]; then
      continue
    fi

    (( failed += 1 ))
    if [[ -n $approved_mode ]]; then
      cce_fact file.special_mode.permissions "$file" \
        "승인된 권한 $approved_mode" "root 소유, 권한 $mode" fail
    else
      cce_fact file.special_mode.permissions "$file" "$expected" \
        "승인 목록에 없는 파일, root 소유, 권한 $mode" fail
    fi
  done <"$scan_file"

  rm -f -- "$scan_file"

  if (( failed > 0 )); then
    cce_manual "$summary_key" / \
      "확인한 SUID·SGID 파일 ${scanned}개 중 ${failed}개가 승인 기준을 위반했습니다." \
      criteria_not_met
    return 1
  fi

  if (( scan_failed )); then
    cce_manual "$summary_key" / \
      '파일 검색을 완료하지 못했습니다.' manual_review_required
    return
  fi

  cce_fact "$summary_key" / "$expected" \
    "확인한 SUID·SGID 파일 ${scanned}개, 승인 기준 위반 0개" pass
  return 0
}

cce_run_check "$@"