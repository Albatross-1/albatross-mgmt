# CCE 항목별 조치

관리 화면에서 **CCE 점검**을 열면 CCE-UNIX, CCE-WEB, CCE-DBMS의 `main`을 확인합니다. 각 저장소에서 `check/`와 `fix/`를 같은 커밋으로 가져옵니다. 점검을 시작한 뒤에는 그 버전을 유지합니다. 보고서에서 조치할 때는 조치 계약 v2와 `--describe`를 검증한 스크립트만 사용합니다.

## 콘솔에서 조치

현재 보고서의 취약 UNIX 항목에서 **조치 실행**을 누르면 워커가 미리보기만 실행합니다. 변경 계획이 표시되면 적용을 확인합니다. SSH·인증·shadow에 영향이 있는 항목은 설명을 읽고 동의에 체크해야 적용을 요청할 수 있습니다. 워커는 적용 전에 계획을 다시 확인합니다. 계획이 달라졌다면 새 미리보기를 요청해야 합니다.

적용 결과에는 같은 스냅샷의 재점검 판정과 백업 ID가 표시됩니다. 원래 보고서가 갱신돼도 **롤백**은 백업을 만들 때 사용한 커밋에서 조치 스크립트를 읽습니다. 설정이나 대상 등록이 달라져 롤백할 수 없으면 오류를 표시합니다.

수동 항목은 설명, 영향, 입력값과 예시를 보여줍니다. 점검에서 계정 후보를 찾았다면 목록에 표시합니다. 적용 명령이나 롤백 명령을 복사한 뒤 꺾쇠로 표시한 값을 확인한 값으로 바꿉니다.

## 미리보기, 적용, 롤백

`ansible/audit/`에서 실행합니다. 인벤토리 호스트 한 대를 선택하고 해당 실행본의 [고정 SHA 파일](../audit/files/cce_unix_revision.txt) 첫 줄을 사용합니다. 웹 워커는 점검마다 이 파일을 따로 준비합니다. 직접 실행할 때는 파일 값과 보고서의 저장소별 SHA가 일치하는지 확인하세요. 두 값이 다르면 보고서에서 조치하세요. 컨트롤러에 고정 커밋을 담은 로컬 Git 저장소가 있다면 `kisa_cce_repository`로 지정할 수 있습니다. 생략하면 플레이북이 CCE-UNIX 공식 저장소에서 승인 SHA를 가져옵니다.

```sh
CCE_SHA=$(head -n 1 files/cce_unix_revision.txt)
ansible-playbook -i deployment.json remediate-kisa.yml --limit web-a \
  -e kisa_control=U-16 -e "kisa_cce_sha=$CCE_SHA"

ansible-playbook -i deployment.json remediate-kisa.yml --limit web-a \
  -e kisa_control=U-16 -e "kisa_cce_sha=$CCE_SHA" -e kisa_apply=true

ansible-playbook -i deployment.json remediate-kisa.yml --limit web-a \
  -e kisa_control=U-16 -e "kisa_cce_sha=$CCE_SHA" \
  -e kisa_rollback=true -e kisa_backup_id=BACKUP_ID
```

기본 동작은 미리보기입니다. 적용 결과의 `backup_id`를 기록해 두고 롤백 때 같은 SHA와 함께 넘깁니다. 결과 JSON은 화면에 출력하며, `albatross_change_path`를 주면 검증한 결과를 컨트롤러에 저장합니다. 적용·롤백 실패 결과도 검증에 통과하면 먼저 저장하고 플레이북을 실패로 끝냅니다.

U-01·03·06을 적용하려면 영향을 확인한 뒤 `kisa_accept_access_impact=true`를 넘깁니다. U-18에서 shadow 그룹 접근에 동의하려면 `kisa_accept_shadow_group_impact=true`를 지정합니다. CCE-UNIX는 RedHat 계열에서 조치 정책을 선택하고 Ubuntu·Debian에서는 기본으로 점검만 합니다. 인벤토리의 `kisa_shadow_policy`로 정책을 재정의할 수 있습니다. 정책 객체를 직접 지정할 때는 `kisa_policy`를 사용합니다. 예를 들어 배너 문구는 `-e '{"kisa_policy":{"login_banner":"Authorized access only."}}'`로 넘깁니다.

수동 항목은 대상과 입력값을 확인하고 `kisa_manual_confirm=true`를 전달한 뒤 적용합니다. 입력값은 `kisa_inputs`에 넣습니다. U-10은 예를 들어 `-e '{"kisa_inputs":{"account":["alice:1101"]}}'`로 대상과 새 UID를 지정합니다.

`recheck.yml`은 점검만 실행합니다. 관리 워커가 `target` 인벤토리와 `albatross_cce_archive`, `albatross_report_path`를 준비합니다. auditd를 수정하려면 `kisa_control=linux.auditd.service`를 지정해 조치 플레이북을 사용하세요.

