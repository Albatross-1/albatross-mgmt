#!/usr/bin/env bash

cce_title='U-14 root 홈, 패스 디렉터리 권한 및 패스 설정'

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux modes accounts || exit 2

cce_check() {
  cce_root || return

  local passwd_entry root_home root_path
  local uid gid mode
  local -a path_dirs=()
  local index directory metadata
  local failed=false

  # root 계정의 홈 디렉터리 확인
  passwd_entry=$(cce_cmd getent passwd root) || {
    cce_manual account.root.home getent 'root 계정의 홈 디렉터리를 확인할 수 없습니다.' manual_review_required
    return
  }

  IFS=: read -r _ _ _ _ _ root_home _ <<<"$passwd_entry"

  if [[ -z $root_home || ! -d $root_home ]]; then
    cce_fact account.root.home /etc/passwd '존재하는 홈 디렉터리' "${root_home:-확인 불가}" fail
    failed=true
  else
    metadata=$(cce_file_stat "$root_home") || {
      cce_manual account.root.home "$root_home" 'root 홈 디렉터리의 소유자와 권한을 확인할 수 없습니다.' manual_review_required
      return
    }

    read -r uid gid mode <<<"$metadata"

    if cce_mode_ok "$uid" "$mode" 0755 0; then
      cce_fact account.root.home "$root_home" 'root 소유, 그룹 및 기타 사용자 쓰기 금지' "$metadata" pass
    else
      cce_fact account.root.home "$root_home" 'root 소유, 그룹 및 기타 사용자 쓰기 금지' "$metadata" fail
      failed=true
    fi
  fi

  # 로그인 셸이 적용한 root PATH 확인
  root_path=$(cce_cmd su - root -s /bin/sh -c 'printf "%s" "${PATH-}"') || {
    cce_manual path.root su 'root 로그인 PATH를 확인할 수 없습니다.' manual_review_required
    return
  }

  if [[ -z $root_path ]]; then
    cce_fact path.root 'root 로그인 환경' '현재 디렉터리가 포함되지 않은 PATH' 'PATH가 비어 있음' fail
    failed=true
  else
    IFS=: read -r -a path_dirs <<<"$root_path"

    # PATH 앞부분 또는 중간의 빈 항목은 현재 디렉터리를 의미한다.
    if [[ $root_path == :* || $root_path == *::* ]]; then
      cce_fact path.current_directory 'root PATH' '현재 디렉터리는 PATH 끝에만 허용' "$root_path" fail
      failed=true
    fi

    for index in "${!path_dirs[@]}"; do
      directory=${path_dirs[$index]}

      # "."은 PATH의 마지막 항목에만 허용한다.
      if [[ $directory == . ]]; then
        if (( index == ${#path_dirs[@]} - 1 )); then
          cce_fact path.current_directory 'root PATH' '현재 디렉터리는 PATH 끝에만 허용' "$root_path" pass
        else
          cce_fact path.current_directory 'root PATH' '현재 디렉터리는 PATH 끝에만 허용' "$root_path" fail
          failed=true
        fi
        continue
      fi

      # 끝의 빈 항목은 현재 디렉터리가 PATH 끝에 있는 경우로 처리한다.
      if [[ -z $directory ]]; then
        if (( index == ${#path_dirs[@]} - 1 )); then
          cce_fact path.current_directory 'root PATH' '현재 디렉터리는 PATH 끝에만 허용' "$root_path" pass
          continue
        fi

        cce_fact path.current_directory 'root PATH' '현재 디렉터리는 PATH 끝에만 허용' "$root_path" fail
        failed=true
        continue
      fi

      if [[ $directory != /* ]]; then
        cce_fact path.directory "$directory" '절대 경로이며 root 소유, 그룹 및 기타 사용자 쓰기 금지' '상대 경로' fail
        failed=true
        continue
      fi

      if [[ ! -d $directory ]]; then
        cce_fact path.directory "$directory" '존재하는 디렉터리이며 root 소유, 그룹 및 기타 사용자 쓰기 금지' '디렉터리가 없거나 접근할 수 없음' fail
        failed=true
        continue
      fi

      metadata=$(cce_file_stat "$directory") || {
        cce_manual path.directory "$directory" 'PATH 디렉터리의 소유자와 권한을 확인할 수 없습니다.' manual_review_required
        return
      }

      read -r uid gid mode <<<"$metadata"

      if cce_mode_ok "$uid" "$mode" 0755 0; then
        cce_fact path.directory "$directory" 'root 소유, 그룹 및 기타 사용자 쓰기 금지' "$metadata" pass
      else
        cce_fact path.directory "$directory" 'root 소유, 그룹 및 기타 사용자 쓰기 금지' "$metadata" fail
        failed=true
      fi
    done
  fi

  [[ $failed == false ]]
}

cce_run_check