# CCE 미준수 항목 일괄 조치

관리 화면의 **항목별 Ansible 명령**은 승인된 CCE-UNIX와 CCE-DBMS 스냅샷에서 fix를 실행합니다. 단일 항목 명령과 새·기존 백업의 복구 절차는 [CCE 항목별 조치](../../ansible/docs/cce-remediation.md)를 참고하세요.

`ansible/audit/remediate-cce.yml`은 한 대상 서버의 Unix, Nginx, PostgreSQL 미준수 항목을 한 번에 받아 조치합니다. 각 코드는 적용 직전에 같은 CCE 저장소의 점검 스크립트로 다시 확인합니다. 변경 뒤에도 같은 스크립트를 실행해 `pass`인지 판정합니다. 미리 `pass`로 바뀐 항목은 건너뜁니다.

현재 `ansible/audit/files/kisa_controls.json`에는 Unix 67개, Nginx 20개, PostgreSQL 12개 코드가 등록돼 있습니다. 99개 모두 코드별 조치 안내, 필요한 서버별 입력값, 허용된 작업 형식이 연결돼 있습니다. 전체 조치 정의를 확인하려면 다음 명령을 실행합니다.

```sh
python3 ansible/audit/files/remediate_cce.py --list-controls
```

## 입력 파일

VM별 CCE 저장소 경로, 실패 코드와 조치 정책은 Git에 올리지 않는 `.local/` 아래 파일에 둡니다. 아래 예시에서 저장소 경로는 `check/` 디렉터리를 포함하는 CCE 저장소의 루트입니다. 조치 대상에서 점검할 때 승인한 것과 같은 커밋을 지정합니다.

모든 점검 코드의 정책 틀은 `ansible/audit/`에서 생성할 수 있습니다. 각 코드에 `required_inputs`, `allowed_actions`, 수동 검토 여부와 입력 틀이 포함됩니다.

```sh
mkdir -p ../../.local
python3 files/remediate_cce.py --policy-template > ../../.local/cce-remediation-policy.json
```

사람이나 서버마다 다른 정책을 쓰려면 생성한 파일을 복사해 `.local/`에 별도 보관하고, 담당 코드의 기준값과 조치만 채웁니다.

```yaml
cce_apply: false
cce_remediation_findings:
  - scope: unix
    code: U-16
    status: fail
  - scope: web
    code: WEB-16
    status: fail
  - scope: dbms
    code: D-08
    status: fail

cce_remediation_repositories:
  unix: /local/path/CCE-UNIX
  web: /local/path/CCE-WEB
  dbms: /local/path/CCE-DBMS
```

`findings`에는 현재 CCE 보고서에서 `fail`인 코드만 넣습니다. 각 항목의 `scope`는 `unix`, `web`, `dbms` 중 하나입니다. 여러 범위를 같은 목록에 넣어 실행할 수 있습니다. 정책 기준값이 필요한 점검은 `cce_remediation_policy.baseline`에 항목별 기준을 둡니다.

## 계획 확인과 적용

`cce_apply` 기본값은 `false`입니다. 이 상태에서 플레이북은 현재 점검 결과와 예정 조치만 출력합니다. VM별 입력 파일을 만든 뒤 `ansible/audit/`에서 실행합니다.

```sh
ansible-playbook -i 'target,' remediate-cce.yml \
  -e @../../.local/cce-remediation-vars.yml \
  -e @../../.local/cce-remediation-policy.json
```

계획을 확인한 뒤 실제 조치를 적용하려면 입력 파일의 `cce_apply`를 `true`로 바꿉니다. 플레이북은 해당 파일의 CCE `check/` 디렉터리만 대상 서버에 임시 복사하고, 작업이 끝나면 점검 파일과 정책 파일을 지웁니다.

## 조치기와 서버별 정책

기본 조치기는 아래 항목을 처리합니다.

| 범위 | 코드 | 기본 처리 |
| --- | --- | --- |
| Unix | U-16, U-18, U-19, U-20, U-21, U-22, U-29 | 대상 파일의 소유자를 `root`로 맞추고 CCE 기준 권한 적용 |
| Unix | U-30 | 시스템 로그인 설정에서 단순 숫자로 지정한 미준수 `UMASK`를 `022`로 설정 |
| Unix | U-37 | 점검 근거에 나온 cron·at 파일의 소유자를 `root`로 맞추고 기준 권한 적용 |
| Nginx | WEB-04, WEB-16, WEB-18, WEB-19 | 활성 설정의 `autoindex`, `server_tokens`, `dav_methods`, `ssi`를 `off`로 설정하고 문법 검사 후 reload |
| PostgreSQL | D-08 | 기존 저장 비밀번호가 모두 SCRAM일 때 `password_encryption` 기본값을 SCRAM-SHA-256으로 변경하고 reload |

PostgreSQL에 SCRAM 이외의 저장 비밀번호가 남아 있으면 D-08 조치기는 기본값만 바꾸지 않고 멈춥니다. 계정별 비밀번호 변경과 애플리케이션 접속 확인이 필요하기 때문입니다. Nginx 설정을 바꾼 뒤 재점검이 통과하지 않으면 파일을 복구하고 reload합니다. 파일 백업은 대상 서버의 `/var/backups/albatross-cce/`에 저장합니다.

