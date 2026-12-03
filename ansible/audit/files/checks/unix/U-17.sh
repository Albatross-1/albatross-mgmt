#!/usr/bin/env bash

cce_title='U-17 시스템 시작 스크립트 권한 설정'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux modes || exit 2

cce_check() {
  cce_root || return

  local expected='root 소유, 기타 사용자 쓰기 권한 없음'
  local directory scan_file entry target metadata uid gid mode
  local checked=0 failed=0 incomplete=0
  local -a roots=()
  local -A seen=()

  for directory in /etc/systemd/system /etc/rc.d /etc/init.d /etc/rc[0-6S].d; do
    [[ -d $directory ]] && roots+=("$directory")
  done

  if (( ${#roots[@]} == 0 )); then
    cce_manual file.startup.permissions /etc \
      '점검할 시스템 시작 스크립트 경로를 찾을 수 없습니다.' manual_review_required
    return
  fi

  scan_file=$(mktemp) || {
    cce_manual file.startup.permissions /etc \
      '점검 목록을 저장할 임시 파일을 만들 수 없습니다.' manual_review_required
    return
  }

  if ! cce_cmd find -H "${roots[@]}" \( -type f -o -type l \) -print0 >"$scan_file"; then
    incomplete=1
  fi

  while IFS= read -r -d '' entry; do
    if ! target=$(cce_cmd readlink -e -- "$entry"); then
      incomplete=1
      cce_fact file.startup.unverified "$entry" "$expected" \
        '실제 대상 경로를 확인할 수 없음' manual
      continue
    fi

    # systemd에서 /dev/null로 연결된 유닛은 마스킹된 상태다.
    if [[ $entry == /etc/systemd/system/* && $target == /dev/null ]]; then
      continue
    fi

    if [[ ! -f $target ]]; then
      incomplete=1
      cce_fact file.startup.unverified "$entry" "$expected" \
        '대상이 일반 파일이 아님' manual
      continue
    fi

    [[ ${seen[$target]+yes} ]] && continue
    seen["$target"]=1

    if ! metadata=$(cce_file_stat "$target"); then
      incomplete=1
      cce_fact file.startup.unverified "$target" "$expected" \
        '소유자와 권한을 읽을 수 없음' manual
      continue
    fi

    read -r uid gid mode <<<"$metadata"
    if [[ ! $uid =~ ^[0-9]+$ || ! $mode =~ ^[0-7]{1,4}$ ]]; then
      incomplete=1
      cce_fact file.startup.unverified "$target" "$expected" \
        '소유자 또는 권한 형식을 확인할 수 없음' manual
      continue
    fi

    (( checked += 1 ))
    if [[ $uid != 0 ]] || (( (8#$mode & 0002) != 0 )); then
      cce_fact file.startup.permissions "$target" "$expected" \
        "UID $uid, GID $gid, 권한 $mode" fail
      (( failed += 1 ))
    fi
  done <"$scan_file"

  rm -f -- "$scan_file"

  if (( failed > 0 )); then
    return 1
  fi

  if (( incomplete || checked == 0 )); then
    cce_manual file.startup.permissions /etc \
      "점검한 파일 ${checked}개. 전체 판정을 확정할 수 없습니다." manual_review_required
    return
  fi

  cce_fact file.startup.permissions /etc "$expected" \
    "점검한 파일 ${checked}개, 취약 항목 0개" pass
  return 0
}

cce_run_check "$@"