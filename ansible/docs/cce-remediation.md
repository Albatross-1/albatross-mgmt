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
| U-16 · U-18 · U-19 · U-20 · U-21 · U-22 · U-29 | 정해진 표준 파일 경로의 소유자와 초과 권한을 보정하고 다시 확인합니다. 파일을 새로 만들지 않습니다. |
| U-04 · U-05 · U-10 · 감사 서비스 | `U-xx.sh` 또는 `auditd.sh`가 기본으로 미리보기하고, `kisa_apply=true`일 때만 변경합니다. 파일과 계정 데이터베이스는 변경 전에 기본 경로인 `/var/backups/kisa/`에 root 전용으로 백업합니다. `kisa_rollback=true`는 해당 항목의 마지막 백업을 복구합니다. |
| WEB-04 · WEB-16 · WEB-18 · WEB-19 | 표준 `/etc/nginx/nginx.conf`의 해당 지시자를 변경하고 검증·reload합니다. 포함 파일에서 활성화한 옵션은 구성 원본에서 직접 조치합니다. |
| D-08 | 로컬 소켓 5432의 실행 클러스터에서 신규 비밀번호 저장 방식을 SCRAM으로 정하고 reload합니다. 기존 비밀번호가 남으면 승인된 방식으로 계정별 재발급과 앱 접속 검증을 진행합니다. |

작업 출력에서 변경 여부와 선택한 항목의 판정 근거를 확인할 수 있습니다. MGMT에서 **같은 범위 재점검**을 누르면 현재 보고서가 갱신됩니다. 설정 원본을 관리하는 Ansible 템플릿이 있다면 승인한 변경을 그 원본에도 반영합니다.

UNIX 자동 판정 조치는 다음처럼 실행합니다. `kisa_control`만 지정하면 미리보기입니다. 파일 조치는 `U-16`, `U-18`, `U-19`, `U-20`, `U-21`, `U-22`, `U-29`를 받습니다. `U-04`는 `pwconv`를 사용합니다. `U-05`와 `U-10`은 운영자가 영향 범위를 확인한 계정별 `이름:새UID` 목록이 필요합니다.

```sh
ansible-playbook -i deployment.json remediate-kisa.yml --limit NODE_ID -e kisa_control=U-16
ansible-playbook -i deployment.json remediate-kisa.yml --limit NODE_ID -e kisa_control=U-16 -e kisa_apply=true
ansible-playbook -i deployment.json remediate-kisa.yml --limit NODE_ID -e kisa_control=U-16 -e kisa_rollback=true
ansible-playbook -i deployment.json remediate-kisa.yml --limit NODE_ID -e '{"kisa_control":"U-10","kisa_apply":true,"kisa_accounts":["alice:1101","bob:1102"]}'
ansible-playbook -i deployment.json remediate-kisa.yml --limit NODE_ID -e kisa_control=linux.auditd.service -e kisa_apply=true
```

계정 UID를 바꿀 때는 파일 소유권과 예약 작업, 서비스 유닛, 애플리케이션 의존성을 확인합니다. U-05로 홈 소유권도 바꾸려면 `kisa_u05_chown_home=true`를 넘깁니다. CLI에서는 `--chown-home`을 사용합니다. 전용 홈 아래에서 기존 UID 소유 파일을 찾아 옮깁니다. 시스템 경로나 여러 계정이 사용하는 홈은 거부합니다.

U-18은 `kisa_apply=true`를 요청하고 유효 정책이 `enforce-0400`일 때 `/etc/shadow`를 0400 이하로 조치합니다. 스크립트를 직접 실행할 때 쓰는 옵션은 `--accept-shadow-group-impact`입니다. Debian 계열의 `root:shadow 0640`에서는 PAM 또는 shadow 그룹에서 이용하던 접근 권한이 사라질 수 있습니다. 조치 JSON의 `detail`에 근거를 기록합니다.

