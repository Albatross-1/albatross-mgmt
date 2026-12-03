#!/usr/bin/env bash
# /check/U-12.sh
# U-12 세션 종료 시간 설정
#
# 로그인해 놓고 자리를 비우면 다른 사람이 쓸 수 있어서
#               일정 시간 아무것도 안 하면 자동으로 로그아웃되는지 확인.
# [양호] bash/sh: TMOUT=1~600(초) 와 export,  csh 가 설치돼 있으면 autologout=1~10(분)
# [직접 확인] 값이 서로 다름, 해석 불가, export 없음, 개인 설정에서 더 길게 바꿈
# [실행] sudo bash check/U-12.sh      (확인만 하고 아무것도 바꾸지 않음)
# [종료 코드] 0=양호  1=취약  2=사람이 직접 확인해야 함

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux accounts || exit 2

cce_title='세션 종료 시간 설정'
ETC=${ETC_DIR:-/etc}
CSH_LIST=${CSH_PATHS:-"/bin/csh /usr/bin/csh /bin/tcsh /usr/bin/tcsh"}

add() { printf -v "$1" '%s' "${!1:+${!1},}$2"; }

# 파일에서 TMOUT= 뒤의 값을 모두 찾음 (주석은 무시 처리)
tmout_values() {
    awk '{ sub(/(^|[[:space:]])#.*/, "") }
        { s=$0; while (match(s, /(^|[;&|[:space:]])TMOUT=[^;&|[:space:]]*/)) {
              v=substr(s, RSTART, RLENGTH); sub(/.*TMOUT=/, "", v); gsub(/["\047]/, "", v)
              print (v=="" ? "empty" : v); s=substr(s, RSTART+RLENGTH) } }' "$1"
}
# csh 설정 파일에서 autologout 값 찾기
csh_values() {
    awk '{ sub(/#.*/, "") }
        match($0, /(^|[;[:space:]])set[[:space:]]+(-r[[:space:]]+)?autologout[[:space:]]*=[[:space:]]*\(?[[:space:]]*[^[:space:];)]*/) {
            v=substr($0, RSTART, RLENGTH); sub(/.*=[[:space:]]*\(?[[:space:]]*/, "", v); gsub(/["\047]/, "", v)
            print (v=="" ? "empty" : v) }' "$1"
}
# 값이 1 이상이고 상한 이하인 숫자인지
valid() { [[ $1 =~ ^[0-9]{1,6}$ ]] && (( 10#$1 >= 1 && 10#$1 <= $2 )); }

# 찾은 값들("파일=값")을 모아 판정. 사용: judge 이름 상한 설명 값...
judge() {
    local key=$1 max=$2 expected=$3 item value good= over= odd=
    shift 3
    for item in "$@"; do
        value=${item##*=}
        if valid "$value" "$max"; then add good "$item"
        elif [[ $value =~ ^[0-9]+$ ]]; then add over "$item"
        else add odd "$item"; fi
    done
    JUDGE=pass
    if (( $# == 0 )); then JUDGE=fail; cce_record "$key" "$ETC" "$expected" '설정 없음' fail
    elif [[ -z $good$odd ]]; then JUDGE=fail; cce_record "$key" "$ETC" "$expected" "기준 초과 또는 0: $over" fail
    elif [[ -n $over$odd ]]; then
        JUDGE=manual; cce_record "$key" "$ETC" "$expected" "적용 값 확인 필요: $good${good:+,}$over${over:+,}$odd" manual
    else cce_record "$key" "$ETC" "$expected" "$good" pass; fi
}

# 점검 1: 모든 사용자에게 적용되는 bash/sh 설정
check_sh() {
    local file value exported=0
    local -a items=()
    for file in "$ETC/profile" "$ETC"/profile.d/*.sh "$ETC/bashrc" "$ETC/bash.bashrc"; do
        [[ -f $file ]] || continue
        while IFS= read -r value; do
            [[ -z $value ]] || items+=("${file#"$ETC"/}=$value")
        done < <(tmout_values "$file")
        # export 는 "다른 프로그램에도 이 값을 알려 줘" 라는 뜻
        if awk '{ sub(/(^|[[:space:]])#.*/, "") }
                /(^|[;[:space:]])(export|(declare|typeset)[[:space:]]+-[a-zA-Z]*x[a-zA-Z]*)[[:space:]]([^;]*[[:space:]])?TMOUT([=;[:space:]]|$)/ { f=1 }
                END { exit !f }' "$file"; then exported=1; fi
    done
    judge session.tmout 600 'TMOUT 1~600' "${items[@]}"
    if [[ $JUDGE == pass ]] && (( exported == 0 )); then
        cce_record session.export "$ETC/profile" 'export TMOUT' 'export 없음' manual
    fi
}

# 점검 2: csh 설정 (csh 가 설치된 경우만)
check_csh() {
    local file value installed=0
    local -a items=()
    for file in $CSH_LIST; do [[ ! -x $file ]] || installed=1; done
    if (( installed == 0 )); then
        cce_record session.autologout 'csh/tcsh' '설치 시 autologout 1~10' 'csh 미설치로 해당 없음' pass
        return
    fi
    for file in "$ETC/csh.cshrc" "$ETC/csh.login" "$ETC"/profile.d/*.csh; do
        [[ -f $file ]] || continue
        while IFS= read -r value; do
            [[ -z $value ]] || items+=("${file#"$ETC"/}=$value")
        done < <(csh_values "$file")
    done
    judge session.autologout 10 'autologout 1~10(분)' "${items[@]}"
}

# 점검 3: 개인 설정 파일에서 시간을 늘려 놓지 않았는지
check_user_files() {
    local x home shell file value bad=
    [[ -r $ETC/passwd ]] || return 0
    while IFS=: read -r x x x x x home shell; do
        [[ -n $home && $home != / ]] && ! cce_no_login_shell "$shell" || continue
        for file in "$home/.profile" "$home/.bash_profile" "$home/.bash_login" "$home/.bashrc" "$home/.kshrc"; do
            [[ -f $file ]] || continue
            while IFS= read -r value; do
                [[ -z $value ]] || valid "$value" 600 || add bad "$file=$value"
            done < <(tmout_values "$file")
        done
    done < "$ETC/passwd"
    [[ -z $bad ]] || cce_record session.user_override '사용자 설정 파일' 'TMOUT 을 늘리지 않음' "$bad" manual
}

cce_check() {
    cce_root || return
    if [[ ! -r $ETC/profile ]]; then
        cce_record file.profile "$ETC/profile" '읽기 가능' '파일 없음 또는 읽을 수 없음' manual
        return
    fi
    check_sh
    check_csh
    check_user_files
}

cce_run_check "$@"
