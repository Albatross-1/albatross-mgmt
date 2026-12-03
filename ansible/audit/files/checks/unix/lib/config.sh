# 인수로 받은 설정 한 줄을 토큰으로 나눠 cce_tokens에 담는다.
# 따옴표와 이스케이프를 해석하되 입력을 셸 명령으로 실행하지 않는다.
cce_words() {
    # 남은 입력과 현재 토큰을 저장할 변수를 준비한다.
    local rest=$1 token value
    # 큰따옴표, 작은따옴표, 따옴표 없는 토큰의 패턴을 정의한다.
    local double='^"(([^"\\]|\\.)*)"' single="^'(([^'\\\\]|\\\\.)*)'" bare='^([^[:space:]\\]|\\.)+'
    # 이전 호출에서 남은 토큰을 비운다.
    cce_tokens=()
    # 입력 끝이나 주석을 만날 때까지 토큰을 하나씩 소비한다.
    while :; do
        # 다음 토큰 앞의 공백을 제거한다.
        rest=${rest#"${rest%%[![:space:]]*}"}
        # 남은 입력이 없거나 주석이 시작되면 토큰 수집을 끝낸다.
        [[ -n $rest && $rest != \#* ]] || break
        # 따옴표로 감싼 토큰을 먼저 찾는다.
        if [[ $rest =~ $double || $rest =~ $single ]]; then
            # 따옴표를 포함한 전체 일치를 소비할 범위로 기억한다.
            token=${BASH_REMATCH[0]}
            # 따옴표 안쪽 값만 꺼낸다.
            value=${BASH_REMATCH[1]}
        # 닫히지 않은 따옴표로 시작하는 입력은 일반 토큰으로 허용하지 않는다.
        elif [[ $rest != [\"\']* && $rest =~ $bare ]]; then
            # 공백 전까지 일치한 전체 토큰을 가져온다.
            token=${BASH_REMATCH[0]}
            # 따옴표 없는 토큰은 일치한 내용 전체가 값이다.
            value=$token
        else
            # 지원하는 패턴에 맞지 않으면 파싱에 실패한다.
            return 1
        fi
        # 방금 읽은 토큰을 남은 입력에서 제거한다.
        rest=${rest#"$token"}
        # 이스케이프를 풀어 쌓을 문자열을 초기화한다.
        token=
        # 역슬래시가 남아 있는 동안 이스케이프를 하나씩 해석한다.
        while [[ $value == *\\* ]]; do
            # 첫 역슬래시 앞까지의 일반 문자를 붙인다.
            token+=${value%%\\*}
            # 방금 처리한 부분과 역슬래시를 값에서 제거한다.
            value=${value#*\\}
            # 역슬래시 바로 뒤의 문자를 붙인다.
            token+=${value:0:1}
            # 처리한 문자를 소비하고 나머지 값으로 이어간다.
            value=${value:1}
        done
        # 이스케이프가 남지 않은 뒷부분까지 붙여 결과에 담는다.
        cce_tokens+=("$token$value")
    done
}

# 인수로 받은 절대 경로 패턴을 파일시스템에서 펼쳐 정렬된 경로를 cce_paths에 담는다.
cce_glob() {
    # 검색 패턴과 현재 일치 경로를 받을 변수를 준비한다.
    local pattern=$1 path
    # 상대 경로와 줄바꿈이 포함된 패턴은 받지 않는다.
    [[ $pattern == /* && $pattern != *$'\n'* ]] || return 1
    # 경로 배열을 비워 이번 결과만 남긴다.
    cce_paths=()
    # 일치 결과를 경로 단위로 읽으며 공백과 역슬래시를 보존한다.
    while IFS= read -r path; do
        # 빈 결과를 제외하고 경로를 추가한다.
        [[ -n $path ]] && cce_paths+=("$path")
    # compgen 결과를 로캘에 상관없이 같은 순서로 정렬한다.
    done < <(LC_ALL=C compgen -G "$pattern" | LC_ALL=C sort)
}

# /proc/PID/cmdline에서 지정한 프로세스의 실행 인자를 읽어 cce_args에 담는다.
cce_proc_args() {
    # PID로 실행 인자 파일의 경로를 만든다.
    local file=/proc/$1/cmdline
    # 읽을 수 있는 파일에서 NUL로 구분된 인자를 읽고 배열이 비어 있으면 실패한다.
    [[ -r $file ]] && mapfile -d '' -t cce_args < "$file" && (( ${#cce_args[@]} ))
}

# /proc/PID/environ에서 요청한 환경 변수 하나의 값을 찾아 출력한다.
cce_proc_env() {
    # PID로 환경 파일의 경로를 만들고 레코드 변수를 준비한다.
    local file=/proc/$1/environ entry
    # 환경 파일에 읽기 권한이 없으면 실패한다.
    [[ -r $file ]] || return 1
    # NUL로 구분된 환경 레코드를 하나씩 읽는다.
    while IFS= read -r -d '' entry; do
        # 요청한 변수 이름과 등호로 시작하는 레코드를 찾는다.
        if [[ $entry == "$2="* ]]; then
            # 첫 등호 뒤의 값만 출력한다.
            printf '%s\n' "${entry#*=}"
            # 값을 찾았으므로 더 읽지 않는다.
            return
        fi
    # 지정한 프로세스의 환경 파일을 루프 입력으로 사용한다.
    done < "$file"
    # 환경 파일을 읽었지만 해당 변수가 없으면 출력 없이 성공한다.
    return 0
}

# 인수 목록에서 요청한 옵션의 값을 찾아 cce_values에 담는다.
# 옵션과 값이 떨어진 형식과 붙어 있는 형식을 처리한다.
cce_options() {
    # 찾을 옵션 이름을 저장한다.
    local flag=$1
    # 옵션 이름을 제외한 나머지를 검색할 목록으로 삼는다.
    shift
    # 이전 호출에서 수집한 값을 비운다.
    cce_values=()
    # 남은 인수가 없을 때까지 앞으로 이동한다.
    while (( $# )); do
        # 현재 인수가 찾는 옵션과 일치하는지 확인한다.
        case "$1" in
            # 옵션이 단독으로 나오면 다음 인수가 필수이며 그 값을 하나 더 소비한다.
            "$flag") (( $# >= 2 )) || return 1; cce_values+=("$2"); shift ;;
            # 옵션에 값이 붙어 있으면 옵션 접두사만 잘라 값을 저장한다.
            "$flag"*) cce_values+=("${1#"$flag"}") ;;
        esac
        # 다음 인수로 이동한다.
        shift
    done
}

# U-07.conf처럼 키와 값이 공백으로 구분된 정책 파일에서 지정한 키의 값을 출력한다.
# 주석을 제외하고 두 번째 필드만 파일 순서대로 읽는다.
cce_config_word_values() {
    # 파일 경로와 비어 있지 않은 키를 하나씩 받는다.
    (( $# == 2 )) && [[ -n $2 ]] || return 1
    # 선택 정책 파일을 읽을 수 없으면 지정된 값이 없는 것으로 처리한다.
    [[ -r $1 ]] || return 0
    # 파일 경로를 awk 인수로 해석하지 않도록 표준 입력으로 전달한다.
    CCE_CONFIG_KEY=$2 awk '
        # CRLF 끝의 CR과 주석 뒤를 제거한다.
        { sub(/\r$/, ""); sub(/#.*/, "") }
        # 키가 일치하고 값이 있을 때 두 번째 필드를 출력한다.
        ($1 "") == (ENVIRON["CCE_CONFIG_KEY"] "") && NF >= 2 { print $2 }
    ' < "$1"
}
