# ss로 로컬 TCP·UDP 리스너를 보고 systemctl로 서비스·소켓 유닛을 조회한다.
# boot를 받으면 설치된 유닛의 자동 시작 상태도 수집한다.
cce_network() {
    # 프로세스 정보까지 읽을 수 있도록 root 권한을 확인한다.
    cce_root || return 1
    # 리스너와 유닛 목록을 저장할 변수를 준비한다.
    local sockets active boot=
    # 리스닝 포트, 주소, 소유 프로세스가 담긴 ss 출력을 읽는다.
    if ! sockets=$(cce_cmd ss -H -lnutp); then
        # 리스너 정보를 읽지 못한 사유를 보고서에 기록한다.
        cce_manual service.listeners ss '로컬 리스너를 조회하지 못했습니다.' command_failed
        # 리스너가 없는 상황과 조회 자체가 실패한 상황을 구분한다.
        return 1
    fi
    # systemd가 관리하는 서비스와 소켓의 현재 상태를 조회한다.
    if ! active=$(cce_cmd systemctl list-units --type=service,socket --all --plain --no-legend --no-pager --full); then
        # 유닛 목록을 읽지 못한 사유를 보고서에 기록한다.
        cce_manual service.active systemctl '활성 유닛을 조회하지 못했습니다.' command_failed
        # 현재 상태를 모르면 서비스 판정을 중단한다.
        return 1
    fi
    # 호출자가 boot 상태 수집을 요청했을 때만 설치 상태를 조회한다.
    if [[ ${1-} == boot ]] &&
        # 설치된 서비스·소켓 유닛과 활성화 상태를 읽는다.
        ! boot=$(cce_cmd systemctl list-unit-files --type=service,socket --no-legend --no-pager --full); then
        # 유닛 설치 상태를 읽지 못한 사유를 보고서에 기록한다.
        cce_manual service.enabled systemctl '설치된 유닛을 조회하지 못했습니다.' command_failed
        # 요청한 자동 시작 상태를 확보하지 못하면 실패한다.
        return 1
    fi
    # 서비스별 점검에서 사용할 리스너 원문을 보관한다.
    network_sockets=$sockets
    # 현재 systemd 유닛 상태를 서비스 검색에 넘긴다.
    network_active=$active
    # 설치된 유닛의 상태를 저장한다. boot 요청이 없으면 빈 값이다.
    network_boot=$boot
}

