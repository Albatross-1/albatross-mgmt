#!/usr/bin/env bash

cce_title='U-20 /etc/(x)inetd.conf 파일 소유자 및 권한 설정'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux modes || exit 2

cce_check() {
  cce_root || return

  local expected='root 소유, 권한 0600 이하'
  local summary_key='file.service_config.summary'
  local file directory scan_file metadata uid gid mode
  local checked=0 failed=0 incomplete=0
  local -a files=() directories=()

  for file in /etc/inetd.conf /etc/xinetd.conf; do
    if [[ -e $file || -L $file ]]; then
      files+=("$file")
    fi
  done

  for directory in /etc/xinetd.d /etc/systemd; do
    if [[ -d $directory ]]; then
      directories+=("$directory")
    elif [[ -e $directory || -L $directory ]]; then
      incomplete=1
    fi
  done

  if (( ${#directories[@]} > 0 )); then
    scan_file=$(mktemp) || {
      cce_manual "$summary_key" /etc \
        '점검 목록을 저장할 임시 파일을 만들 수 없습니다.' manual_review_required
      return
    }

    if ! cce_cmd find -H "${directories[@]}" -type f -print0 >"$scan_file"; then
      incomplete=1
    fi

    while IFS= read -r -d '' file; do
      files+=("$file")
    done <"$scan_file"

    rm -f -- "$scan_file"
  fi

  for file in "${files[@]}"; do
    if [[ ! -f $file ]] || ! metadata=$(cce_file_stat "$file"); then
      incomplete=1
      cce_fact file.service_config.unverified "$file" "$expected" \
        '일반 파일의 소유자와 권한을 확인할 수 없음' manual
      continue
    fi

    read -r uid gid mode <<<"$metadata"
    if [[ ! $uid =~ ^[0-9]+$ || ! $mode =~ ^[0-7]{1,4}$ ]]; then
      incomplete=1
      cce_fact file.service_config.unverified "$file" "$expected" \
        '소유자 또는 권한 형식을 확인할 수 없음' manual
      continue
    fi

    (( checked += 1 ))
    if ! cce_mode_ok "$uid" "$mode" 0600 0; then
      (( failed += 1 ))
      cce_record file.service_config.permissions "$file" "$expected" \
        "UID $uid, GID $gid, 권한 $mode" fail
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
      "점검한 파일 ${checked}개. 전체 판정을 확정할 수 없습니다." manual_review_required
    return
  fi

  cce_fact "$summary_key" /etc "$expected" \
    "점검한 파일 ${checked}개, 취약 항목 0개" pass
  return 0
}

cce_run_check "$@"