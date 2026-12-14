# PostgreSQL 백업과 복구

## Primary 역할 전환

Patroni 클러스터의 계획된 Primary 전환은 `patronictl switchover`로만 수행합니다. 이 저장소의 [Ansible DB 역할](../deployment/roles/example_db/tasks/main.yml)은 일반 PostgreSQL과 앱 계정을 준비합니다. 아래 S3 복원 절차는 별도의 대기 EC2에 백업을 복원하는 절차입니다.

## Patroni의 S3 백업

S3 백업을 켜면 Ansible이 선택한 스택의 Terraform 인벤토리에서 버킷과 리전을 읽습니다. 서비스 가동 마지막에 현재 Primary에서 `pg_dump`를 실행합니다. 두 DB에는 매일 오전 3시(KST)로 `albatross-db-backup.timer`를 등록합니다. 각 노드는 실행할 때 Patroni 상태와 PostgreSQL 쓰기 가능 여부를 확인합니다. Standby는 건너뛰며 다음 예약 시각에 Primary인 노드가 백업을 맡습니다.

장애 전환이 끝난 뒤 복구된 기존 Primary는 새 Primary의 복제본으로 합류합니다. 계획해서 역할을 되돌릴 때는 위의 `patronictl switchover` 절차를 사용합니다.

`backups/<backup_id>/data.dump`를 먼저 올리고, 같은 경로의 `manifest.json`을 마지막에 올립니다. 매니페스트에는 백업을 만든 EC2 ID, 생성 시각, 덤프 크기, SHA-256이 들어갑니다. 덤프 도중 Primary 역할을 잃으면 완료 매니페스트를 올리지 않습니다.

이미 가동 중인 DB에 백업만 등록하려면 저장소 루트에서 아래처럼 실행합니다. 해당 스택의 DB 두 대가 담긴 배포 인벤토리와 그 스택의 Vault 변수 파일을 사용합니다. 인벤토리의 S3 설정으로 초기 백업이 실제 실행됩니다.

```sh
ansible-playbook -i /path/to/deployment.json ansible/deployment/backup-db.yml \
  --ask-vault-pass -e @/path/to/workloads.vault.yml
```

두 DB에서 `systemctl list-timers albatross-db-backup.timer`로 다음 시각을 확인합니다. S3 백업 상세에 표시되는 원본 서버는 완료 매니페스트의 EC2 ID입니다.

## 재구성한 Patroni의 자동 복원

`target-v2-amazon`과 `target-v2-ubuntu`를 같은 관리 VM의 같은 스택 카드에서 삭제하고 다시 구성하면, 서비스 가동이 보존된 S3 백업을 자동으로 복원합니다. 단일 DB 구성, CLI로 삭제한 스택, 다른 관리 VM이나 새로 만든 카드는 대상이 아닙니다.

[deploy-patroni-app-db.yml](../deployment/deploy-patroni-app-db.yml)이 빈 앱 DB를 만들기 전에 현재 쓰기 노드에서 확인합니다.

| 상태 | 처리 | 콘솔의 `status` |
| --- | --- | --- |
| 앱 DB가 이미 있음 | S3를 조회하지 않고 기존 데이터 유지. 비어 있는 DB도 덮어쓰지 않음 | `database_exists` |
| 앱 DB도 백업도 없음 | 처음 구성할 때처럼 빈 DB 생성 | `no_backup` |
| 앱 DB는 없고 백업이 있음 | 최신 백업 복원 | `restored` |
| S3 조회, 체크섬, 복원, 소유자 확인 실패 | 빈 DB를 만들지 않고 배포 중단, 이유 표시 | 작업 실패 |

백업은 매니페스트의 `project`와 `database`가 현재 스택과 같은 것 중 `created_at`이 가장 최근인 것을 고릅니다. 재구성하면 EC2가 바뀌므로 원본 EC2 ID는 비교하지 않습니다. 관리 화면의 최신 백업과 복구 EC2용 `app.db_recovery --latest`는 지금처럼 원본 EC2 ID를 확인합니다.

복원은 임시 DB에서 진행합니다. 확인을 모두 통과하면 마지막에 앱 DB 이름으로 바꿉니다. Standby에는 스트리밍 복제로 반영되며 다시 만들지 않습니다. 이후 FastAPI 배포의 마이그레이션이 복원한 DB에 적용됩니다.

