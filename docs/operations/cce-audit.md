# 팀 VM에서 CCE 점검 준비

관리 VM에서 설치와 AWS 스택 등록을 먼저 마칩니다. 팀 릴리스의 API 이미지에는 관리 저장소의 `ansible/audit/` 기본 점검 소스가 들어 있습니다. 팀 설치나 업데이트가 끝나면 웹에서 목록을 바로 확인할 수 있습니다.

1. [팀 설치](team-install.md)로 관리 웹을 기동하고, AWS에서 CCE 대상으로 쓸 스택을 등록합니다.
2. AZ별 SSM 호스트 실행기가 설치된 VM에서는 등록 VPC별로 접속 가능한 EC2가 CCE 화면에 자동으로 표시됩니다. 기존 수동 인벤토리를 사용하는 VM은 `configure-ssm-paths.yml --tags install`로 SSH 경로를 준비할 수 있습니다. [SSM 연결](lifecycle.md#호스트-워커와-ssm-연결)
3. CCE 화면에서 대상 EC2와 점검 항목을 확인합니다. 자동 등록한 EC2는 기존 CCE SSH 키가 있으면 그 키를 우선 사용합니다. 키를 따로 지정하지 않은 팀 VM은 설치 때 준비한 Terraform SSH 키를 사용합니다.

## 수동 인벤토리 또는 점검 버전 지정

수동 인벤토리나 별도 SSH 키를 쓰는 VM에서 아래 명령으로 설정을 검사하고 적용합니다.

```sh
ansible-playbook -i localhost, ansible/management/prepare-cce-audit.yml --check --diff
ansible-playbook -i localhost, ansible/management/prepare-cce-audit.yml
cd deploy
MGMT_DOCKER_SUDO=1 sh scripts/team-compose.sh deploy
```

수동 설치가 기본으로 선택하는 리비전은 현재 Git 체크아웃의 `HEAD`입니다. 검토된 다른 커밋을 지정하려면 `-e cce_audit_revision=<전체-SHA>`를 사용합니다. VM에 이미 지정한 리비전은 팀 업데이트 후에도 유지됩니다.

## 팀 CCE 저장소 동기화

**CCE 점검** 화면을 열면 세 공개 저장소의 `main`을 확인합니다. 실행 목록에 맞는 새 `check/` 스크립트가 있으면 다음 점검부터 적용합니다. 브랜치를 읽었지만 실행할 스크립트가 없으면 적용 버전과 빈 목록을 표시합니다. 이때 해당 범위의 점검 실행 버튼은 꺼집니다. 저장소를 읽지 못한 경우에는 실패 안내와 마지막 적용 버전을 표시합니다. CCE-UNIX와 CCE-DBMS의 `main`은 최신 커밋 대신 관리 앱에 [고정한 SHA](../../ansible/docs/cce-remediation.md)를 사용합니다. [CCE-UNIX](https://github.com/Albatross-1/CCE-UNIX) · [CCE-WEB](https://github.com/Albatross-1/CCE-WEB) · [CCE-DBMS](https://github.com/Albatross-1/CCE-DBMS)

다른 브랜치를 시험하려면 저장소와 브랜치를 고른 뒤 **스크립트 동기화**를 누릅니다. **현재 적용**에서 브랜치와 커밋을, **동기화된 점검 항목**에서 목록을 확인합니다. 적용 버전은 관리 VM의 모든 스택에 공통입니다. 대기 중이거나 실행 중인 점검이 있으면 완료한 뒤 화면을 다시 열거나 동기화하세요.

기본 설정은 `deploy/.env`의 `MGMT_OPS_DIR`에 있는 `terraform/*/terraform.tfstate`와 `ssh/team-terraform`을 사용합니다. 외부 상태는 `cce_terraform_state_files` 변수에 절대 경로 목록으로 넘깁니다. 적용된 EC2에 연결된 공개 키의 기록을 검증한 뒤에만 `ssh/node_key`를 준비합니다. 키가 이미 있으면 유지하고 일치 여부를 확인합니다. 스택별 `audit_nodes_file`에 이미 값이 있으면 그대로 사용합니다. 호스트 SSM의 게시 ID가 다르면 `cce_inventory_stack_ids`에 해당 매핑을 넣습니다. 예를 들어 등록 ID가 `amazon`이고 게시 ID가 `albatross-amazon`이면 `-e '{"cce_inventory_stack_ids":{"amazon":"albatross-amazon"}}'`을 사용합니다.

자동 등록은 선택한 VPC에서 실행 중인 EC2 중 지원 Linux와 온라인 SSM, 확인된 SSH 호스트 키를 갖춘 대상을 표시합니다. 실제 점검은 해당 EC2에 등록된 SSH 키를 사용합니다. 웹에서 새 스택을 추가하거나 VPC를 전환하면 화면이 같은 스택 범위에서 대상과 보고서를 다시 읽습니다.

스택에 연결된 Terraform state에서 VPC가 교체되면 CCE 대상은 새 VPC의 EC2로 갱신됩니다. 관측 전용 스택은 등록한 VPC ID를 기준으로 조회합니다. 다른 스택이 이미 연결한 VPC의 점검 대상은 그 스택에서 볼 수 있습니다.

배포 뒤 `-e cce_verify_running=true`를 지정하면 API 컨테이너의 읽기 경로에서 커밋 객체도 확인합니다. 로그인한 관리 콘솔의 CCE 화면에서 `GET /api/audit/catalog?stack_id=amazon`의 준비 상태와 등록 대상이 표시되는지 확인합니다. 새 워커 코드가 필요한 경우 호환 GHCR 태그가 발행된 뒤 이미지를 갱신합니다. 미발행 소스를 검증할 때는 [개발 이미지 사용](team-deploy.md#테스트-vm에서-로컬-이미지-확인) 절차를 따릅니다.

여러 범위의 미준수 항목을 한 번에 조치하려면 [CCE 미준수 항목 일괄 조치](cce-remediation.md)를 참고하세요. 계획을 먼저 확인하고 서버별 허용 계정·네트워크·서비스 기준을 입력한 뒤 재점검 결과를 확인합니다.
