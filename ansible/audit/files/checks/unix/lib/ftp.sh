# systemd 유닛·리스너·레거시 설정에서 FTP를 찾는 데몬 이름 패턴이다.
ftp_names='ftp|ftpd|in\.ftpd|vsftpd|proftpd|pure-ftpd([-[:alnum:]_]+)?|wu-ftpd|gssftp|tnftpd|inetutils-ftpd'
# 데몬이 사용하는 FTP 설정을 지시어별로 저장한다.
declare -gA ftp_settings=()

# /etc/inetd.conf 및 /etc/xinetd.conf와 추가 설정에서 활성 FTP 항목을 찾는다.
# 찾은 항목의 설정 파일 경로를 ftp_legacy에 담는다.
ftp_legacy_entries() {
    # 읽을 파일, 설정 줄, 포함 경로를 저장할 변수를 준비한다.
    local file line path
    # inetd·xinetd 기본 파일과 추가 설정 경로 배열을 준비한다.
    local -a inetd=(/etc/inetd.conf) xinetd=(/etc/xinetd.conf) extra=()
    # 이전에 찾은 레거시 서비스 경로를 비운다.
    ftp_legacy=()
    # /etc/inetd.d 아래의 추가 설정 파일을 찾는다.
    cce_glob '/etc/inetd.d/*.conf'
    # 검색 결과를 inetd 기본 파일 목록에 덧붙인다.
    inetd+=("${cce_paths[@]}")
    # 기본 파일과 추가 inetd 설정을 차례로 읽는다.
    for file in "${inetd[@]}"; do
        # 설정 파일과 심볼릭 링크가 모두 없는 경로는 건너뛴다.
        [[ -e $file || -L $file ]] || continue
        # 후보가 있지만 일반 파일로 읽을 수 없으면 조회 실패로 처리한다.
        cce_check_file "$file" || return 1
        # awk에 FTP 이름 패턴을 전달하고 설정 파일의 서비스 행을 검사한다.
        if awk -v names="$ftp_names" '
            # 주석을 제거하고 첫 필드에서 주소 접두사를 뺀 서비스 이름을 얻는다.
            { sub(/#.*/, ""); name=$1; sub(/.*:/, "", name) }
            # 서버 실행 필드가 있는 줄만 검사한다.
            NF>=6 {
                # 서비스 이름이 FTP 패턴과 일치하면 발견을 표시한다.
                if (name ~ "^(" names ")$") found=1
                # 서버 실행 파일과 뒤따르는 인수도 차례로 확인한다.
                for (i=6; i<=NF; i++) {
                    # 경로가 포함된 필드에서 파일 이름만 남긴다.
                    name=$i; sub(/.*\//, "", name)
                    # 실행 파일이나 인수의 이름이 FTP 패턴과 일치하는지 확인한다.
                    if (name ~ "^(" names ")$") found=1
                }
            }
            # FTP 항목을 찾으면 0을, 하나도 없으면 1을 반환한다.
            END { exit !found }
        # 현재 inetd 설정 파일을 awk의 입력으로 사용한다.
        ' "$file"; then
            # FTP 항목을 찾은 설정 파일 경로를 결과에 넣는다.
            ftp_legacy+=("$file")
        fi
    done
    # xinetd의 기본 설정 파일 경로를 선택한다.
    file=/etc/xinetd.conf
    # 기본 설정 파일이나 링크가 있을 때 포함 지시어를 읽는다.
    if [[ -e $file || -L $file ]]; then
        # 포함 목록을 찾기 전에 기본 파일의 읽기 가능 여부를 검사한다.
        cce_check_file "$file" || return 1
        # 마지막 줄에 개행이 없어도 설정 한 줄을 처리한다.
        while IFS= read -r line || [[ -n $line ]]; do
            # 설정 줄을 지시어와 값으로 나누고 잘못된 인용 형식이면 중단한다.
            cce_words "$line" || return 1
            # 첫 토큰을 기준으로 포함 지시어를 찾는다.
            case "${cce_tokens[0]-}" in
                # 파일 또는 디렉터리를 포함하는 지시어만 처리한다.
                include|includedir)
                    # 지시어 뒤에 경로 하나가 있는지 확인한다.
                    (( ${#cce_tokens[@]} == 2 )) || return 1
                    # 포함 대상의 경로를 읽는다.
                    path=${cce_tokens[1]}
                    # 포함 디렉터리는 내부 항목을 찾는 패턴으로 바꾼다.
                    [[ ${cce_tokens[0]} != includedir ]] || path+=/*
                    # 패턴에 맞는 실제 절대 경로를 찾는다.
                    cce_glob "$path" || return 1
                    # 기본 경로 외에 추가로 검사할 파일을 보관한다.
                    extra+=("${cce_paths[@]}")
                    ;;
            esac
        # xinetd 기본 설정을 줄 읽기 루프에 연결한다.
        done < "$file"
    fi
    # /etc/xinetd.d 아래의 기본 포함 항목을 찾는다.
    cce_glob '/etc/xinetd.d/*'
    # 기본 포함 항목과 지시어에서 찾은 경로를 모두 후보에 넣는다.
    xinetd+=("${cce_paths[@]}" "${extra[@]}")
    # 모은 xinetd 설정 경로를 순서대로 검사한다.
    for file in "${xinetd[@]}"; do
        # 파일과 링크가 모두 없는 경로는 건너뛴다.
        [[ -e $file || -L $file ]] || continue
        # xinetd.d 아래에서 파일 이름에 점이 들어간 항목을 제외한다.
        if [[ $file == /etc/xinetd.d/* && ${file##*/} == *.* ]]; then
            # 해당 파일은 검사 후보에서 건너뛴다.
            continue
        fi
        # 남은 파일이 읽을 수 있는 일반 파일인지 확인한다.
        cce_check_file "$file" || return 1
        # awk로 xinetd 서비스 블록별 FTP 활성 여부를 검사한다.
        if awk -v names="$ftp_names" '
            # 블록을 마칠 때 FTP이면서 활성 상태면 발견을 기록하고 현재 블록 상태를 초기화한다.
            function finish() { if (ftp && !disabled) found=1; ftp=0; disabled=0; section=0 }
            # 주석을 지우고 대소문자 차이 없이 검사할 한 줄을 준비한다.
            { sub(/#.*/, ""); line=tolower($0) }
            # service 지시어에서 새 서비스 블록을 찾는다.
            line ~ /^[[:space:]]*service[[:space:]]/ {
                # 이전 블록을 아직 닫지 않았다면 먼저 판정한다.
                if (section) finish()
                # 블록이 시작됐음을 기록하고 두 번째 필드에서 서비스 이름을 꺼낸다.
                section=1; name=$2; sub(/\{.*/, "", name)
                # 서비스 이름이 FTP 패턴과 일치하는지 저장한다.
                ftp=(name ~ "^(" names ")$")
            }
            # 서비스 블록에서 server 실행 경로를 찾는다.
            section && line ~ /^[[:space:]]*server[[:space:]]*=/ {
                # 실행 경로에서 디렉터리와 뒤쪽 공백 등을 잘라 데몬 이름만 남긴다.
                name=line; sub(/.*\//, "", name); sub(/[[:space:]}].*/, "", name)
                # 데몬 이름이 FTP에 해당하면 이 블록을 FTP로 표시한다.
                if (name ~ "^(" names ")$") ftp=1
            }
            # disable = yes가 있으면 이 블록을 비활성으로 표시한다.
            section && line ~ /(^|[[:space:]{])disable[[:space:]]*=[[:space:]]*yes([[:space:]}]|$)/ { disabled=1 }
            # 닫는 중괄호를 만나면 현재 블록의 활성 여부를 확정한다.
            section && line ~ /}/ { finish() }
            # 남은 블록을 판정하고 활성 FTP 블록 발견 여부를 종료 코드로 반환한다.
            END { if (section) finish(); exit !found }
        # 현재 xinetd 파일을 awk의 입력으로 넘긴다.
        ' "$file"; then
            # 활성 FTP 서비스가 들어 있는 파일 경로를 기록한다.
            ftp_legacy+=("$file")
        fi
    done
}

# systemctl과 ss로 FTP 유닛·리스너를 확인하고 inetd·xinetd 설정도 확인한다.
# 어느 쪽에도 FTP 항목이 없으면 미사용으로 기록한다.
ftp_in_use() {
    # 서비스 상태와 자동 시작 여부를 수집하고 TCP 21·990 또는 FTP 데몬 리스너를 고른다.
    cce_network boot && cce_service "$ftp_names" tcp '21|990' || return 1
    # 레거시 FTP 설정 파일을 읽고 해석할 수 있는지 확인한다.
    if ! ftp_legacy_entries; then
        # 레거시 설정 조회에 실패하면 해당 범위를 수동 확인으로 남긴다.
        cce_manual ftp.legacy 'inetd, xinetd' '레거시 FTP 설정을 읽지 못했습니다.'
        # FTP 서비스 사용 여부를 확정할 근거가 부족하므로 중단한다.
        return 1
    fi
    # 활성 레거시 FTP 설정 경로를 하나씩 받을 변수를 만든다.
    local file
    # 찾아낸 레거시 FTP 항목의 설정 파일마다 확인 사유를 남긴다.
    for file in "${ftp_legacy[@]}"; do
        # 실행 정책을 사람이 확인하도록 해당 설정 파일을 근거에 기록한다.
        cce_manual ftp.legacy "$file" '활성 레거시 FTP 항목의 정책을 수동 확인해야 합니다.'
    done
    # 유닛, 자동 시작 설정, 리스너 또는 레거시 항목이 하나라도 있는지 확인한다.
    if cce_service_present || (( ${#ftp_legacy[@]} )); then
        # FTP를 사용 중이거나 구성된 경우 호출자가 상세 점검을 이어가도록 한다.
        return 0
    fi
    # 모든 조회에서 FTP 항목이 발견되지 않았으면 기준을 충족한 것으로 기록한다.
    cce_record ftp.service 'systemctl, ss, inetd, xinetd' 'FTP 미사용 또는 기준에 맞는 설정' 'FTP 비활성' pass
    # 미사용 판정을 기록했으므로 호출자의 추가 FTP 점검을 건너뛴다.
    return 1
}

# vsftpd 설정 한 줄 또는 -o 옵션의 키와 값을 분리해 ftp_settings에 저장한다.
ftp_vsftpd_line() {
    # 원본 행과 키를 다룰 지역 변수를 준비한다.
    local line=$1 key
    # 설정 앞에 붙은 공백을 제거한다.
    line=${line#"${line%%[![:space:]]*}"}
    # 설정 끝에 붙은 공백을 제거한다.
    line=${line%"${line##*[![:space:]]}"}
    # 빈 줄과 주석은 설정 없이 성공한 것으로 처리한다.
    [[ -n $line && $line != \#* ]] || return 0
    # 첫 등호 앞에서 설정 키를 꺼낸다.
    key=${line%%=*}
    # 등호가 있고 키가 소문자로 시작하는 설정 이름인지 확인한다.
    [[ $line == *=* && $key =~ ^[a-z][a-z0-9_]*$ ]] || return 1
    # 첫 등호 뒤의 값을 키에 저장한다.
    ftp_settings[$key]=${line#*=}
}

# 선택된 vsftpd 설정 파일에서 각 키와 값을 읽어 ftp_settings에 반영한다.
ftp_vsftpd_file() {
    # 파일에서 읽은 한 줄을 받을 변수를 만든다.
    local line
    # 마지막 줄에 개행이 없어도 한 줄씩 읽는다.
    while IFS= read -r line || [[ -n $line ]]; do
        # 각 줄을 vsftpd 설정으로 해석하고 실패하면 중단한다.
        ftp_vsftpd_line "$line" || return 1
    # ftp_config로 선택된 설정 파일을 루프에 전달한다.
    done < "$ftp_config"
}

# vsftpd의 실행 인자에서 설정 경로와 -o 재정의 값을 읽는다.
# 경로가 생략되면 /etc/vsftpd.conf 또는 /etc/vsftpd/vsftpd.conf를 확인한다.
ftp_vsftpd_load() {
    # 현재 인수와 명령줄에서 지정한 설정 경로를 저장한다.
    local arg explicit=
    # 실행 인자를 차례로 검사해 설정 파일 인수를 찾는다.
    for arg in "$@"; do
        # 설정 인자, 기타 옵션, 파일 경로를 구분한다.
        case $arg in
            # 값이 붙은 -o 옵션은 두 번째 순회에서 처리한다.
            -o?*) ;;
            # 해석 범위에 없는 옵션을 만나면 중단한다.
            -*) return 1 ;;
            # 설정 파일 인수는 하나까지만 허용한다.
            *) [[ -z $explicit ]] || return 1; explicit=$arg ;;
        esac
    done
    # 명시한 경로 또는 읽을 수 있는 기본 설정 파일을 선택한다.
    ftp_config=$(cce_config_path "$explicit" /etc/vsftpd.conf /etc/vsftpd/vsftpd.conf) || return 1
    # 원래 실행 인자의 순서대로 설정을 적용한다.
    for arg in "$@"; do
        # 현재 인수가 -o 재정의 옵션인지 확인한다.
        if [[ $arg == -o* ]]; then
            # -o 접두사를 뗀 나머지를 키와 값으로 해석한다.
            ftp_vsftpd_line "${arg:2}" || return 1
        # 나머지 인수는 앞에서 확인한 명시 설정 파일이다.
        else
            # 지정한 파일에 있는 설정을 이 순서에 반영한다.
            ftp_vsftpd_file || return 1
        fi
    done
    # 명시 설정 파일이 없으면 기본 파일을 읽는다.
    [[ -n $explicit ]] || ftp_vsftpd_file
}

# 지정한 ProFTPD 설정 파일과 Include 대상을 읽어 요청한 지시어를 찾는다.
# 전역 설정이나 확인 가능한 TLS 범위를 확인하고 LOGIN 블록의 규칙을 별도로 모은다.
ftp_proftpd_file() {
    # 설정 경로, 포함 깊이, 지시어, 블록 상태에 사용할 변수를 준비한다.
    local file=$1 depth=$2 line key tag scope section length child found=false
    # 현재 Include 문에서 나온 파일 경로를 저장할 배열을 만든다.
    local -a children
    # 포함 깊이가 32 미만인지와 파일을 읽을 수 있는지 검사한다.
    (( depth < 32 )) && cce_check_file "$file" || return 1
    # 개행으로 끝나지 않는 마지막 줄을 포함해 파일을 순서대로 읽는다.
    while IFS= read -r line || [[ -n $line ]]; do
        # 설정 줄의 토큰을 읽고 해석할 수 없는 형식이면 중단한다.
        cce_words "$line" || return 1
        # 주석과 빈 줄은 토큰이 없으므로 건너뛴다.
        (( ${#cce_tokens[@]} )) || continue
        # 첫 토큰을 소문자로 바꿔 지시어 이름으로 사용한다.
        key=${cce_tokens[0],,}
        # Include 지시어는 일반 설정보다 먼저 처리한다.
        if [[ $key == include ]]; then
            # 포함 경로가 하나인지 확인하고 패턴을 실제 경로 목록으로 바꾼다.
            (( ${#cce_tokens[@]} == 2 )) && cce_glob "${cce_tokens[1]}" || return 1
            # 다음 재귀 호출에 앞서 현재 포함 경로 목록을 복사한다.
            children=("${cce_paths[@]}")
            # 포함 대상 파일을 정렬된 순서로 처리한다.
            for child in "${children[@]}"; do
                # 포함 깊이를 하나 늘려 각 파일의 설정을 재귀적으로 읽는다.
                ftp_proftpd_file "$child" "$((depth+1))" || return 1
            done
            # 포함 처리를 끝냈으므로 다음 설정 줄로 넘어간다.
            continue
        fi

        # 분리된 토큰을 한 줄로 합쳐 태그와 규칙을 검사한다.
        line=${cce_tokens[*]}
        # 꺾쇠로 감싼 줄을 블록 태그로 처리한다.
        if [[ $line == \<*\> ]]; then
            # 앞뒤 꺾쇠를 제거해 태그 내용만 꺼낸다.
            tag=${line:1:${#line}-2}
            # 태그 이름을 소문자로 통일한다.
            tag=${tag,,}
            # 현재 열려 있는 블록 수를 확인한다.
            length=${#ftp_sections[@]}
            # 슬래시로 시작하면 블록을 닫는 태그다.
            if [[ $tag == /* ]]; then
                # 열린 블록이 있고 마지막 블록의 이름이 닫는 태그와 일치해야 한다.
                (( length )) && [[ ${ftp_sections[length-1]%% *} == "${tag#/}" ]] || return 1
                # 닫힌 블록을 스택에서 제거한다.
                unset 'ftp_sections[length-1]'
                # 닫는 태그에는 나머지 설정 파싱을 적용하지 않는다.
                continue
            fi
            # 가상 호스트와 익명 접속 블록을 만나면 파싱을 중단한다.
            case "${tag%% *}" in virtualhost|anonymous) return 1 ;; esac
            # LOGIN 규칙 조회 중에는 Limit 태그에 login이 포함됐는지 확인한다.
            if [[ $ftp_keys == login && " $tag " == ' limit '* && " $tag " == *' login '* ]]; then
                # 대상이 되는 LOGIN 블록은 한 번만 인정한다.
                [[ $ftp_login_seen == false ]] || return 1
                # LOGIN 블록을 최상위 또는 Global 바로 아래에서만 허용한다.
                (( length == 0 )) || { (( length == 1 )) && [[ ${ftp_sections[0]} == global ]]; } || return 1
                # LOGIN 블록을 이미 읽었음을 기록한다.
                ftp_login_seen=true
                # 다른 지시어에서 쉽게 비교할 수 있도록 태그 표기를 통일한다.
                tag='limit login'
            fi
            # 새 태그를 열린 블록 스택에 추가한다.
            ftp_sections+=("$tag")
            # 태그 처리를 완료했으므로 다음 줄로 이동한다.
            continue
        fi

        # 현재 지시어가 호출자가 요청한 이름과 일치하는지 확인한다.
        if [[ $key =~ ^($ftp_keys)$ ]]; then
            # 현재 지시어를 감싼 열린 블록을 하나씩 검증한다.
            for section in "${ftp_sections[@]}"; do
                # Global 또는 실제 TLS 모듈이 확인된 TLS 조건 블록만 허용한다.
                [[ $section == global || ( $section == 'ifmodule mod_tls.c' && $ftp_tls_module == true ) ]] || return 1
            done
            # 지시어에 값이 있고 이전에 같은 키가 등록되지 않았는지 확인한다.
            (( ${#cce_tokens[@]} >= 2 )) && [[ ! ${ftp_settings[$key]+set} ]] || return 1
            # 키 토큰 뒤의 값을 합쳐 설정으로 저장한다.
            ftp_settings[$key]=${cce_tokens[*]:1}
        fi
        # 열린 블록 수를 다시 가져와 현재 가장 안쪽 블록을 확인한다.
        length=${#ftp_sections[@]}
        # LOGIN 규칙 점검 중이고 현재 줄이 해당 Limit 블록에 속하는지 확인한다.
        if [[ $ftp_keys == login && $length -gt 0 && ${ftp_sections[length-1]} == 'limit login' ]]; then
            # LOGIN 접근 규칙을 원래 순서대로 저장한다.
            ftp_login_rules+=("$line")
        fi
    # 현재 ProFTPD 설정 파일을 루프의 입력으로 전달한다.
    done < "$file"
}

# ProFTPD의 -c 인자나 /etc/proftpd.conf 계열 경로에서 설정을 선택한다.
# TLS를 점검할 때는 /proc/PID/maps에서 mod_tls 모듈 로드 여부를 확인한다.
ftp_proftpd_load() {
    # 실행 중인 프로세스의 PID와 현재 인수를 받을 변수를 준비한다.
    local pid=$1 arg
    # PID를 제거해 ProFTPD 실행 옵션만 남긴다.
    shift
    # 설정을 읽으며 추적할 열린 블록 스택을 초기화한다.
    local -a ftp_sections=()
    # LOGIN 블록과 TLS 모듈 발견 여부를 초기화한다.
    local ftp_login_seen=false ftp_tls_module=false
    # -c 설정 경로가 최대 하나인지 확인한다.
    cce_options -c "$@" && (( ${#cce_values[@]} <= 1 )) || return 1
    # 실행 옵션 전체에서 파싱에 영향을 주는 인수를 찾는다.
    for arg in "$@"; do
        # 조건 정의나 런타임 값을 바꾸는 -D와 -S 옵션은 이 조회에서 지원하지 않는다.
        [[ $arg != -D* && $arg != -S* ]] || return 1
    done
    # -c 경로 또는 배포판별 기본 경로에서 설정 파일을 결정한다.
    ftp_config=$(cce_config_path "${cce_values[0]-}" /etc/proftpd.conf /etc/proftpd/proftpd.conf) || return 1
    # TLS 설정 점검 중이면 데몬의 메모리 매핑에서 mod_tls 공유 라이브러리를 찾는다.
    if [[ $ftp_keys == *tlsengine* ]] && grep -Eq '/mod_tls\.so([.[:space:]]|$)' "/proc/$pid/maps" 2>/dev/null; then
        # 실제 TLS 모듈이 확인됐으므로 TLS 조건 블록을 해석할 수 있게 한다.
        ftp_tls_module=true
    fi
    # 선택한 설정을 읽고 열어 둔 블록이 모두 닫혔는지 확인한다.
    ftp_proftpd_file "$ftp_config" 0 && (( ${#ftp_sections[@]} == 0 ))
}

# /proc/PID/cmdline에서 FTP 데몬의 실제 실행 인자를 읽는다.
# 확인되지 않으면 systemctl로 같은 PID의 유닛에서 ExecStart를 조회한다.
ftp_daemon_args() {
    # 데몬 이름, PID, systemd 유닛, ExecStart 인자 추출 패턴을 준비한다.
    local name=$1 pid=$2 unit main command argv_pattern='argv\[\]=(.*)[[:space:]]+;[[:space:]]+ignore_errors='
    # 프로세스 실행 인자를 읽고 첫 인수의 실행 파일 이름이 데몬과 같으면 채택한다.
    if cce_proc_args "$pid" && [[ ${cce_args[0]##*/} == "$name" ]]; then
        # 실행 인자를 확보했으므로 유닛을 확인하지 않는다.
        return 0
    fi
    # 일치할 가능성이 있는 활성 유닛을 하나씩 확인한다.
    for unit in "${service_active[@]}"; do
        # 유닛의 메인 프로세스 PID를 조회하고 실패한 유닛은 건너뛴다.
        main=$(cce_cmd systemctl show -p MainPID --value "$unit") || continue
        # 확인하려는 리스너 프로세스와 같은 PID의 유닛만 남긴다.
        [[ $main == "$pid" ]] || continue
        # 같은 유닛에서 ExecStart 설정을 조회한다.
        command=$(cce_cmd systemctl show -p ExecStart --value "$unit") || continue
        # 실행 인자를 추출할 수 있고 argv 항목이 하나뿐인지 확인한다.
        if [[ $command =~ $argv_pattern && $command != *argv\[\]=*argv\[\]=* ]]; then
            # ExecStart에서 캡처한 실행 인자 문자열을 꺼낸다.
            command=${BASH_REMATCH[1]}
            # 치환 문자가 포함된 실행 형식은 제외하고 나머지를 토큰으로 나눈다.
            [[ $command != *[\\\$%]* ]] && cce_words "$command" || continue
            # 파싱 결과를 공통 실행 인자 배열에 저장한다.
            cce_args=("${cce_tokens[@]}")
            # 첫 인수가 확인할 FTP 데몬의 경로일 때 성공을 반환한다.
            [[ ${cce_args[0]-} == */"$name" ]] && return 0
        fi
    done
    # 프로세스와 유닛 양쪽에서 실행 인자를 얻지 못했으면 실패한다.
    return 1
}

# ss에서 수집한 FTP 리스너를 데몬과 PID별로 확인한다.
# vsftpd·ProFTPD의 실제 설정을 읽어 점검별 콜백에 전달한다.
ftp_each() {
    # 요청한 지시어와 콜백, 리스너 및 데몬 정보를 저장한다.
    local ftp_keys=$1 callback=$2 line entry ftp_config ftp_name ftp_pid
    # ProFTPD의 LOGIN 규칙을 받을 배열을 선언한다.
    local -a ftp_login_rules
    # 이미 확인한 데몬과 PID 조합을 추적할 배열을 준비한다.
    local -A seen=()
    # 대상 FTP 리스너가 하나라도 있는지 확인한다.
    if (( ${#service_sockets[@]} == 0 )); then
        # 리스너가 없으면 실행 중인 데몬의 정책을 확인할 수 없다고 기록한다.
        cce_manual ftp.service 'systemctl, ss' '실행 중인 FTP 리스너를 확인하지 못했습니다.'
        # 설정을 읽을 프로세스가 없으므로 함수 실행을 끝낸다.
        return
    fi
    # 수집한 FTP 리스너를 한 줄씩 확인한다.
    for line in "${service_sockets[@]}"; do
        # 프로토콜과 포트, 프로세스 필드를 분리할 수 있는 리스너만 처리한다.
        cce_socket "$line" || continue
        # 리스너를 소유한 vsftpd 또는 ProFTPD 프로세스의 PID를 추출한다.
        cce_socket_pids 'vsftpd|proftpd'
        # 지원하는 데몬을 식별했는지 확인한다.
        if (( ${#cce_pids[@]} == 0 )); then
            # 데몬을 식별하지 못하면 해당 포트를 수동 확인 근거로 남긴다.
            cce_manual ftp.listener ss "TCP $socket_port 리스너의 FTP 설정을 확인해야 합니다."
        fi
        # 리스너에서 찾은 데몬과 PID를 각각 확인한다.
        for entry in "${cce_pids[@]}"; do
            # 다른 리스너에서 같은 데몬과 PID를 확인했으면 건너뛴다.
            [[ ! ${seen[$entry]+set} ]] || continue
            # 현재 조합을 처리한 것으로 등록한다.
            seen[$entry]=1
            # 프로세스 항목에서 데몬 이름을 꺼낸다.
            ftp_name=${entry%:*}
            # 프로세스 항목에서 PID를 꺼낸다.
            ftp_pid=${entry#*:}
            # 이전 데몬에서 읽은 설정 키와 값을 비운다.
            ftp_settings=()
            # 이전 데몬에서 읽은 LOGIN 규칙을 비운다.
            ftp_login_rules=()
            # 실행 인자를 읽고 데몬 종류에 맞는 설정 파일 파서를 호출한다.
            if ! ftp_daemon_args "$ftp_name" "$ftp_pid" ||
                # vsftpd의 실행 파일 이름을 제외한 인수로 설정을 읽는다.
                { [[ $ftp_name == vsftpd ]] && ! ftp_vsftpd_load "${cce_args[@]:1}"; } ||
                # ProFTPD의 PID와 실행 옵션으로 설정을 읽는다.
                { [[ $ftp_name == proftpd ]] && ! ftp_proftpd_load "$ftp_pid" "${cce_args[@]:1}"; }; then
                # 실행 인자 또는 해당 데몬 설정을 해석하지 못하면 수동 확인으로 남긴다.
                cce_manual ftp.configuration "$ftp_name" '실행 중인 FTP 설정을 해석하지 못했습니다.'
                # 설정을 읽지 못한 데몬에는 점검 콜백을 실행하지 않는다.
                continue
            fi
            # 설정을 읽은 데몬에 대해 호출자가 지정한 점검을 실행한다.
            "$callback"
        done
    done
}

# 읽어 둔 vsftpd 설정에서 특정 키의 값이 YES인지 확인한다.
# 키가 없으면 호출자가 전달한 기본값으로 판단한다.
ftp_yes() {
    # 설정 값이 없으면 지정된 기본값, 그마저 없으면 NO를 사용한다.
    local value=${ftp_settings[$1]-${2:-NO}}
    # 대소문자를 통일해서 값이 YES인지 비교한다.
    [[ ${value^^} == YES ]]
}
