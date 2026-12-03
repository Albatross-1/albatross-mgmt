# 인수로 받은 SNMP 보안 수준을 auth, priv, noauth 중 하나로 통일해 REPLY에 담는다.
snmp_level() {
    # 대소문자를 무시하고 지원하는 보안 수준의 이름을 비교한다.
    case "${1,,}" in
        # 인증만 필요한 표기를 auth로 통일한다.
        auth|authnopriv) REPLY=auth ;;
        # 인증과 암호화가 모두 필요한 표기를 priv로 통일한다.
        priv|authpriv) REPLY=priv ;;
        # 인증을 요구하지 않는 표기를 noauth로 통일한다.
        noauth|noauthnopriv) REPLY=noauth ;;
        # 알 수 없는 보안 수준은 파싱에 실패한다.
        *) return 1 ;;
    esac
}

# snmpd 설정에서 분리한 사용자 규칙을 받아 사용자 이름과 보안 수준을 모은다.
# 보고서 근거에 사용할 설정 파일 경로와 줄 번호도 함께 보관한다.
snmp_user() {
    # 설정의 출처를 저장하고 보안 모델을 받을 변수를 준비한다.
    local source=$1 model
    # 출처 인수를 빼면 사용자 규칙의 인수만 남는다.
    shift
    # 두 번째 인수에서 -s 옵션의 보안 모델 후보를 가져온다.
    model=${2-}
    # -s usm이 있으면 옵션 두 요소를 소비한다.
    if [[ ${1-} == -s && ${model,,} == usm ]]; then shift 2; fi
    # 사용자 이름이 비어 있거나 옵션처럼 시작하면 파싱을 중단한다.
    [[ -n ${1-} && $1 != -* ]] || return 1
    # 보안 수준을 통일하고 해석할 수 없는 값에는 auth를 사용한다.
    snmp_level "${2-}" || REPLY=auth
    # 접근 대상 사용자 이름을 저장한다.
    snmp_users+=("$1")
    # 이 사용자에게 적용할 보안 수준을 저장한다.
    snmp_levels+=("$REPLY")
    # 사용자 규칙을 읽은 설정 경로와 줄 번호를 저장한다.
    snmp_user_sources+=("$source")
}

# SNMP 설정에서 읽은 access와 group 규칙을 대조한다.
# v1·v2c 사용 근거와 USM 사용자별 보안 수준을 모은다.
snmp_access_rules() {
    # 접근 규칙과 그룹의 인덱스 및 비교 필드를 준비한다.
    local index group model level item
    # 수집한 access 항목을 인덱스별로 처리한다.
    for index in "${!snmp_access_group[@]}"; do
        # 현재 접근 규칙의 그룹 이름을 읽는다.
        group=${snmp_access_group[index]}
        # 비교 전에 접근 규칙의 보안 모델을 소문자로 통일한다.
        model=${snmp_access_model[index],,}
        # 접근 규칙의 보안 수준도 소문자로 통일한다.
        level=${snmp_access_level[index],,}
        # access 규칙이 구버전 모델을 직접 지정했는지 확인한다.
        case $model in
            # v1 또는 v2c를 지정한 설정 위치를 구버전 근거에 추가한다.
            v1|v2c) snmp_legacy+=("${snmp_access_source[index]}") ;;
        esac
        # 현재 access 규칙과 연결할 group 항목을 찾는다.
        for item in "${!snmp_group_name[@]}"; do
            # 같은 이름으로 정의된 그룹만 비교한다.
            [[ $group == "${snmp_group_name[item]}" ]] || continue
            # any 규칙이거나 access와 group의 보안 모델이 같아야 한다.
            [[ $model == any || $model == "${snmp_group_model[item]}" ]] || continue
            # 일치한 그룹의 보안 모델에 따라 사용자 정보를 처리한다.
            case "${snmp_group_model[item]}" in
                # v1과 v2c는 USM 사용자 목록에 추가하지 않는다.
                v1|v2c) ;;
                # USM 모델이면 인증·암호화 수준을 사용자에 연결한다.
                usm)
                    # access의 보안 수준을 해석하고 알 수 없는 값이면 중단한다.
                    snmp_level "$level" || return 1
                    # group에서 연결한 USM 사용자를 저장한다.
                    snmp_users+=("${snmp_group_user[item]}")
                    # 사용자에 적용되는 접근 보안 수준을 저장한다.
                    snmp_levels+=("$REPLY")
                    # 보안 수준을 결정한 access 규칙의 파일과 줄 번호를 남긴다.
                    snmp_user_sources+=("${snmp_access_source[index]}")
                    ;;
                # 해석 범위를 벗어난 그룹 모델을 만나면 중단한다.
                *) return 1 ;;
            esac
        done
    done
}