### 소유자와 권한

`pg_dump`와 `pg_restore`에 `--no-owner --no-privileges`를 쓰고, 복원할 때 `--role`로 앱 계정(웹이 만든 Vault에서는 `albatross_app`)을 지정합니다. 덤프에는 역할 정의가 없어서 원본의 소유자와 GRANT를 그대로 적용하면 새 클러스터에 없는 역할 때문에 실패할 수 있습니다. 이 방식에서는 모든 객체를 앱 계정이 만들고 소유합니다. 앱 계정과 비밀번호는 복원 직전에 Vault 값으로 준비합니다.

이름을 바꾸기 전에 DB, 스키마, 테이블, 시퀀스의 소유자와 앱 계정의 읽기·쓰기 권한을 확인합니다. PostgreSQL이 관리하는 `public` 스키마의 소유자는 `pg_database_owner`이며, DB 소유자인 앱 계정이 이 역할의 권한을 가집니다. 다른 소유자가 남아 있으면 복원을 취소합니다.

### 특정 백업 지정

최신 백업이 빈 DB처럼 원하지 않는 시점이면 스택의 Vault 변수 파일에 `db_restore_backup_id: "BACKUP_ID"`를 넣고 서비스를 가동합니다. 앱 DB가 이미 있으면 이 값도 무시합니다. 복원한 뒤에는 변수를 지우세요. 남겨 두면 다음 재구성에서도 같은 백업을 복원합니다.

## 인프라 삭제 직전의 자동 백업

콘솔에서 **인프라 삭제**를 실행하면 관리 API가 먼저 DB를 S3에 백업합니다. state에 Primary와 Standby DB가 있는 Patroni 스택에 적용합니다. 단일 DB 스택의 삭제는 전과 같습니다. `terraform/ubuntu`의 Patroni 구성도 백업하지만, 재구성할 때의 자동 복원은 `target-v2-amazon`과 `target-v2-ubuntu`에서만 동작합니다.

관리 API는 SSM으로 두 DB EC2의 `albatross-db-backup.service`를 실행합니다. Standby는 스스로 건너뜁니다. Primary가 출력한 백업 ID로 S3의 매니페스트를 읽고, 덤프 크기가 같을 때만 삭제를 시작합니다. 확인에 실패하면 Terraform state와 AWS 리소스를 그대로 둡니다. 전체 제한 시간은 15분입니다.

| 상태 | 처리 |
| --- | --- |
| state에 DB EC2가 없음, PostgreSQL 설치 전, 백업 서비스와 앱 DB가 모두 없음 | 백업 없이 삭제하고 실행 기록에 이유를 남김 |
| DB EC2가 한 대라도 실행 중이 아님, SSM 끊김, PostgreSQL 중지 | 삭제 중단. 서버나 서비스를 켠 뒤 다시 삭제 |
| 앱 DB는 있지만 백업 서비스가 없음 | 삭제 중단. 서비스 가동을 다시 실행 |
| S3 백업 꺼짐, 버킷 없음, 권한 오류, 업로드 실패, 시간 초과, Primary 없음 | 삭제 중단, 이유 표시 |

**서비스가 켜진 상태에서 삭제하세요.** 서비스 중지는 DB도 멈추므로 중지한 뒤 삭제하면 백업이 실패합니다. 백업을 시작한 뒤에 쓴 데이터는 복원되지 않을 수 있습니다.

Terraform 삭제가 중간에 실패해 다시 삭제하면 새 백업부터 시도합니다. 새 백업이 실패하면 직전 삭제에서 확인한 백업을 사용합니다. 그 뒤에 구성 적용, 서비스 가동, 서버 복구 작업이 없었고 백업이 S3에 남아 있어야 합니다.

백업이 실패한 삭제 기록이 마지막 실행이면 콘솔에 **백업 없이 삭제**가 나타납니다. 확인창에서 마지막 성공 백업 시각을 보고 스택 이름을 입력해야 실행됩니다. 관리 DB의 실행 기록에 실패 이유와 실패한 실행 ID가 남습니다.

관리 VM의 AWS 계정에는 `ec2:DescribeInstances`, `ssm:DescribeInstanceInformation`, `ssm:SendCommand`(`AWS-RunShellScript` 문서와 DB EC2), `ssm:GetCommandInvocation`, 백업 버킷의 `s3:ListBucket`과 `s3:GetObject` 권한이 필요합니다.