KISA 2026 가이드 46~47쪽의 U-20 기본 판정은 (x)inetd 설정을 root 소유 및 0600 이하로 요구합니다. Linux 조치 사례는 `xinetd.d`와 `/etc/systemd/`의 파일에도 같은 기준을 적용합니다. 점검과 조치는 이 트리의 일반 파일을 같은 방식으로 선정합니다. 48쪽의 U-21 권한 기준은 rsyslog 드롭인에도 적용합니다. syslog 설정이 없고 journald만 가동 중이면 JSON에 `status=unknown`, `assessment=not_applicable`을 기록합니다. 콘솔과 보고서는 이를 해당 없음으로 집계합니다. [KISA 2026 상세가이드](https://www.krcert.or.kr/kr/bbs/view.do?bbsId=B0000127&menuNo=205021&nttId=71928)

환경별 값은 인벤토리 옆 `group_vars/all/kisa.yml`에 둡니다. 기존 Albatross 백업을 계속 사용하려면 해당 인벤토리에 `kisa_backup_root: /var/backups/albatross-kisa`를 지정하세요. `kisa_u05_chown_home`의 기본값은 `false`입니다. 대상 서버에 Python 3.9 이상을 준비하고, 여러 경로가 있다면 `ansible_python_interpreter`로 선택합니다.

[저장소의 공통 설정](../audit/group_vars/all/kisa.yml)은 대상 호스트에서 수집한 OS 계열을 사용합니다. RedHat 계열(Rocky, Amazon Linux 2023 등)은 `enforce-0400`이 기본입니다. Debian과 Ubuntu를 비롯한 다른 계열은 `inspect`가 기본이므로 `root:shadow 0640` 권한을 유지합니다. `vmware` 같은 외부 서버 그룹도 같은 기준을 따릅니다.

인벤토리에 `kisa_shadow_policy`를 명시하면 공통 기본값보다 우선합니다. 예를 들어 VMware 그룹 전체를 점검만 하려면 인벤토리 옆 `group_vars/vmware.yml`에 다음 값을 지정합니다.

```yaml
kisa_shadow_policy: inspect
```

`linux.auditd.service`의 마지막 백업을 복구하려면 `kisa_rollback=true`를 넘깁니다. auditd가 부팅 시 시작하도록 설정하고 systemd로 가동합니다. 중지에는 `service auditd stop`을 먼저 쓰고, 계속 실행 중이면 `auditctl --signal stop`을 사용합니다. 복구 뒤 패키지와 유닛 상태, 확인 가능한 커널 감사 상태가 백업과 다르면 JSON의 `detail`에 기록합니다.

[recheck.yml](../audit/recheck.yml)은 auditd를 활성화한 뒤 점검 근거를 수집합니다. 수집 없이 auditd만 활성화하려면 `kisa_recheck_collect=false`를, auditd를 건드리지 않고 보고서만 수집하려면 `kisa_recheck_enable_auditd=false`를 넘깁니다. 관리 API는 `allow_auditd_repair`가 설정된 호스트의 직전 Linux 보고서를 확인해 이 작업을 요청합니다. 워커는 CCE 아카이브와 보고서 경로를 전달합니다.

단독으로 실행할 때는 인벤토리에 `target` 그룹을 두고 `albatross_cce_archive`와 `albatross_report_path`를 Ansible 컨트롤러의 경로로 지정하세요. 아카이브에는 점검 모듈과 실행할 스크립트, 해당 스크립트가 사용하는 라이브러리가 들어 있어야 합니다. 두 변수 중 하나라도 빠지면 호스트에 접속하기 전에 실행이 중단됩니다.

```sh
ansible-playbook -i recheck-inventory.yml recheck.yml --limit NODE_ID \
  --extra-vars 'albatross_cce_archive=/path/to/cce-stage.tar.gz albatross_report_path=/path/to/report.json'
```
