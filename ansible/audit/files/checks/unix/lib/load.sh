# 지정된 이름에 따라 check/cce_result.sh와 check/lib/의 공통 함수를 불러온다.
cce_load_libraries() {
    # load.sh의 위치를 기준으로 공통 파일의 경로를 찾는다.
    local directory=${BASH_SOURCE[0]%/*} name path
    # 점검 스크립트가 넘긴 이름들을 인수 순서대로 처리한다.
    for name; do
        # 알려진 라이브러리 이름만 파일 경로로 변환한다.
        case $name in
            # 보고서 출력 함수는 check 디렉터리에 있다.
            result) path=$directory/../cce_result.sh ;;
            # 나머지 공통 함수 파일은 load.sh와 같은 디렉터리에 있다.
            linux|config|accounts|net|ip|modes|ftp|snmp) path=$directory/$name.sh ;;
            # 등록되지 않은 이름에는 파일 경로를 지정하지 않는다.
            *)
                # 지원하지 않는 이름을 표준 오류로 알려 준다.
                printf '알 수 없는 CCE 라이브러리: %s\n' "$name" >&2
                # 라이브러리 호출 오류를 점검 스크립트에 반환한다.
                return 2
                ;;
        esac
        # 공통 함수를 현재 셸에 불러오고 실패하면 즉시 중단한다.
        source "$path" || return 2
    done
}

# 이 파일을 불러온 점검 스크립트의 라이브러리 인수를 전달한다.
cce_load_libraries "$@"
