# CCE 항목별 조치

관리 화면에서 CCE-UNIX의 `main`을 동기화합니다. 관리 앱은 [고정 SHA 파일](../audit/files/cce_unix_revision.txt)에 적힌 승인 커밋에서 `check/`와 `fix/`를 함께 가져옵니다. 현재 고정값에는 조치 계약 v2와 U-43 NIS 판정 수정이 모두 포함됩니다. UNIX 보고서는 점검에 사용한 스냅샷에 계약 v2와 유효한 `--describe`가 있는 경우에만 항목별 Ansible 명령을 표시합니다.

## 콘솔에서 조치

현재 보고서의 취약 UNIX 항목에서 **조치 실행**을 누르면 워커가 미리보기만 실행합니다. 변경 계획이 표시되면 적용을 확인합니다. SSH·인증·shadow에 영향이 있는 항목은 설명을 읽고 동의에 체크해야 적용을 요청할 수 있습니다. 워커는 적용 전에 계획을 다시 확인합니다. 계획이 달라졌다면 새 미리보기를 요청해야 합니다.

적용 결과에는 같은 스냅샷의 재점검 판정과 백업 ID가 표시됩니다. 해당 스냅샷으로 계속 운영 중이라면 원래 점검 보고서가 갱신된 후에도 항목의 **롤백** 버튼으로 복원할 수 있습니다. 설정이나 대상 등록이 달라져 롤백할 수 없으면 오류를 표시합니다.

수동 항목은 설명, 영향, 입력값과 예시를 보여줍니다. 점검에서 계정 후보를 찾았다면 목록에 표시합니다. 적용 명령이나 롤백 명령을 복사한 뒤 꺾쇠로 표시한 값을 확인한 값으로 바꿉니다.

## 미리보기, 적용, 롤백

`ansible/audit/`에서 실행합니다. 인벤토리 호스트 한 대를 선택하고 보고서에 표시된 SHA를 넘깁니다. 컨트롤러에 고정 커밋을 담은 로컬 Git 저장소가 있다면 `kisa_cce_repository`로 지정할 수 있습니다. 생략하면 플레이북이 CCE-UNIX 공식 저장소에서 승인 SHA를 가져옵니다.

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

`recheck.yml`은 점검만 실행합니다. 관리 워커가 `target` 인벤토리와 `albatross_cce_archive`, `albatross_report_path`를 준비합니다. auditd를 수정하려면 `kisa_control=linux.auditd.service`를 지정해 조치 플레이북을 사용하세요. WEB-16의 확인한 계획 적용과 나머지 WEB·DBMS 단일 조치는 기존 실행기를 사용합니다.

## 기존 백업 복구

새 계약의 백업 기본 경로는 `/var/backups/kisa/<항목>/<백업-ID>/`입니다. 인벤토리에서 `kisa_backup_root`를 지정할 수 있습니다.

기존 관리 앱이 만든 백업은 생성 당시의 관리 앱 커밋과 인벤토리에서 복구하세요. 해당 커밋을 별도 Git 작업 트리에서 열고 기존 `remediate-kisa.yml`에 `kisa_rollback=true`를 넘깁니다. 기존 경로가 `/var/backups/albatross-kisa`였다면 같은 경로를 `kisa_backup_root`로 지정합니다. 이전 앱 형식과 CCE-UNIX 계약 v2 백업 형식은 서로 호환되지 않습니다.
