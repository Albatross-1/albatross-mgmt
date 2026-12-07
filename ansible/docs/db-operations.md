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
