#!/usr/bin/env bash
# /check/U-34.sh
# U-34 Finger 서비스 비활성화
#
# Finger는 원격에서 계정 정보를 조회하는 서비스예요.
# [양호] Finger 리스너와 활성·자동 시작 설정이 없음
# [기준] 2026 KISA 상세가이드 68~69쪽
# [실행] sudo bash check/U-34.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux net || exit 2

cce_title='Finger 서비스 비활성화'
ETC=${ETC_DIR:-/etc}

cce_check() {
    local file entries
    local expected='Finger 비활성'
    cce_network boot && cce_service 'finger|fingerd|in\.fingerd' tcp 79 || return
    if cce_service_present; then
        cce_record finger.service 'systemctl, ss' "$expected" 'Finger 유닛 또는 TCP 79 리스너 발견' fail
    else
        cce_record finger.service 'systemctl, ss' "$expected" 'Finger 유닛 및 TCP 79 리스너 없음' pass
    fi

    # inetd의 주석을 빼고 활성 항목만 확인해요.
    for file in "$ETC/inetd.conf" "$ETC"/inetd.d/*.conf; do
        [[ -e $file || -L $file ]] || continue
        if [[ ! -f $file ]] || ! entries=$(cce_cmd awk '
            $1 == "finger" || $1 == "finger/stream" || $1 == "79" { print NR }
        ' "$file"); then
            cce_manual finger.inetd "$file" 'inetd 설정을 확인하지 못했습니다.'
        elif [[ -n $entries ]]; then
            cce_record finger.inetd "$file" "$expected" 'Finger 설정 활성' fail
        fi
    done

    # xinetd의 기본값과 포함 파일이 영향을 줄 수 있어 대상 설정을 따로 확인해요.
    for file in "$ETC/xinetd.conf" "$ETC"/xinetd.d/*; do
        [[ -e $file || -L $file ]] || continue
        if [[ ! -f $file ]] || ! entries=$(cce_cmd awk '
            { sub(/#.*/, "") }
            $1 == "include" || ($1 == "includedir" && $2 != "/etc/xinetd.d") { review = 1 }
            /^[[:space:]]*service[[:space:]]+finger[[:space:]]*(\{[[:space:]]*)?$/ {
                in_finger = 1
                disable = ""
                next
            }
            in_finger && /^[[:space:]]*disable[[:space:]]*=[[:space:]]*(yes|no)[[:space:]]*$/ {
                sub(/.*=[[:space:]]*/, "")
                sub(/[[:space:]]*$/, "")
                disable = $0
            }
            in_finger && /^[[:space:]]*}[[:space:]]*$/ {
                if (disable == "no") enabled = 1
                if (disable == "") review = 1
                in_finger = 0
            }
            END {
                if (enabled) print "enabled"
                else if (review || in_finger) print "review"
            }
        ' "$file"); then
            cce_manual finger.xinetd "$file" 'xinetd 설정을 확인하지 못했습니다.'
        elif [[ $entries == enabled ]]; then
            cce_record finger.xinetd "$file" "$expected" 'Finger disable = no' fail
        elif [[ -n $entries ]]; then
            cce_manual finger.xinetd "$file" 'Finger 또는 추가 설정이 있어 최종 disable 값을 확인하세요.'
        fi
    done
}

cce_run_check "$@"
