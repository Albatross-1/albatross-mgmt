#!/usr/bin/env bash
# /check/U-39.sh
# U-39 불필요한 NFS 서비스 비활성화
#
# NFS 서비스가 활성화됐는지 확인하고 현재 공유나 마운트를 살펴봐요.
# [양호] 불필요한 NFS 관련 서비스가 비활성화된 상태
# [기준] 2026 KISA 상세가이드 86~87쪽
# [실행] sudo bash check/U-39.sh
# [종료 코드] 0=양호  1=취약  2=수동 확인 또는 실행 오류

source "$(dirname -- "${BASH_SOURCE[0]}")/lib/load.sh" result linux net || exit 2

cce_title='불필요한 NFS 서비스 비활성화'

cce_check() {
    local names='nfs|nfs-server|nfs-kernel-server|nfsd|nfs-mountd|nfs-idmapd|rpc\.(mountd|nfsd|statd|idmapd)|rpc-(mountd|statd|statd-notify|idmapd)'
    local exports mounts mount_status=0
    cce_network boot && cce_service "$names" 'tcp|udp' 2049 || return

    # 대상 마운트가 없으면 findmnt는 1을 반환해요.
    mounts=$(cce_cmd findmnt -rn -t nfs,nfs4 -o TARGET) || mount_status=$?
    if (( mount_status > 1 )) || ! command -v findmnt >/dev/null; then
        cce_manual nfs.mounts findmnt 'NFS 마운트 목록을 확인하지 못했습니다.'
        return
    fi
    if ! cce_service_present && [[ -z $mounts ]]; then
        cce_record nfs.service 'systemctl, ss, findmnt' '불필요한 NFS 서비스 비활성' '관련 유닛, 리스너 및 NFS 마운트 없음' pass
        return
    fi

    if [[ -n $mounts ]]; then
        cce_manual nfs.usage findmnt 'NFS 클라이언트 마운트가 있습니다. 업무상 사용 여부와 관련 데몬을 확인하세요.'
    elif ! exports=$(cce_cmd exportfs -v); then
        cce_manual nfs.exports 'exportfs -v' 'NFS 서비스가 발견됐지만 활성 공유 목록을 확인하지 못했습니다.'
    elif [[ -n $exports ]]; then
        cce_manual nfs.exports 'exportfs -v' 'NFS 공유가 있습니다. 업무상 필요한 공유인지 확인하고 필요 시 U-40을 점검하세요.'
    else
        cce_manual nfs.service 'systemctl, ss, exportfs, findmnt' '관련 서비스는 활성 상태지만 현재 공유나 마운트는 없습니다. 예정된 작업이나 다른 의존성이 있는지 확인하세요.'
    fi
}

cce_run_check "$@"