# 지정된 Net-SNMP 설정 파일과 포함 파일에서 접속 규칙을 읽는다.
# 커뮤니티, 접근 그룹, 사용자와 인증·암호화 설정의 출처를 수집한다.
snmp_read_file() {
    # 파일 경로와 재귀 깊이, 현재 줄, 추출할 설정 필드의 변수를 선언한다.
    local file=$1 depth=$2 line number=0 directive source pattern child field auth privacy keys user
    # 설정 값과 포함 파일 경로를 담을 배열을 준비한다.
    local -a args children
    # 포함 깊이와 파일의 읽기 가능 여부를 먼저 확인한다.
    (( depth < 32 )) && cce_check_file "$file" || return 1
    # 개행이 없는 마지막 줄까지 설정 파일의 모든 줄을 읽는다.
    while IFS= read -r line || [[ -n $line ]]; do
        # 근거 위치에 사용할 파일 내 줄 번호를 증가시킨다.
        number=$((number+1))
        # 설정 한 줄을 지시어와 값 토큰으로 나눈다.
        cce_words "$line" || return 1
        # 빈 줄이나 주석은 토큰이 없으므로 건너뛴다.
        (( ${#cce_tokens[@]} )) || continue
        # 비교할 지시어 이름을 소문자로 만든다.
        directive=${cce_tokens[0],,}
        # 근거에 쓸 파일 경로와 줄 번호를 함께 저장한다.
        source=$file:$number
        # 첫 토큰인 지시어를 빼고 값만 배열에 담는다.
        args=("${cce_tokens[@]:1}")
        # 지시어 종류에 따라 필요한 값을 수집한다.
        case $directive in
            # includeFile과 includeDir는 대상 파일을 찾아 재귀적으로 읽는다.
            includefile|includedir)
                # 경로 인수가 정확히 하나 있는지 확인한다.
                (( ${#args[@]} == 1 )) || return 1
                # 지시어가 가리키는 파일 또는 디렉터리 경로를 읽는다.
                pattern=${args[0]}
                # 디렉터리 포함은 내부의 .conf 파일을 찾는 패턴으로 바꾼다.
                [[ $directive != includedir ]] || pattern+=/*.conf
                # 절대 경로 패턴에 일치하는 파일을 찾는다.
                cce_glob "$pattern" || return 1
                # 재귀 호출에 앞서 포함 대상 목록을 지역 배열에 복사한다.
                children=("${cce_paths[@]}")
                # 명시한 includeFile 대상이 존재하지 않으면 실패한다.
                if [[ $directive == includefile ]] && (( ${#children[@]} == 0 )); then return 1; fi
                # 일치한 포함 파일을 하나씩 처리한다.
                for child in "${children[@]}"; do
                    # 포함 깊이를 늘리고 각 파일의 내용을 읽는다.
                    snmp_read_file "$child" "$((depth+1))" || return 1
                done
                ;;
            # 처리할 수 없는 포함 지시어나 애플리케이션별 섹션을 만나면 중단한다.
            include*|\[*) return 1 ;;
            # persistentDir는 영속 설정 파일을 찾을 디렉터리를 지정한다.
            persistentdir)
                # 인수가 절대 경로 하나인지 확인한다.
                [[ ${args[0]-} == /* && ${#args[@]} == 1 ]] || return 1
                # 영속 설정 디렉터리 목록에 지정된 위치를 추가한다.
                snmp_persistent+=("${args[0]}")
                ;;
            # IPv4·IPv6 커뮤니티 지시어에서 문자열과 접속 출발지를 읽는다.
            rocommunity|rwcommunity|rocommunity6|rwcommunity6|authcommunity)
                # authCommunity의 첫 값은 접근 유형이므로 제거한다.
                if [[ $directive == authcommunity ]]; then args=("${args[@]:1}"); fi
                # 커뮤니티 문자열이 비어 있으면 잘못된 설정으로 처리한다.
                [[ -n ${args[0]-} ]] || return 1
                # 복잡도 점검에서 비교할 커뮤니티 문자열을 보관한다.
                snmp_secrets+=("${args[0]}")
                # 접속 출발지를 저장하고 생략됐으면 default로 처리한다.
                snmp_hosts+=("${args[1]:-default}")
                # 이 커뮤니티 규칙을 읽은 설정 위치를 기록한다.
                snmp_community_sources+=("$source")
                ;;
            # com2sec 계열 지시어에서 보안 이름에 연결된 커뮤니티를 읽는다.
            com2sec|com2sec6)
                # 별도 컨텍스트를 지정하는 -Cn 옵션과 값을 건너뛴다.
                if [[ ${args[0]-} == -Cn ]]; then args=("${args[@]:2}"); fi
                # 보안 이름, 출발지, 커뮤니티 문자열이 모두 있는지 확인한다.
                (( ${#args[@]} == 3 )) || return 1
                # 세 번째 값의 커뮤니티 문자열을 저장한다.
                snmp_secrets+=("${args[2]}")
                # 두 번째 값의 접속 출발지를 저장한다.
                snmp_hosts+=("${args[1]}")
                # com2sec 규칙을 읽은 설정 위치를 기록한다.
                snmp_community_sources+=("$source")
                ;;
            # 읽기·쓰기·인증 사용자 지시어는 사용자 규칙으로 처리한다.
            rouser|rwuser|authuser)
                # authUser의 첫 값인 접근 유형을 제거한다.
                if [[ $directive == authuser ]]; then args=("${args[@]:1}"); fi
                # 사용자 이름과 보안 수준을 읽고 출처를 함께 보관한다.
                snmp_user "$source" "${args[@]}" || return 1
                ;;
            # group 지시어에서 그룹 이름과 보안 모델, 사용자를 연결한다.
            group)
                # 그룹 정의에 필요한 인수가 정확히 세 개인지 확인한다.
                (( ${#args[@]} == 3 )) || return 1
                # 그룹이 v1 또는 v2c를 쓰면 설정 위치를 구버전 근거에 추가한다.
                case "${args[1],,}" in v1|v2c) snmp_legacy+=("$source") ;; esac
                # 접근 규칙과 대조할 그룹 이름을 저장한다.
                snmp_group_name+=("${args[0]}")
                # 그룹에 지정한 보안 모델은 소문자로 통일해 저장한다.
                snmp_group_model+=("${args[1],,}")
                # 보안 모델에 연결된 이름을 저장한다.
                snmp_group_user+=("${args[2]}")
                ;;
            # access 지시어에서 그룹에 적용되는 보안 수준을 확인한다.
            access)
                # 접근 규칙에 필요한 인수 여덟 개가 모두 있는지 확인한다.
                (( ${#args[@]} == 8 )) || return 1
                # 읽기·쓰기·알림 뷰가 모두 none이면 접근을 허용하지 않으므로 건너뛴다.
                [[ ${args[*]:5} != 'none none none' ]] || continue
                # 규칙이 적용될 그룹 이름을 저장한다.
                snmp_access_group+=("${args[0]}")
                # 규칙에서 지정한 보안 모델을 저장한다.
                snmp_access_model+=("${args[2]}")
                # 그룹에 요구되는 보안 수준을 저장한다.
                snmp_access_level+=("${args[3]}")
                # 현재 접근 규칙을 읽은 설정 위치를 기록한다.
                snmp_access_source+=("$source")
                ;;
            # createUser 지시어에서 사용자와 인증·암호화 정보를 읽는다.
            createuser)
                # -e로 지정한 엔진 ID와 옵션을 건너뛴다.
                if [[ ${args[0]-} == -e ]]; then args=("${args[@]:2}"); fi
                # 사용자 이름, 인증 방식, 인증 값이 있는지 확인한다.
                (( ${#args[@]} >= 3 )) || return 1
                # createUser가 정의하는 사용자 이름을 읽는다.
                user=${args[0]}
                # 복잡도 판단에 사용할 인증 값을 읽는다.
                auth=${args[2]}
                # 암호화 값을 읽고 생략됐으면 인증 값을 사용한다.
                privacy=${args[4]-$auth}
                # 이 설정에 암호 대신 직접 지정한 키가 있는지 추적한다.
                keys=false
                # 사용자 이름 뒤의 인수에서 키 지정 옵션을 찾는다.
                for field in "${args[@]:1}"; do
                    # -l 또는 -m이 있으면 원본 암호를 직접 확인할 수 없는 키로 표시한다.
                    case $field in -l|-m) keys=true ;; esac
                done
                # 사용자 생성 설정의 사용자 이름을 저장한다.
                snmp_creators+=("$user")
                # 인증 값을 민감 정보 비교용 배열에 담는다.
                snmp_auth+=("$auth")
                # 암호화 값을 민감 정보 비교용 배열에 담는다.
                snmp_priv+=("$privacy")
                # 암호화 프로토콜이 지정됐는지 판단할 인수를 저장한다.
                snmp_has_priv+=("${args[3]-}")
                # 직접 지정된 키 옵션을 발견했는지 저장한다.
                snmp_keys+=("$keys")
                # 해당 사용자 생성 설정의 파일 경로와 줄 번호를 기록한다.
                snmp_creation_sources+=("$source")
                ;;
            # 지원 범위 밖의 접근 제어 지시어가 있으면 파싱에 실패한다.
            authgroup|authaccess|setaccess|vacmgroup|vacmaccess) return 1 ;;
        esac
    # 현재 설정 파일을 줄 읽기 루프에 넘긴다.
    done < "$file"
}

# /proc/PID/cmdline과 environ에서 실행 중인 snmpd의 설정 경로를 찾는다.
# 명시 경로, 기본 경로, 영속 설정의 파일을 읽고 접근 규칙을 연결한다.
snmp_config() {
    # PID와 실행 인수, 설정 경로, 환경 변수에 사용할 변수를 준비한다.
    local pid=$1 arg path directory home locations persistent_file persistent_dir value no_default=false
    # 후보 디렉터리와 파일 배열, Net-SNMP 설정 파일 이름 목록을 준비한다.
    local -a directories=() files=() explicit=() names=(snmp.conf snmp.local.conf snmpd.conf snmpd.local.conf)
    # 중복으로 읽은 파일을 건너뛰도록 경로 집합을 초기화한다.
    local -A seen=()
    # 프로세스의 실제 실행 인자를 읽는다.
    cce_proc_args "$pid" || return 1
    # 실행 파일 이름을 빼고 snmpd 옵션을 확인한다.
    for arg in "${cce_args[@]:1}"; do
        # 설정 파일을 찾는 방식에 영향을 주는 인수를 분류한다.
        case $arg in
            # -C가 있으면 기본 설정 파일을 읽지 않도록 표시한다.
            -C) no_default=true ;;
            # 이 조회에서 해석할 수 없는 긴 옵션과 -n 옵션은 거부한다.
            --*|-n*) return 1 ;;
        esac
    done
    # -c 옵션에서 명시한 설정 경로를 꺼낸다.
    cce_options -c "${cce_args[@]:1}" || return 1
    # -c 옵션이 여러 번 나오면 각 값을 따로 읽는다.
    for value in "${cce_values[@]}"; do
        # 한 옵션에 쉼표로 연결된 설정 경로를 파일별로 분리한다.
        IFS=, read -ra files <<< "$value"
        # 명시 설정 파일 목록에 경로를 추가한다.
        explicit+=("${files[@]}")
    done
    # 명시된 파일은 기본 설정에 앞서 읽는다.
    for path in "${explicit[@]}"; do
        # 명시 경로는 절대 경로여야 하며 파일을 읽을 수 있어야 한다.
        [[ $path == /* ]] && snmp_read_file "$path" 0 || return 1
        # 나중에 기본 설정에서 같은 경로를 만나면 건너뛸 수 있게 기록한다.
        seen[$path]=1
    done
    # -C로 기본 경로 읽기를 건너뛰는지 확인한다.
    if [[ $no_default == true ]]; then
        # 명시 설정이 하나라도 있으면 읽은 access와 group 규칙을 대조한다.
        (( ${#explicit[@]} )) && snmp_access_rules
        # -C이면 명시 설정 처리 결과를 그대로 반환한다.
        return
    fi

    # 프로세스 환경에서 SNMPCONFPATH로 지정한 설정 검색 경로를 읽는다.
    locations=$(cce_proc_env "$pid" SNMPCONFPATH) || return 1
    # 사용자 설정을 찾는 데 사용할 프로세스의 HOME을 읽는다.
    home=$(cce_proc_env "$pid" HOME) || return 1
    # SNMP_PERSISTENT_DIR에 지정된 영속 설정 디렉터리를 확인한다.
    persistent_dir=$(cce_proc_env "$pid" SNMP_PERSISTENT_DIR) || return 1
    # SNMP_PERSISTENT_FILE에 명시된 영속 설정 파일을 확인한다.
    persistent_file=$(cce_proc_env "$pid" SNMP_PERSISTENT_FILE) || return 1
    # 환경 변수로 설정 검색 경로를 별도로 지정했는지 확인한다.
    if [[ -n $locations ]]; then
        # 지정 경로를 콜론을 기준으로 디렉터리별로 분리한다.
        IFS=: read -ra directories <<< "$locations"
    # 경로를 따로 지정하지 않았으면 기본 검색 위치를 사용한다.
    else
        # 배포판별로 쓰는 시스템 SNMP 설정 디렉터리를 후보로 삼는다.
        directories=(/etc/snmp /usr/share/snmp /usr/lib/snmp /usr/lib64/snmp /usr/local/share/snmp)
        # HOME이 있으면 해당 사용자의 .snmp 디렉터리도 추가한다.
        [[ -z $home ]] || directories+=("$home/.snmp")
    fi
    # 환경 변수에서 읽은 영속 설정 디렉터리가 있는지 확인한다.
    if [[ -n $persistent_dir ]]; then
        # 명시한 영속 디렉터리를 후보에 추가한다.
        snmp_persistent+=("$persistent_dir")
    # 지정한 경로가 비어 있으면 배포판별 기본 위치를 사용한다.
    else
        # Net-SNMP가 영속 설정을 저장하는 기본 디렉터리를 후보에 추가한다.
        snmp_persistent+=(/var/lib/net-snmp /var/lib/snmp /var/net-snmp)
    fi
    # 일반 설정 검색 디렉터리를 순서대로 확인한다.
    for directory in "${directories[@]}"; do
        # 설정 디렉터리가 절대 경로인지 검사한다.
        [[ $directory == /* ]] || return 1
        # 각 디렉터리에서 알려진 SNMP 설정 파일 이름을 확인한다.
        for arg in "${names[@]}"; do
            # 현재 디렉터리와 설정 파일 이름을 합친다.
            path=$directory/$arg
            # 파일과 심볼릭 링크가 모두 없는 경로는 건너뛴다.
            [[ -e $path || -L $path ]] || continue
            # 앞서 읽은 경로는 다시 읽지 않는다.
            [[ ! ${seen[$path]+set} ]] || continue
            # 아직 읽지 않은 설정 파일의 지시어를 수집한다.
            snmp_read_file "$path" 0 || return 1
            # 현재 파일 경로를 이미 읽은 목록에 기록한다.
            seen[$path]=1
        done
    done
    # 영속 설정을 찾을 파일 목록을 새로 만든다.
    files=()
    # 환경과 설정에서 수집한 영속 디렉터리를 순회한다.
    for directory in "${snmp_persistent[@]}"; do
        # 각 영속 디렉터리의 snmpd.conf를 파일 후보에 추가한다.
        files+=("$directory/snmpd.conf")
    done
    # 영속 파일 경로를 환경 변수에서 직접 받았으면 파일 후보에 추가한다.
    [[ -z $persistent_file ]] || files+=("$persistent_file")
    # 영속 설정 파일 후보를 차례로 확인한다.
    for path in "${files[@]}"; do
        # 영속 설정도 절대 경로만 처리한다.
        [[ $path == /* ]] || return 1
        # 파일과 링크가 모두 없는 영속 설정 경로는 건너뛴다.
        [[ -e $path || -L $path ]] || continue
        # 일반 설정에서 이미 읽은 경로는 중복 처리하지 않는다.
        [[ ! ${seen[$path]+set} ]] || continue
        # 현재 파일에서 사용자 생성 및 접근 지시어 등을 읽는다.
        snmp_read_file "$path" 0 || return 1
        # 다른 후보와 중복을 확인할 수 있게 읽은 경로를 저장한다.
        seen[$path]=1
    done
    # 설정을 한 파일이라도 읽었으면 access와 group을 대조해 판정에 필요한 정보를 만든다.
    (( ${#seen[@]} )) && snmp_access_rules
}

# systemctl과 ss에서 SNMP 사용 여부와 실행 중인 에이전트를 확인한다.
# 에이전트별 Net-SNMP 설정을 읽어 호출자가 지정한 점검 함수를 실행한다.
snmp_each() {
    # 콜백과 리스너 정보, 에이전트 PID, 보안 수준 변수를 준비한다.
    local callback=$1 line entry root_pid=0 REPLY
    # SNMP 프로세스의 중복 점검을 막을 집합을 만든다.
    local -A checked=()
    # SNMP 유닛과 TCP·UDP 161·162 포트 또는 SNMP 데몬의 리스너를 수집한다.
    cce_network boot && cce_service 'snmpd|snmptrapd|snmp|net-snmpd?|snmpdx' 'tcp|udp' '161|162' || return
    # SNMP가 실행 중이거나 사용하도록 설정됐는지 확인한다.
    if ! cce_service_present; then
        # 가동 유닛, 자동 시작 설정, 리스너가 모두 없으면 미사용을 양호로 기록한다.
        cce_record snmp.service 'systemctl, ss' 'SNMP 미사용 또는 기준에 맞는 설정' 'SNMP 비활성' pass
        # 확인할 SNMP 설정이 없으므로 점검을 끝낸다.
        return
    fi
    # 수집한 SNMP 리스너를 한 줄씩 검사한다.
    for line in "${service_sockets[@]}"; do
        # 리스너의 포트와 프로세스 정보를 분리할 수 있는 행만 처리한다.
        cce_socket "$line" || continue
        # 리스너를 소유한 snmpd 또는 snmptrapd 프로세스를 찾는다.
        cce_socket_pids 'snmpd|snmptrapd'
        # 리스너에서 지원하는 프로세스의 PID를 찾았는지 확인한다.
        if (( ${#cce_pids[@]} == 0 )); then
            # 프로세스를 확인하지 못한 리스너는 포트 번호와 함께 수동 확인으로 남긴다.
            cce_manual snmp.listener ss "포트 $socket_port 리스너의 SNMP 정책을 확인해야 합니다."
        fi
        # 리스너에서 얻은 프로세스와 PID를 하나씩 확인한다.
        for entry in "${cce_pids[@]}"; do
            # SNMP 트랩 수신 데몬인지 확인한다.
            if [[ $entry == snmptrapd:* ]]; then
                # 트랩 수신 정책은 이 항목의 설정 파서 대신 수동 확인으로 기록한다.
                cce_manual snmp.listener ss "포트 $socket_port SNMP 트랩 리스너는 수동 확인이 필요합니다."
                # 트랩 데몬은 일반 에이전트 설정 조회에서 제외한다.
                continue
            fi
            # 같은 프로세스를 다른 리스너에서 처리한 경우 건너뛴다.
            [[ ! ${checked[$entry]+set} ]] || continue
            # 현재 프로세스를 점검 목록에 등록한다.
            checked[$entry]=1
            # 프로세스 항목에서 snmpd의 PID만 꺼낸다.
            root_pid=${entry#*:}
            # 커뮤니티 문자열, 출발지, 규칙 위치와 구버전 근거를 받을 배열을 비운다.
            local -a snmp_community_sources=() snmp_secrets=() snmp_hosts=() snmp_legacy=()
            # SNMPv3 사용자와 보안 수준, 설정 출처, 영속 디렉터리 배열을 초기화한다.
            local -a snmp_users=() snmp_levels=() snmp_user_sources=() snmp_persistent=()
            # 접근 그룹의 이름, 모델, 사용자 목록을 초기화한다.
            local -a snmp_group_name=() snmp_group_model=() snmp_group_user=()
            # access 규칙의 그룹, 모델, 수준, 출처를 저장할 배열을 초기화한다.
            local -a snmp_access_group=() snmp_access_model=() snmp_access_level=() snmp_access_source=()
            # createUser에서 모을 사용자, 인증·암호화 정보, 출처 배열을 초기화한다.
            local -a snmp_creators=() snmp_auth=() snmp_priv=() snmp_has_priv=() snmp_keys=() snmp_creation_sources=()
            # 해당 PID가 실제로 사용하는 SNMP 설정을 읽는다.
            if snmp_config "$root_pid"; then
                # 읽은 설정을 바탕으로 호출자가 넘긴 점검 함수를 실행한다.
                "$callback"
            # 설정 조회 또는 해석이 실패했으면 근거를 남긴다.
            else
                # 실행 중인 에이전트의 설정을 확인할 수 없다고 기록한다.
                cce_manual snmp.configuration snmpd '실행 중인 Net-SNMP 설정을 읽거나 해석하지 못했습니다.'
            fi
        done
    done
    # 모든 리스너를 확인한 뒤 일반 SNMP 에이전트의 PID를 식별했는지 검사한다.
    if (( root_pid == 0 )); then
        # 식별한 에이전트가 없으면 서비스 상태와 리스너를 수동으로 확인하도록 기록한다.
        cce_manual snmp.service 'systemctl, ss' '실행 중인 에이전트를 확인하지 못했습니다.'
    fi
}
