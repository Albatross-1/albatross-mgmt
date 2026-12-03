# CCE 항목별 조치

명령은 `ansible/audit/`에서 실행합니다.

[remediate-kisa.yml](../audit/remediate-kisa.yml)에 인벤토리의 호스트 한 대와 KISA 코드를 넘깁니다. 먼저 계획을 읽고 적용할 때만 `kisa_apply=true`를 전달합니다. 배포 인벤토리와 검증한 SSH 호스트 키를 사용합니다.

관리 화면의 `WEB-16` 조치는 이 플레이북에서 읽어 온 변경 계획을 보여줍니다. 워커는 확인한 계획의 설정 지문을 적용 시 전달합니다. 설정과 판정이 일치하면 주 설정 파일을 검증하고 Nginx를 reload한 뒤 응답을 다시 확인합니다.

```sh
ansible-playbook -i deployment.json remediate-kisa.yml --limit NODE_ID -e kisa_control=WEB-16
ansible-playbook -i deployment.json remediate-kisa.yml --limit NODE_ID -e kisa_control=WEB-16 -e kisa_apply=true
```

| 항목 | 스크립트가 하는 작업 |
| --- | --- |
| U-16 · U-19 · U-20 · U-21 · U-22 · U-29 | 정해진 표준 파일 경로의 소유자와 초과 권한을 보정하고 다시 확인합니다. 파일을 새로 만들지 않습니다. |
| WEB-04 · WEB-16 · WEB-18 · WEB-19 | 표준 `/etc/nginx/nginx.conf`의 해당 지시자를 변경하고 검증·reload합니다. 포함 파일에서 활성화한 옵션은 구성 원본에서 직접 조치합니다. |
| D-08 | 로컬 소켓 5432의 실행 클러스터에서 신규 비밀번호 저장 방식을 SCRAM으로 정하고 reload합니다. 기존 비밀번호가 남으면 승인된 방식으로 계정별 재발급과 앱 접속 검증을 진행합니다. |

작업 출력에서 변경 여부와 선택한 항목의 판정 근거를 확인할 수 있습니다. MGMT에서 **같은 범위 재점검**을 누르면 현재 보고서가 갱신됩니다. 설정 원본을 관리하는 Ansible 템플릿이 있다면 승인한 변경을 그 원본에도 반영합니다.

[recheck.yml](../audit/recheck.yml)은 auditd가 필요할 때 OS 패키지로 설치하고 부팅 활성화 및 가동 상태를 설정한 뒤 재점검합니다. 관리 API는 Ubuntu 24.04, Rocky Linux 9, Amazon Linux 2023에서 `allow_auditd_repair`가 설정된 호스트의 직전 Linux 보고서를 확인해 이 작업을 요청합니다.
