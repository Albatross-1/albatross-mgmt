#!/usr/bin/env bash

cce_title='U-24 사용자, 시스템 환경변수 파일 소유자 및 권한 설정'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux modes || exit 2

cce_check() {
  cce_root || return

  local summary_key='file.environment.summary'
  local expected='root 또는 해당 계정 소유, 그룹 및 기타 사용자 쓰기 권한 없음'
  local accounts account account_uid home name file target metadata uid gid mode
  local homes=0 checked=0 failed=0 incomplete=0
  local -a names=(
    .profile .kshrc .cshrc .bashrc .bash_profile .login .exrc .netrc
  )

  if ! accounts=$(cce_cmd getent passwd) || [[ -z $accounts ]]; then
    cce_manual "$summary_key" getent \
      '계정과 홈 디렉터리 목록을 확인할 수 없습니다.' manual_review_required
    return
  fi

  while IFS=: read -r account _ account_uid _ _ home _; do
    [[ $home == /* && -d $home ]] || continue
    (( homes += 1 ))

    for name in "${names[@]}"; do
      file="${home%/}/$name"
      [[ -e $file || -L $file ]] || continue

      if ! target=$(cce_cmd readlink -e -- "$file") ||
        [[ ! -f $target ]] ||
        ! metadata=$(cce_file_stat "$target"); then
        (( incomplete += 1 ))
        continue
      fi

      read -r uid gid mode <<<"$metadata"
      if [[ ! $account_uid =~ ^[0-9]+$ ||
            ! $uid =~ ^[0-9]+$ ||
            ! $mode =~ ^[0-7]{1,4}$ ]]; then
        (( incomplete += 1 ))
        continue
      fi

      (( checked += 1 ))
      if [[ $uid != 0 && $uid != "$account_uid" ]] ||
        (( (8#$mode & 0022) != 0 )); then
        (( failed += 1 ))
        cce_fact file.environment.permissions "$file" "$expected" \
          "계정 $account (UID $account_uid), 파일 소유 UID $uid, 권한 $mode" fail
      fi
    done
  done <<<"$accounts"

  if (( failed > 0 )); then
    cce_manual "$summary_key" /etc/passwd \
      "점검 ${checked}건 중 기준 위반 ${failed}건, 확인 불가 ${incomplete}건." \
      criteria_not_met
    return 1
  fi

  if (( incomplete > 0 || homes == 0 )); then
    cce_manual "$summary_key" /etc/passwd \
      "홈 경로가 있는 계정 ${homes}개, 점검 ${checked}건, 확인 불가 ${incomplete}건." \
      manual_review_required
    return
  fi

  cce_fact "$summary_key" /etc/passwd "$expected" \
    "홈 경로가 있는 계정 ${homes}개, 점검 ${checked}건, 기준 위반 0건" pass
  return 0
}

cce_run_check "$@"