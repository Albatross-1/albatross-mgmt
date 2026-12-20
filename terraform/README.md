# Terraform 구성 안내

## 스택에 맞는 폴더 선택

**운영 현황 → 스택 추가**에서 이름과 리전을 입력합니다. **인프라 구성**에서 아래 폴더나 [직접 만든 폴더](#일반-terraform-폴더-실행)를 선택해 **계획 확인**을 누릅니다. 리전, 비용이 발생할 자원, 교체·삭제 대상을 확인한 뒤에만 적용을 승인하세요.

| 폴더 | OS | 기본 구성 |
| --- | --- | --- |
| [amazon](amazon/README.md) | Amazon Linux 2023 | Web 2대, API 2대, 단일 DB |
| [ubuntu](ubuntu/README.md) | Ubuntu 24.04 | 두 가용 영역의 Web·API·DB와 별도 투표 노드 및 모니터링 |
| [target-v2-amazon](target-v2-amazon/README.md) | Amazon Linux 2023 | Patroni 이중화, 장애 시연, 모니터링 |
| [target-v2-ubuntu](target-v2-ubuntu/README.md) | Ubuntu 24.04 | 같은 이중화 구성을 Ubuntu에서 실행 |

인프라 구성이 끝나면 해당 스택에서 [서비스 가동](../ansible/deployment/README.md)을 눌러 앱을 설치합니다. 백업 보존 기간과 삭제 범위는 [DB 백업의 보존 기간](#db-백업의-보존-기간)을 먼저 확인하세요.

## Albatross VPC 구성

관리 VM의 `AWS_REGION`은 새 스택의 기본 리전입니다. 값이 비어 있으면 `AWS_DEFAULT_REGION`을 쓰고 둘 다 없으면 서울(`ap-northeast-2`)을 먼저 표시합니다. 화면에서 고른 리전은 스택별로 저장합니다. 관리 VM의 `.env`는 그대로 둡니다.

실행기는 각 스택의 리전을 `AWS_REGION`과 `AWS_DEFAULT_REGION`에 넣습니다. 일반 폴더에서 AWS 공급자에 리전을 직접 지정했다면 스택 리전과 일치하는지 확인하세요. `target-v2-amazon`과 `target-v2-ubuntu`는 `aws_region` 변수로도 이 값을 받습니다. 두 구성 모두 `zones` 기본값은 서울의 A·C 가용 영역입니다. 다른 리전을 쓸 때는 `zones`의 `availability_zone`도 해당 리전에 맞춰 주세요.

새 스택의 **인프라 구성**에서 팀 폴더를 선택하세요. 팀 폴더는 `albatross-stack.json`에 `"vpc_modes": ["new"]`를 지정합니다. 새 VPC 구성은 `project`와 `aws_region`을 받으며 새 VPC에는 `Project` 태그를 붙입니다. 이전에 등록한 관측 전용 VPC에 쓸 구성은 `albatross-stack.json`에 `"vpc_modes": ["existing"]`을 명시하고 `existing_vpc_id`를 받습니다. [관측 전용 VPC의 보안 그룹 예시](existing-vpc-security-group/main.tf) · [팀 설치 가이드](../docs/operations/team-install.md#4-같은-웹에서-aws-인프라-구성)

## 구성별 팀 공통 입력

| Terraform 구성 | Git에 있는 공통 입력 |
| --- | --- |
| `amazon` | [Amazon Linux 2023](amazon/team.auto.tfvars) |
| `ubuntu` | [Ubuntu 24.04](ubuntu/team.auto.tfvars) |
| `target-v2-amazon` | [Amazon Linux 2023 v2](target-v2-amazon/team.auto.tfvars) |
| `target-v2-ubuntu` | [Ubuntu 24.04 v2](target-v2-ubuntu/team.auto.tfvars) |

Terraform은 선택한 폴더의 `team.auto.tfvars`를 자동으로 읽습니다. 팀 설치를 마친 VM에서는 웹에 등록한 프로젝트·리전, VM의 AWS 인증과 설치 때 준비한 SSH 공개 키로 바로 계획을 확인할 수 있습니다. 이미 만든 `terraform.tfvars`나 `*.auto.tfvars.json`에 넣은 값은 기존대로 적용합니다. 개인 접속 대역이나 SSH 공개 키를 별도로 지정할 때는 VM의 입력 파일을 사용합니다. AWS 인증과 Terraform state도 해당 VM에 보관합니다.

운영 화면에서 해당 구성을 선택하고 **계획 확인**을 눌러 생성·변경·삭제 수와 리전, 프로젝트를 검토합니다.

## 일반 Terraform 폴더 실행

1. **운영 현황 → 스택 추가**에서 표시 이름과 AWS 리전을 입력하고 **스택 생성**을 누르세요.
2. 새 스택에서 **Terraform 파일 → 새 폴더**를 누르고 이름을 입력하세요. 예를 들어 `my-lab`을 만들면 `terraform/my-lab/main.tf`가 바로 열립니다. 내용을 입력하고 **저장**을 누르세요. **파일 추가**로 `variables.tf`나 `outputs.tf`도 만들 수 있습니다.
3. **인프라 구성**에서 폴더를 고르고 **계획 확인**을 누르세요. 폴더를 나중에 추가했다면 계획 창을 다시 여세요. 리소스와 작업을 확인하고 **승인하고 적용**을 누르면 검토한 Plan을 실행합니다. 출력값만 바뀌어도 변경 개수가 표시됩니다. 변경이 없으면 승인할 필요가 없습니다.
4. 모두 정리하려면 **인프라 삭제**에서 스택과 폴더 이름을 확인한 뒤 **삭제 실행**을 누르세요. 마지막으로 적용한 구성으로 이 스택이 관리하는 리소스를 삭제합니다. 일반 스택에는 Albatross의 DB 백업과 S3 보존이 적용되지 않습니다.

이미 작성한 구성은 관리 VM의 `terraform/` 바로 아래에 복사해도 됩니다. 각 폴더 바로 안에 `.tf` 또는 `.tf.json` 파일이 있어야 목록에 표시됩니다. 개인 입력은 VM에서 같은 폴더의 `terraform.tfvars` 또는 `*.auto.tfvars`에 작성하세요.

폴더 이름은 영문이나 숫자로 시작하는 64자 이내로 정하세요. 점, 밑줄, 하이픈도 쓸 수 있습니다. 기존 이름, 점으로 끝나는 이름, `default`, `worktree`, `persistent`와 민감한 파일명은 쓸 수 없습니다. 웹에서 저장한 폴더는 이 VM에서 공유합니다. 다른 팀원에게 전달할 때는 공유할 원본만 확인해 Git에 올리세요.

첫 계획을 승인할 때 선택한 폴더를 스택에 연결합니다. 승인 전에는 폴더를 바꿔 다시 계획할 수 있습니다. 이미 일반 폴더를 연결한 스택에서는 **인프라 구성**을 누르면 그 폴더의 계획을 바로 만듭니다.

### 웹에서 하위 폴더와 파일 편집

**운영 현황 → Terraform 파일**에서 기존 구성이나 일반 Terraform 폴더를 고르세요. 예를 들어 `modules/network/main.tf`를 만들려면 **하위 폴더 추가**로 `modules`를 만든 뒤 그 안에 `network`를 만드세요. **파일 추가**에서 상위 폴더가 `modules/network`인지 확인하고 `main.tf`를 저장하면 됩니다. 새 스택은 첫 계획을 만들기 전에도 편집할 수 있습니다.

웹에서 저장하면 이 VM의 원본이 바뀝니다. 같은 폴더를 쓰는 다른 스택도 다음 계획부터 변경 사항을 읽습니다. Git에는 자동으로 올라가지 않으며, 다른 팀원에게 빈 폴더까지 공유하려면 안에 소스 파일을 넣어 커밋하세요.

확장자와 관계없이 UTF-8 텍스트를 편집할 수 있습니다. 예를 들어 Lambda 함수의 `hello_lambda.py`, `src_node/index.js`와 확장자가 없는 `Dockerfile`도 열 수 있습니다. 하위 폴더는 12단계까지 만들 수 있습니다. 파일 하나는 256 KiB까지, 한 구성은 256개 파일과 합계 2 MiB까지 지원합니다.

숨김 경로, 링크, `albatross-stack.json`, `tfvars`, state, Plan, 키와 자격 증명 파일은 목록과 저장 대상에서 제외합니다. 파일 내용에서도 일부 인증 정보 형식을 검사하지만 모든 비밀값을 식별할 수는 없습니다. 비밀번호와 토큰은 원본에 직접 쓰지 마세요.

스택을 만들 때마다 별도 state를 준비합니다. 폴더에 있던 state는 가져오지 않습니다. 관리 중인 리소스를 변경할 때는 처음 만든 스택에서 다시 Plan을 확인하세요. 같은 코드를 여러 스택에 쓰면 AWS 리소스 이름이 겹칠 수 있습니다.

### 실행 범위

- 일반 폴더에는 `albatross-stack.json`, `project`, `aws_region`이 필요 없습니다. AWS를 사용하는 구성은 홈에서 해당 계정에 로그인하세요. 공급자의 리전은 스택에 선택한 리전과 맞추세요.
- 폴더 이름은 영문이나 숫자로 시작하고 영문, 숫자, 점, 밑줄, 하이픈을 포함해 64자까지 쓸 수 있습니다. `default`, `worktree`, `persistent`는 예약된 이름입니다.
- 일반 폴더에서는 Terraform이 공급자와 모듈을 설치하고 검증합니다. 레지스트리나 Git에 있는 모듈도 쓸 수 있습니다. 관리 VM의 실행기 계정이 작업 사본에서 Terraform을 직접 실행하므로 신뢰하는 폴더만 등록하세요. 공급자와 데이터 소스는 Plan 때도 실행됩니다.
- `local-exec`는 해당 리소스를 만들거나 삭제할 때 설정에 따라 실행합니다. 플레이북에서 사용하는 파일도 폴더 안에 두세요. 실행기 계정이 `ansible-playbook`, `curl` 등 필요한 명령을 실행할 수 있어야 합니다. 대화형 비밀번호 입력은 지원하지 않습니다.
- `remote-exec`와 `file`도 쓸 수 있습니다. 대상 서버의 접속 정보와 연결 경로는 직접 준비하세요.
- `local_file`과 `local_sensitive_file`에는 파일 확장자 제한이 없습니다. 로컬 모듈과 입력·출력 파일은 작업 폴더 안에 두세요. 실행 중 생성한 파일은 원본 폴더로 복사하지 않습니다.
- 스택은 등록된 로컬 state를 사용합니다. 별도 backend와 Terraform Cloud 설정은 지원하지 않습니다. 삭제·교체·이동·가져오기가 포함된 구성 Plan은 적용할 수 없습니다.
- 일반 스택에서는 Terraform 실행 기록과 콘솔을 확인합니다. 예시 서비스, 모니터링, CCE 점검은 Albatross VPC 스택을 선택하세요.

### Nginx 접속 버튼

`target-v2-amazon`과 `target-v2-ubuntu`는 [도메인과 HTTPS](DOMAIN-HTTPS.md)를 설정하면 기존 `public_url` 출력을 씁니다. 운영 현황에서 Nginx 서버를 선택하고 **접속**을 누르면 공개 ALB가 요청을 분배합니다.

일반 Terraform 예제에서 EC2가 한 대이고 로드 밸런서가 없으면 `public_url`에 서비스의 HTTPS 주소를 출력하세요. 같은 폴더에서 여러 대를 관리하거나 서버를 직접 지정하려면 [nginx-https.tf.example](nginx-https.tf.example)을 해당 폴더에 `nginx-https.tf`로 복사하세요.

1. 예제의 EC2 이름이 `aws_instance.my_ec2`라면 그대로 쓰세요. 다른 이름이면 파일 안의 리소스 참조를 바꾸세요.
2. 개인 `terraform.tfvars`에 `nginx_https_urls = ["https://web.example.com"]`을 넣고 실제 서비스 주소로 바꾸세요. `count`를 쓴 경우 인스턴스 순서대로 입력하고 버튼을 생략할 자리는 `""`로 두세요.
3. 기존 스택에서 Plan을 검토하세요. 적용 후 콘솔이 출력값의 EC2 ID를 해당 스택의 state와 대조합니다. 주소는 공개 출력이어야 하며 경로와 쿼리 문자열은 넣지 마세요.

이 파일은 주소만 연결합니다. DNS와 인증서는 별도로 준비하세요. HTTP만 열려 있는 서버에는 HTTPS를 먼저 설정하세요.

### test09와 test10으로 Plan 확인하기

예제마다 폴더를 하나씩 `terraform/` 바로 아래에 복사하세요. `.terraform.lock.hcl`과 플레이북을 함께 옮기고 이전 state와 `.terraform/`은 제외하세요. `test10_cloudflared`에는 루트 모듈이 없어 목록에 나오지 않습니다.

| 폴더 | 스택 리전 | 필요한 입력 |
|---|---|---|
| `test09_exitnode` | 도쿄 `ap-northeast-1` | Tailscale |
| `test09_tailscale`, `test09_tailscale_only` | 서울 `ap-northeast-2` | Tailscale |
| `test10_cloudflared_aws` | 서울 `ap-northeast-2` | Tailscale과 Cloudflare |
| `test10_cloudflared_vm`, `test10_cloudflared_vm_playbook` | 스택 등록 시 선택 | Cloudflare |

입력은 각 폴더의 개인 `terraform.tfvars`에 넣으세요. Tailscale은 `tailnet_name`, `tailscale_auth_key`, `tailscale_api_key`를 씁니다. Cloudflare는 `cloudflare_api_token`, `cloudflare_zone_id`, `cloudflare_account_id`, `domain_name`을 씁니다. 키와 토큰은 Git에 올리지 마세요.

**계획 확인**을 누르면 Terraform이 공급자를 설치하고 필요한 데이터를 조회합니다. Plan만 확인하려면 내역을 읽고 **닫기**를 누르세요. Plan이 성공해도 적용 단계의 인증과 로컬 명령 실행은 별도로 확인해야 합니다.

### test11부터 test13까지 확인하기

| 예제 | 계획 확인 전에 준비할 것 |
|---|---|
| `test11_dynamoDB` | `main.tf`가 있는 폴더를 선택하세요. `backend/venv`는 복사하지 않아도 됩니다. |
| `test12_lambda`, `test12_lambda2` | 각 예제의 `main.tf`와 `provider.tf`를 같은 폴더에 두세요. 두 예제의 리소스 이름이 겹칠 수 있으므로 같은 계정에 둘 다 적용하려면 먼저 이름을 확인하세요. |
| `test13_packer` | Packer로 AMI를 만드는 예제입니다. 루트에 Terraform 파일이 없어 구성 목록에 나오지 않습니다. |
| `test13_packer2` | 서울 리전에서 본인 계정의 `available` 상태인 `ami-web-*` 이미지가 필요합니다. 적용 전에는 `lecture-key`가 기존 키 페어와 겹치는지도 확인하세요. |

Python 가상환경(`pyvenv.cfg` 포함), `.venv`, `node_modules`와 Python 캐시는 웹 목록과 실행 사본에서 뺍니다. 함수 배포에 라이브러리가 필요하면 배포용 ZIP에 포함하세요. 설치 파일을 제외해도 원본 폴더는 그대로 남습니다.

## DB 백업의 보존 기간

`amazon`, `ubuntu`, `target-v2-amazon`, `target-v2-ubuntu`는 [공통 S3 구성](persistent/database-backup/main.tf)을 사용합니다. 네 세트 모두 `albatross-stack.json`에서 같은 이름을 지정합니다.

```json
{
  "vpc_modes": ["new"],
  "persistent": "database-backup"
}
```

**일반 Terraform은 `albatross-stack.json` 없이 사용하세요.** 그 폴더에 직접 선언한 S3도 다른 리소스와 함께 해당 스택의 인프라 state로 관리합니다. 공통 폴더 `persistent`는 웹의 구성 목록과 파일 편집기에 표시하지 않습니다.

### 공통 S3 설정을 바꾸려면

1. 관리 VM의 저장소에서 `terraform/persistent/database-backup/main.tf`를 수정하세요. API가 계획을 만들 때 이 파일과 공급자 버전을 고정한 `.terraform.lock.hcl`을 읽으므로 설정을 바꿔도 이미지를 다시 빌드할 필요가 없습니다.
2. **운영 현황 → 인프라 구성 → 계획 확인**에서 선택한 스택의 백업 변경 내역을 확인하세요. `enable_db_backups = true`이면 백업 계획도 함께 나옵니다. 그 뒤 공통 파일이 바뀌면 **계획 확인**을 다시 누르세요.
3. 승인하면 Terraform이 백업을 먼저 준비합니다. 인프라 구성은 `albatross_retained_db_backup_bucket`으로 버킷 이름을 받아 DB 서버의 접근 권한을 설정합니다. 다른 스택에는 각 스택의 계획을 승인할 때 반영됩니다.

`persistent`에 지정할 수 있는 이름은 `database-backup`입니다. 다른 Albatross 세트를 만들 때는 기존 세트의 [백업 변수](target-v2-amazon/database-backup.tf)와 [출력](target-v2-amazon/outputs.tf)을 함께 확인하세요. `albatross_retained_db_backup_bucket`을 받으면 버킷을 중복 생성하지 않고 `retained_database_backup_bucket`으로 같은 이름을 출력해야 합니다. 공통 구성의 다섯 리소스 주소와 계정·리전 검사는 유지하세요.

저장소 루트에서 아래 명령으로 공통 구성을 검사할 수 있습니다. 테스트는 모의 AWS 공급자를 쓰므로 실제 버킷을 만들지 않습니다.

```sh
terraform -chdir=terraform/persistent/database-backup init -backend=false -input=false -lockfile=readonly
terraform -chdir=terraform/persistent/database-backup validate
terraform -chdir=terraform/persistent/database-backup test
```

### 기존 스택과 백업은 어떻게 되나요?

백업 state는 관리 VM의 `runs/<lineage>/persistent/terraform.tfstate`에 스택별로 보관합니다. state를 옮기거나 S3를 다시 만들 필요가 없습니다. 구버전에서 VPC와 같은 state에 등록한 버킷도 사용 중에는 그대로 둡니다.

- **인프라 삭제** 후에도 전용 버킷과 백업은 남습니다. 같은 스택을 다시 구성하면 보존한 버킷을 이어 씁니다.
- **스택 삭제**에서 버킷명과 모든 버전을 확인하고 삭제 계획을 승인하면 Terraform이 그 스택의 전용 백업을 영구 삭제합니다. 구버전에서 보존한 버킷은 재사용하거나 스택을 삭제할 때 소유권 확인 후 전용 state로 가져옵니다.

명령줄에서 예제 폴더를 직접 실행하면 웹의 별도 백업 계획은 만들지 않습니다.

이전 이중화 구성에서 측정한 복구 시간은 [당시 장애조치 시험 기록](../docs/operations/terraform-failover-2026-12.md)에 남겨 두었습니다.