## Nginx 항목 조치 (CCE-WEB)

점검을 시작할 때 고정한 [CCE-WEB 커밋](../audit/files/cce_web_revision.txt)의 점검 파일과 조치 스크립트, `fix/remediation_guides.json`을 함께 사용합니다. 콘솔에서 Nginx를 점검한 호스트의 WEB-04·16·18·19 변경 계획을 확인하고 적용하거나 백업으로 롤백할 수 있습니다. WEB-18·19는 서비스 영향에 대한 동의가 필요합니다. 적용과 롤백 후 같은 호스트의 Nginx를 재점검합니다. 나머지 항목은 수동 조치 안내를 제공합니다.

## PostgreSQL 항목 조치 (CCE-DBMS)

D 항목도 같은 방식으로 조치합니다. 워커는 점검에 사용한 커밋을 실행본의 [CCE-DBMS 고정 SHA 파일](../audit/files/cce_dbms_revision.txt)에 기록합니다. 이후 `main`이 바뀌어도 조치와 재점검은 이 커밋을 씁니다.

| 항목 | 콘솔 동작 | 실행할 서버 | 필요한 기준값 | 동의 |
|---|---|---|---|---|
| D-02 | 허용 목록에 없는 로그인 역할 잠금 | primary | `allowed_roles` | 항상 |
| D-03 | 지정한 역할에 비밀번호 만료일 설정 | primary | `expiry_roles`, `max_password_days` | 항상 |
| D-08 | `password_encryption`을 SCRAM으로 변경 | primary와 standby 각각 | 없음 | 없음 |
| D-14 | 주요 파일 권한 축소 | primary와 standby 각각 | 없음 | 없음 |
| D-26 | 감사 로그 설정 적용 | primary와 standby 각각 | `required_settings` | 미리보기 계획이 요구할 때 |
| D-01·04·06·10·11·20·25 | 수동 조치 안내 | 안내에 표시 | 없음 | 없음 |

- 기준값: 점검과 같은 [기준값 파일](../audit/README.md#점검-기준값인자)에서 해당 항목의 값만 서버로 보냅니다. 필요한 값이 없거나 비어 있으면 API가 미리보기와 적용을 `422`로 거부합니다. 롤백에는 기준값이 필요 없습니다. UNIX 항목의 기준값은 조치에 넘기지 않으며, U-38의 허용 서비스 목록만 예외입니다.
- 건너뜀: D-02와 D-03을 standby에서 실행하면 아무것도 바꾸지 않고 건너뜀으로 표시합니다. primary 서버의 보고서에서 다시 실행하세요.
- 부분 적용: 자동으로 바꿀 수 있는 설정을 적용했지만 수동 조치가 남은 상태입니다. 실패가 아니며 백업 ID로 롤백할 수 있습니다. 재점검에서는 남은 항목 때문에 취약으로 나올 수 있습니다.
- 역할 직접 지정: 콘솔과 플레이북은 `--role`을 받지 않습니다. 접속 세션이 있는 역할을 잠그려면 영향을 확인한 뒤 DB 서버에서 CCE-DBMS 조치 스크립트를 직접 실행하세요.

D-02를 실행하기 전에 기준값 `allowed_roles`에 앱 계정 `albatross_app`이 있는지 확인하세요. 빠져 있으면 접속 세션이 없는 순간에 앱 계정이 잠금 대상이 될 수 있습니다.

플레이북을 직접 실행할 때는 기준값을 `kisa_baseline`으로 넘깁니다. D-26에서 동의가 필요하면 `kisa_accept_access_impact=true`도 지정합니다.

```sh
CCE_SHA=$(head -n 1 files/cce_dbms_revision.txt)
ansible-playbook -i deployment.json remediate-kisa.yml --limit db-a \
  -e kisa_control=D-26 -e "kisa_cce_sha=$CCE_SHA" \
  -e '{"kisa_baseline":{"D-26":{"required_settings":{"log_connections":"on"}}}}'
```

## 기존 백업 복구

새 계약의 백업 기본 경로는 `/var/backups/kisa/<항목>/<백업-ID>/`입니다. 인벤토리에서 `kisa_backup_root`를 지정할 수 있습니다.

기존 관리 앱이 만든 백업은 생성 당시의 관리 앱 커밋과 인벤토리에서 복구하세요. 해당 커밋을 별도 Git 작업 트리에서 열고 기존 `remediate-kisa.yml`에 `kisa_rollback=true`를 넘깁니다. 기존 경로가 `/var/backups/albatross-kisa`였다면 같은 경로를 `kisa_backup_root`로 지정합니다. 이전 앱 형식과 CCE-UNIX 계약 v2 백업 형식은 서로 호환되지 않습니다.