나머지 69개는 코드별 서버 입력을 받은 뒤 제한된 정책 작업을 실행합니다. U-05, U-09, U-10, U-26, U-28, U-32, U-43, U-45, U-49, U-64, WEB-25, D-04, D-06, D-11, D-20, D-25는 계정·네트워크·업데이트·데이터 의존성을 자동으로 안전하게 판단할 수 없어 `manual_required`로 남깁니다. 이 코드에는 자동 변경을 실행하지 않습니다. 이 구분은 `--list-controls` 출력의 `profile`, `required_inputs`, `allowed_actions`, `manual_only`에서 확인할 수 있습니다.

정책 입력은 임의 명령을 실행하지 않습니다. 먼저 해당 항목의 `inputs`에 모든 `required_inputs` 값을 채운 뒤, `actions`에 그 코드의 `allowed_actions`에 적힌 작업만 지정합니다. 입력값은 운영 기준을 확인하기 위한 기록이고, 실제 변경할 경로·계정·설정은 `actions`에 적습니다. 정책에서 필수 입력이 비어 있거나 허용되지 않은 작업 형식을 쓰면 조치를 거부합니다.

| 작업 형식 | 입력값 | 동작 |
| --- | --- | --- |
| `file_permissions` | 정확한 파일 경로, 소유자·그룹·8진수 권한 | 기존 일반 파일의 소유자와 권한 변경 |
| `path_permissions` | 정확한 파일 또는 디렉터리 경로, 소유자·그룹·8진수 권한 | 기존 파일 또는 디렉터리의 소유자와 권한 변경 |
| `managed_block` | 기존 파일 경로, 시작·끝 표식, 본문 | 표식 사이의 설정 블록 추가 또는 교체 |
| `sudoers_block` | `/etc/sudoers` 또는 `/etc/sudoers.d/` 파일과 관리 블록 | 관리 블록 적용 후 `visudo` 문법 검사 |
| `systemd_service` | `.service` 유닛, 시작/중지, 부팅 활성 여부 | 서비스 상태와 부팅 설정 변경 |
| `systemd_reload` | `.service` 유닛 | 서비스에 설정 reload 요청 |
| `postgresql_setting` | PostgreSQL 설정 이름과 값 | `ALTER SYSTEM` 적용 후 reload |
| `postgresql_role_login` | 역할 목록, `no_login` | 지정 역할에 `NOLOGIN` 적용 |
| `linux_account_shell` | 계정 목록, `nologin` 또는 `false` 셸 | 지정 계정의 로그인 셸 변경 |
| `linux_group_members` | 그룹과 승인된 구성원 목록 | 그룹의 보조 구성원을 승인 목록에 맞춤 |
| `pwconv` | 추가 입력 없음 | 변경 전 계정 파일을 백업하고 shadow 암호 정보 정리 |
| `quarantine_file` | 정확한 일반 파일 경로 | 파일을 같은 디렉터리의 숨김 격리 폴더로 이동 |

아래는 정책 입력의 형식 예시입니다. 꺾쇠 괄호로 표시한 값은 그대로 쓰지 말고, 점검 근거와 승인된 서버 기준에 맞는 코드·경로·권한으로 바꿉니다.

```yaml
cce_remediation_policy:
  controls:
    U-08:
      inputs:
        approved_administrators: ["<승인된 관리자 계정>"]
        primary_gid_zero_accounts: "<기본 GID 0 계정 검토 결과>"
      operator_note: "<승인된 기준 또는 변경 기록>"
      actions:
        - type: linux_group_members
          group: wheel
          members: ["<승인된 관리자 계정>"]
```

위 값은 형식 예시이므로 꺾쇠 괄호 값을 실제 계정과 승인된 정책으로 바꾸기 전에는 적용하지 않습니다. 정책 파일의 조치 예시는 실제 점검 근거와 운영 기준에 맞춰 작성해야 합니다. 예를 들어 `managed_block`의 본문은 해당 서비스 설정 문법과 올바른 설정 문맥을 따라야 합니다. 파일 기반 작업은 변경 전에 백업합니다. 적용 후 같은 항목이 `pass`가 아니면 가능한 변경을 되돌립니다. 정책 입력이 없으면 `needs_policy`, 점검 결과가 불명확하면 `check_unknown`, 수동 조치가 필요한 코드는 `manual_required`로 남깁니다. 각 상태는 해결되지 않은 결과이므로 실행 종료 코드는 `1`입니다.

모든 결과는 항목별 `before`, 조치, 백업 위치, `after`, 최종 상태를 JSON으로 출력합니다. 전체 항목이 양호하거나 적용 전에 이미 양호하면 종료 코드 `0`, 입력 정책이 빠졌거나 재점검이 통과하지 못하면 `1`을 반환합니다. 실행 입력이 잘못된 경우는 `2`입니다.