# ss 출력 한 줄에서 프로토콜, 로컬 주소와 포트, 소유 프로세스를 추출한다.
cce_socket() {
    # 읽은 필드 중 판정에 직접 쓰지 않는 값은 지역 변수에 받는다.
    local socket_state rx tx local_address peer
    # 고정 필드를 분리하고 마지막 변수에 프로세스 목록 전체를 담는다.
    read -r socket_protocol socket_state rx tx local_address peer socket_processes <<< "$1"
    # 로컬 주소에 포트를 구분하는 콜론이 있는지 검사한다.
    if [[ $local_address != *:* ]]; then
        # 주소와 포트를 분리할 수 없으면 실패한다.
        return 1
    fi
    # 마지막 콜론 뒤를 포트로 저장한다.
    socket_port=${local_address##*:}
    # 마지막 콜론 앞을 로컬 주소로 저장한다.
    socket_address=${local_address%:*}
    # 대괄호로 감싼 주소의 시작 괄호를 벗긴다.
    socket_address=${socket_address#\[}
    # 주소 끝의 닫는 대괄호도 벗긴다.
    socket_address=${socket_address%\]}
    # 포트가 숫자로만 구성됐으면 파싱에 성공한다.
    [[ $socket_port =~ ^[0-9]+$ ]]
}

# 수집해 둔 systemctl 및 ss 출력에서 이름, 프로토콜, 포트에 맞는 서비스와 리스너를 고른다.
cce_service() {
    # 서비스 선택 패턴과 유닛·리스너의 필드를 담을 변수를 선언한다.
    local names=$1 protocols=$2 ports=$3 unit load state rest line base
    # 현재 가동 상태가 확인된 유닛 배열을 비운다.
    service_active=()
    # 자동 시작 후보 유닛 배열을 비운다.
    service_enabled=()
    # 관련 리스너 배열을 비운다.
    service_sockets=()
    # 현재 유닛 목록에서 유닛 이름과 상태를 줄 단위로 읽는다.
    while read -r unit load state rest; do
        # 서비스 또는 소켓 확장자를 제거한다.
        base=${unit%.*}
        # 이름이 맞고 inactive·failed 상태가 아닌 유닛을 추가한다.
        [[ ${base%%@*} =~ ^($names)$ && $state != inactive && $state != failed ]] && service_active+=("$unit")
    # 앞서 수집한 현재 유닛 목록을 입력으로 사용한다.
    done <<< "$network_active"
    # 설치된 유닛의 이름과 활성화 상태를 읽는다.
    while read -r unit state rest; do
        # 자동 시작 후보의 이름도 확장자 없이 비교한다.
        base=${unit%.*}
        # 이름이 맞는 유닛 중 비활성화·마스킹 등 제외 상태를 건너뛴다.
        if [[ ${base%%@*} =~ ^($names)$ && ! $state =~ ^(disabled|masked|masked-runtime|static|alias|indirect)$ ]]; then
            # 남은 유닛을 자동 시작 후보로 기록한다.
            service_enabled+=("$unit")
        fi
    # 앞서 수집한 유닛 설치 목록을 입력으로 사용한다.
    done <<< "$network_boot"
    # 수집한 리스너를 한 줄씩 판정한다.
    while IFS= read -r line; do
        # 출력에 빈 줄이 있으면 건너뛴다.
        [[ -n $line ]] || continue
        # 리스너 한 줄을 프로토콜, 주소, 포트, 프로세스로 나눈다.
        if ! cce_socket "$line"; then
            # 예상과 다른 ss 출력 형식은 수동 확인 사유로 남긴다.
            cce_manual service.listeners ss '리스너 출력 형식을 해석할 수 없습니다.'
            # 파싱 오류가 있으면 서비스 분류를 중단한다.
            return 1
        fi
        # 프로토콜이 맞고 포트나 데몬 이름 중 하나가 일치하는지 확인한다.
        if [[ $socket_protocol =~ ^($protocols)$ && ( $socket_port =~ ^($ports)$ || $socket_processes =~ \"($names)\",pid= ) ]]; then
            # 조건을 충족하는 리스너의 원문을 저장한다.
            service_sockets+=("$line")
        fi
    # 앞서 수집한 ss 결과를 입력으로 사용한다.
    done <<< "$network_sockets"
}

# ss의 프로세스 필드에서 요청한 이름에 해당하는 프로세스명과 PID를 뽑는다.
cce_socket_pids() {
    # 프로세스명과 PID를 캡처할 패턴을 만들고 검색할 필드를 가져온다.
    local names=$1 match='[(]"([^"]+)",pid=([0-9]+),' entry=$socket_processes
    # 한 번 일치한 원문과 캡처 값을 받을 변수를 선언한다.
    local process pid prefix
    # 이번 결과를 담을 프로세스 배열을 초기화한다.
    cce_pids=()
    # 남은 문자열에서 다음 프로세스 항목을 찾는다.
    while [[ $entry =~ $match ]]; do
        # 검색 문자열에서 제거할 일치 항목 전체를 저장한다.
        prefix=${BASH_REMATCH[0]}
        # 첫 번째 캡처에서 프로세스 이름을 꺼낸다.
        process=${BASH_REMATCH[1]}
        # 두 번째 캡처에서 PID를 꺼낸다.
        pid=${BASH_REMATCH[2]}
        # 요청한 이름과 일치하면 이름:PID 형태로 추가한다.
        [[ $process =~ ^($names)$ ]] && cce_pids+=("$process:$pid")
        # 처리한 항목까지 잘라 다음 프로세스를 검색한다.
        entry=${entry#*"$prefix"}
    done
}

# 이미 수집한 가동 유닛, 자동 시작 유닛, 리스너 중 하나라도 있는지 확인한다.
cce_service_present() {
    # 세 배열의 항목 수를 합산해 서비스 사용 흔적이 있는지 판단한다.
    (( ${#service_active[@]} + ${#service_enabled[@]} + ${#service_sockets[@]} > 0 ))
}

# inetd와 xinetd의 로컬 설정에서 지정한 서비스의 활성 항목을 확인한다.
cce_legacy_services() {
    local etc=$1 names=$2 key=$3 verdict=$4 file state
    local expected='대상 서비스 비활성'
    for file in "$etc/inetd.conf" "$etc"/inetd.d/*.conf; do
        [[ -e $file || -L $file ]] || continue
        if [[ ! -f $file ]] || ! state=$(cce_cmd awk -v names="$names" '
            { sub(/#.*/, ""); split($1, service, "/") }
            service[1] ~ "^(" names ")$" { enabled=1 }
            $1 == ".include" || $1 == "include" { review=1 }
            END { if (enabled) print "enabled"; else if (review) print "review" }
        ' "$file"); then
            cce_manual "$key.inetd" "$file" 'inetd 설정을 읽지 못했습니다.'
        elif [[ $state == enabled ]]; then
            cce_record "$key.inetd" "$file" "$expected" '대상 항목이 주석 처리되지 않음' "$verdict"
        elif [[ $state == review ]]; then
            cce_manual "$key.inetd" "$file" '추가로 포함된 설정을 확인하세요.'
        fi
    done

    for file in "$etc/xinetd.conf" "$etc"/xinetd.d/*; do
        [[ -e $file || -L $file ]] || continue
        if [[ $file == "$etc"/xinetd.d/* && ${file##*/} == *.* ]]; then
            continue
        fi
        if [[ ! -f $file ]] || ! state=$(cce_cmd awk -v names="$names" -v directory="$etc/xinetd.d" '
            { sub(/#.*/, "") }
            $1 == "include" || ($1 == "includedir" && $2 != directory) { review=1 }
            $1 == "service" {
                name=$2
                sub(/\{.*/, "", name)
                if (target) review=1
                target=(name ~ "^(" names ")$")
                disable=""
                if (target && $0 !~ /^[[:space:]]*service[[:space:]]+[^[:space:]{}]+[[:space:]]*(\{[[:space:]]*)?$/) review=1
                next
            }
            target && /^[[:space:]]*disable[[:space:]]*=[[:space:]]*(yes|no)[[:space:]]*$/ {
                if (disable != "") review=1
                disable=$NF
            }
            target && /^[[:space:]]*}[[:space:]]*$/ {
                if (disable == "no") enabled=1
                if (disable == "") review=1
                target=0
            }
            END {
                if (review || target) print "review"
                else if (enabled) print "enabled"
            }
        ' "$file"); then
            cce_manual "$key.xinetd" "$file" 'xinetd 설정을 읽지 못했습니다.'
        elif [[ $state == enabled ]]; then
            cce_record "$key.xinetd" "$file" "$expected" '대상 서비스에 disable = no 설정' "$verdict"
        elif [[ $state == review ]]; then
            cce_manual "$key.xinetd" "$file" '기본값, 포함 파일 또는 복합 설정을 확인하세요.'
        fi
    done
}
