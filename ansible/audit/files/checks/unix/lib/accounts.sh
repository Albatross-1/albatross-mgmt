# /etc/login.defs처럼 키와 값이 공백으로 구분된 파일에서 마지막 숫자 설정을 읽는다.
# 파일을 읽지 못하거나 값이 숫자가 아니면 호출자가 지정한 기본값을 출력한다.
cce_login_defs_number() {
    # 세 번째 인수에는 부호 없는 10진수 기본값을 받는다.
    (( $# == 3 )) && [[ $3 =~ ^[0-9]+$ ]] || return 1
    # 설정값을 못 읽은 상태에서 시작한다.
    local value=
    # 읽기 가능한 파일에서 키의 마지막 선언에 해당하는 두 번째 필드를 읽는다.
    if [[ -r $1 ]]; then
        # 키를 환경 변수로 전달하고 파일은 표준 입력으로 읽는다.
        value=$(CCE_LOGIN_DEFS_KEY=$2 awk '$1 == ENVIRON["CCE_LOGIN_DEFS_KEY"] { value = $2 } END { print value }' < "$1") || value=
    fi
    # 유효한 숫자가 없으면 운영체제별 기본값을 호출자로부터 받는다.
    [[ $value =~ ^[0-9]+$ ]] || value=$3
    # 선택된 숫자를 한 줄로 출력한다.
    printf '%s\n' "$value"
}

# passwd 레코드 등에서 읽은 셸 경로가 로그인 제외 대상 셸인지 확인한다.
cce_no_login_shell() {
    # 경로 끝의 이름을 기존 로컬 계정 분류 기준과 비교한다.
    case "${1-}" in
        # 로그인 차단 셸과 특수 시스템 계정용 명령을 제외한다.
        */nologin|*/false|*/sync|*/shutdown|*/halt) return 0 ;;
        # 빈 셸이나 나머지 경로는 호출자가 별도로 판정한다.
        *) return 1 ;;
    esac
}

# Linux getent로 NSS의 passwd 또는 group 데이터베이스를 읽는다.
# 키를 주면 해당 계정·그룹만, 키를 생략하면 열거 가능한 레코드를 조회한다.
cce_nss_records() {
    # passwd 또는 group과 선택적인 조회 키를 받는다.
    (( $# == 1 || $# == 2 )) && [[ $1 == passwd || $1 == group ]] || return 1
    # 단일 키 조회에는 비어 있지 않은 이름이나 숫자 ID가 필요하다.
    (( $# == 1 )) || [[ -n $2 ]] || return 1
    # getent의 종료 코드를 보관할 변수를 준비한다.
    local status=0
    # 조회 시간을 제한하고 키가 옵션으로 해석되지 않게 한다.
    cce_cmd getent -- "$@" || status=$?
    # 정상 조회는 0으로 반환하고 단일 키 미발견은 2로 구분한다.
    case $status in
        # 결과는 getent의 표준 출력 형식을 유지한다.
        0) return 0 ;;
        # 열거에서 발생한 오류는 계정 부재로 해석하지 않는다.
        2) if (( $# == 2 )); then return 2; fi ;;
    esac
    # 명령 오류, 시간 초과, 열거 불가를 호출자에게 알린다.
    return 1
}