## 삭제와 재구성의 실서버 확인 순서

실습 데이터만 있는 스택에서 진행합니다.

1. **코드 준비**: 관리 VM의 체크아웃을 확인할 브랜치로 바꾸고 저장소 루트에서 작업 트리의 Ansible을 쓰도록 등록합니다.

   ```sh
   MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update --ansible-source=worktree
   ```

   삭제 직전 백업은 관리 API와 웹 이미지에 들어 있습니다. 이 기능이 포함된 릴리스가 나오기 전에는 [로컬 이미지로 확인하는 절차](../../docs/operations/team-deploy.md#테스트-vm에서-로컬-이미지-확인)를 따릅니다. 예시의 API 이미지와 함께 `../web`도 빌드하고 핀 파일에 `MGMT_FE_IMAGE`를 추가합니다.

2. **데이터 생성**: 예시 웹에서 새 계정으로 가입해 로그인하고 아이템을 두 개 이상 만듭니다. 계정 이메일, 아이템 제목, 만든 시각을 적어 둡니다. 비밀번호는 기록에 남기지 않습니다. 관리 화면의 S3 백업 상세에서 버킷 이름도 적어 둡니다.
3. **자동 백업과 인프라 삭제**: 서비스가 켜진 상태에서 콘솔의 **인프라 삭제**를 실행합니다. 확인창에 서비스 상태와 백업 이후의 쓰기에 관한 안내가 나오는지 봅니다. 인프라 콘솔 로그에 `DB 백업 실행 중`, `DB 백업 확인 · <백업 ID> · <시각>`이 차례로 나오고, 그 뒤에 Terraform 삭제가 시작되어야 합니다. 시각이 2번의 생성 시각보다 늦은지 확인하고 백업 ID를 적습니다.

   백업이 실패하면 삭제가 시작되지 않습니다. 화면의 이유를 해결한 뒤 다시 삭제합니다. 이 확인에서는 **백업 없이 삭제**를 쓰지 않습니다. 백업만 따로 실행해 원인을 확인하려면 아래 ID와 리전을 실제 값으로 바꿉니다.

   ```sh
   command_id=$(aws ssm send-command --region REGION --instance-ids DB_A_ID DB_C_ID \
     --document-name AWS-RunShellScript \
     --parameters 'commands=["systemctl start albatross-db-backup.service"]' \
     --query Command.CommandId --output text)
   aws ssm list-command-invocations --region REGION --command-id "$command_id" \
     --query 'CommandInvocations[].[InstanceId,Status]' --output table
   ```

4. **삭제 결과 확인**: 완료 화면에 **삭제 전 DB 백업 · 완료**와 3번의 백업 ID, **DB 백업 보존**이 나오는지 확인합니다.
5. **재구성**: 같은 스택 카드에서 같은 구성으로 계획을 만듭니다. 콘솔에 `DB 백업 S3 재사용 예정`과 2번의 버킷 이름이 나오면 적용합니다. 다른 버킷을 새로 만드는 계획이면 적용하지 않습니다.
6. **서비스 가동**: **서비스 가동**을 누릅니다. 콘솔의 `앱 DB 복원 결과 표시`에서 `status`가 `restored`, `backup_id`가 3번의 값인지 확인합니다.
7. **로그인과 아이템 확인**: 2번의 계정과 기존 비밀번호로 로그인합니다. 아이템 수와 제목을 비교하고, 새 아이템을 하나 만들어 쓰기도 확인합니다.
8. **재배포 후 유지 확인**: **서비스 중지 → 서비스 가동**을 실행합니다. 작업 트리 모드에서는 배포 플레이북이 다시 실행됩니다. `status`가 `database_exists`이고 7번에서 만든 아이템까지 남아 있는지 확인합니다.
9. **마무리**: 팀 릴리스의 플레이북으로 돌아가려면 1번 명령에 `--ansible-source=release`를 지정합니다. 이 기능이 들어간 릴리스가 나오기 전에는 되돌린 플레이북이 자동 복원을 하지 않습니다.

복원이 실패하면 콘솔의 이유를 확인한 뒤 다시 가동합니다. 앱 DB가 만들어지지 않았다면 같은 확인부터 다시 시작합니다. `AccessDenied`는 최신 Terraform 구성이 적용되지 않았을 때 나올 수 있으므로 **인프라 구성**에서 DB 역할의 S3 읽기 정책 추가를 적용하세요.

## 기존 단일 DB의 S3 백업과 복구

관리 웹의 서비스 가동은 S3 백업이 설정된 단일 DB에도 초기 백업과 매일 오전 3시(KST) 일정을 등록합니다. 일정을 따로 운영하는 단일 DB는 `db_backup_daily: false`로 설치를 건너뛸 수 있습니다. 아래 복원 절차는 `ansible/audit/`에서 실행합니다. [restore-db.yml](../audit/restore-db.yml)과 [recover-db.yml](../audit/recover-db.yml)을 사용합니다.

`deploy-db.yml`은 운영 DB와 복구 DB에 PostgreSQL과 애플리케이션 계정을 준비합니다. 운영 DB에만 초기 애플리케이션 DB를 만듭니다. 두 노드에는 같은 DB 이름, 계정 및 암호를 사용합니다. 백업이 설정된 DB에서 AWS CLI를 사용할 수 없으면 Ansible이 공식 Linux 아카이브의 SHA-256을 확인해 설치합니다. 설치 시 패키지 미러와 `awscli.amazonaws.com`에 HTTPS로 연결해야 합니다. S3 요청에는 Terraform이 연결한 인스턴스 역할을 사용합니다.

PostgreSQL에서 새로 저장하는 비밀번호의 기본 방식을 SCRAM-SHA-256으로 맞춥니다. 설정이 다른 경우 PostgreSQL 설정을 다시 불러오고 실제 적용된 값을 확인합니다. [PostgreSQL 비밀번호 저장 설정](https://www.postgresql.org/docs/16/runtime-config-connection.html#GUC-PASSWORD-ENCRYPTION)

Terraform `database_recovery` JSON에 S3 버킷, 리전, 프로젝트와 앱 서브넷 CIDR이 들어 있습니다. DB 사용자 값은 Ansible Vault 변수로 전달합니다.

```bash
ansible-playbook -i deployment.json deploy-db.yml -e @database-recovery.json -e @db-vault.yml
ansible-playbook -i deployment.json backup-db.yml -e @database-recovery.json -e @db-vault.yml
ansible-playbook -i deployment.json restore-db.yml --limit RECOVERY_EC2_ID \
  -e @database-recovery.json -e @db-vault.yml -e "db_backup_id=BACKUP_ID"
```

앱 DB 변수는 `db_app_name`, `db_app_role`, `db_app_password`입니다. 백업 작업이 출력한 `backup_id`를 복구에 사용합니다. 복구 작업은 체크섬을 비교하고 새 DB에 트랜잭션으로 복원한 뒤, 같은 앱 계정으로 접속해 데이터 읽기를 확인합니다. 검증이 끝나면 S3에 확인서를 올립니다. 같은 백업을 재실행하면 기존에 복구한 DB의 동일한 식별값과 접속을 확인합니다.

Linux MGMT의 `app.db_recovery --latest --apply`는 최근 완료 백업을 선택하고 `recover-db.yml`을 통해 지정된 복구 EC2에 PostgreSQL 준비와 복원을 실행합니다. 검증이 끝나면 사설 DNS를 전환합니다. [관리 API 복구 명령](../../docs/operations/api.md#복구-노드로-사설-dns-전환)

Compose의 `db-recovery`는 복원 작업의 Ansible 단계를 같은 공유 디렉터리에 사고 ID와 함께 기록합니다. 수동 복원이 시작되는 순간부터 화면에서 대상 EC2를 표시하려면 배포 절차의 진행 기록 환경을 설정하고, 실제 EC2 ID를 두 위치에 같은 값으로 지정합니다.

```sh
recovery_id=RECOVERY_EC2_ID
ALBATROSS_PROGRESS_TARGET_ID="$recovery_id" \
  ansible-playbook -i "$inventory_dir/deployment.json" recover-db.yml --limit "$recovery_id" \
  --ask-vault-pass -e "@$inventory_dir/database-recovery.json" \
  -e @/path/to/workloads.vault.yml -e "db_backup_id=BACKUP_ID"
```
