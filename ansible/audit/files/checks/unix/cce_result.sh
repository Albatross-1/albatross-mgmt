cce_facts=()

# 판정은 보고서와 개별 근거에서 모두 pass 또는 fail로 기록한다.
cce_set_result() {
    case "${1,,}" in
        pass|met) printf -v "$2" '%s' pass ;;
        *) printf -v "$2" '%s' fail ;;
    esac
}

cce_json_quote() {
    local LC_ALL=C value=$1 prefix byte escape control=$'[\x01-\x1f]'
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    # 남아 있는 제어 문자를 찾아 같은 바이트를 한 번에 이스케이프한다.
    while [[ $value == *$control* ]]; do
        prefix=${value%%$control*}
        byte=${value#"$prefix"}
        byte=${byte:0:1}
        printf -v escape '\\u%04x' "'$byte"
        value=${value//"$byte"/"$escape"}
    done
    printf -v "$2" '"%s"' "$value"
}

# 근거 이름, 조회한 곳, 기준, 실제 확인한 값, 판정 순서로 받는다.
cce_fact() {
    (( $# == 5 )) || return 2
    local key source expected observed result fact
    cce_json_quote "$1" key
    cce_json_quote "$2" source
    cce_json_quote "$3" expected
    cce_json_quote "$4" observed
    cce_set_result "$5" result
    printf -v fact '{"key":%s,"source":%s,"expected":%s,"observed":%s,"result":"%s"}' \
        "$key" "$source" "$expected" "$observed" "$result"
    cce_facts+=("$fact")
}

cce_finish() {
    local code=${0##*/} title status reason summary IFS=,
    code=${code%.sh}
    cce_json_quote "${cce_title:-$code}" title
    cce_json_quote "$code" code
    cce_set_result "$1" status
    cce_json_quote "$2" reason
    cce_json_quote "$3" summary
    printf '{"schema_version":1,"code":%s,"scope":"Linux","title":%s,"status":"%s","reason_code":%s,"evidence":%s,"evidence_items":[%s]}\n' \
        "$code" "$title" "$status" "$reason" "$summary" "${cce_facts[*]}"
}
