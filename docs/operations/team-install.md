# 팀 설치 가이드

## 팀원 설치

### 1. VM에 관리 서버 설치

VM에 SSH로 접속한 뒤 루트 README의 설치 명령을 실행합니다. [VM 준비와 설치](../../README.md#설치)

최초 설치와 재설치는 `update`와 같은 [공식 팀 릴리스](../../deploy/releases/README.md)를 사용합니다. 특정 팀 버전으로 설치할 때는 설치 명령에 `-e team_release_version=v0.1.8`처럼 버전을 지정합니다. 이미 등록된 호스트 Ansible 워커가 있으면 함께 갱신됩니다. 새 VM에서 서비스 배포를 사용하려면 AWS 연결과 스택을 준비한 뒤 [호스트 워커](lifecycle.md#호스트-워커와-ssm-연결)를 등록합니다.

### 2. 관리 웹 접속

Windows PowerShell에서 SSH 포워딩을 열어 둡니다. [포워딩 명령](../../README.md#2-관리-웹-열기)

[관리 화면](http://127.0.0.1:8080)에서 `albatross`로 로그인합니다. 처음 로그인할 때 쓸 비밀번호는 VM에서 확인합니다.

```sh
cat deploy/ops/secrets/console-auth/initial-password
```

Windows의 8080 포트를 이미 쓰고 있다면 포워딩의 첫 번째 포트를 바꿉니다. 예를 들어 `127.0.0.1:18086:127.0.0.1:8080`을 사용하면 브라우저 주소는 `http://127.0.0.1:18086`입니다. VM의 `deploy/.env`에 `MGMT_HTTP_ORIGIN=http://127.0.0.1:18086`을 지정하고 [Compose 설정을 반영](team-deploy.md#실행과-버전-선택)합니다.

개인 VM에서 로그인 화면의 **비밀번호 초기화**를 쓰려면 처음 설치할 때 `-e team_personal_recovery=true`를 추가하세요. 이미 사용 중이면 기존 `update` 한 번으로 6개에서 4개로 전환합니다. 꺼 둔 VM에서는 계속 꺼져 있습니다.

**해당 VM의 루프백 또는 그곳으로 연결한 SSH 포워딩을 쓸 수 있는 사람은 누구나 비밀번호를 바꿀 수 있습니다.** 공유 VM에서는 이 옵션을 끄세요. 개인 VM에서 비밀번호를 잊었다면 로그인 화면에서 새 비밀번호를 두 번 입력하고 다시 로그인하세요. 기존 세션은 모두 종료됩니다. [복구 경로와 배포 설정](api.md#개인-vm-비밀번호-복구)

## VM별로 수정할 설정

설치기가 [설정 예시](../../deploy/.env.example)로 VM의 `deploy/.env`를 준비합니다. 기본 설치는 예시의 값으로 실행됩니다. SSH 포워딩 주소나 VM의 운영 디렉터리가 다를 때 해당 값만 바꿉니다.

| 자주 바꾸는 값 | 용도 |
| --- | --- |
| `MGMT_HTTP_PORT`, `MGMT_HTTP_ORIGIN` | VM에서 열 포트와 Windows 브라우저에서 실제로 쓰는 주소 |
| `MGMT_OPS_DIR` | 운영 파일을 기본 `deploy/ops` 외부에 두는 VM의 경로 |

기존 VM은 같은 프로젝트 이름과 운영 디렉터리를 유지합니다. [개인 복구와 이미지 핀](team-deploy.md) · [외부 Terraform·Ansible 설정](lifecycle.md) · [CCE 준비](cce-audit.md)

### Telegram 알림 설정

`target-v2-amazon`과 `target-v2-ubuntu`에서 Grafana 장애·복구 알림을 받으려면 모니터링 서버를 만들기 전에 관리 VM의 `deploy/.env`에 `TELEGRAM_BOT_TOKEN`과 `TELEGRAM_CHAT_ID`를 입력합니다. `update`는 VM에 설정을 준비하고, 새 모니터링 서버를 만드는 계획을 승인하면 관리 API가 SSM에 저장합니다.

[기존 VM 업데이트, 채팅 ID 입력, SSM 권한과 알림 확인 방법](../../deploy/README.md)

### 3. 내 AWS 계정 연결

홈이나 운영 현황에서 **AWS 로그인**을 누릅니다. 연결 팝업에서 공식 AWS 로그인과 필요한 MFA를 마치면 원래 보고 있던 화면의 AWS 정보가 갱신됩니다. 팝업을 차단한 브라우저에서는 같은 탭으로 진행할 수 있습니다. 연결이 만료되면 같은 버튼으로 다시 로그인합니다.

AWS 로그인 기본 리전은 `us-east-1`입니다. 인프라 리전은 스택을 추가할 때 선택합니다. 리전 목록은 관리 VM의 AWS SDK에서 읽습니다. 인프라 구성 후 VPC를 조회하려면 `ec2:DescribeVpcs` 권한이 필요합니다.

### 4. 같은 웹에서 AWS 인프라 구성

1. **운영 현황 → 스택 추가**에서 표시 이름과 AWS 리전을 입력하고 **스택 생성**을 누릅니다. 기존 스택은 다시 등록할 필요 없이 목록에서 선택합니다.
2. **인프라 구성**에서 팀 구성이나 [일반 Terraform 폴더](../../terraform/README.md#일반-terraform-폴더-실행)를 고릅니다. **계획 확인**을 눌러 스택과 리전, 생성될 리소스를 검토합니다. **승인하고 적용**을 누르면 백엔드가 연결 계정에서 Terraform을 실행합니다. 설치를 마친 뒤 이 과정은 관리 웹에서 진행합니다.
3. **인프라 구성 완료**가 표시되면 같은 화면의 **실행 기록**과 **AWS 구성도**에서 결과를 확인합니다.

Amazon v2를 쓰려면 **인프라 구성**에서 `target-v2-amazon`을 선택합니다. 관리 Ansible 설치기는 VM 사용자 홈의 `~/.ssh/albatross-amazon.pub`를 우선 사용합니다. 공개키 파일이 없으면 같은 이름의 기존 개인키에서 공개키를 추출하고, 두 파일이 모두 없으면 설치기가 준비한 VM의 기존 워크로드 공개키를 사용합니다. 공개키 사본과 Terraform 입력은 같은 체크아웃의 `terraform/target-v2-amazon` 아래 Git에서 제외된 경로에 준비합니다. 개인키는 원래 위치에 둡니다. 기존 입력에 직접 지정한 SSH 키가 있으면 그 값을 사용합니다.

[Terraform 폴더](../../terraform/README.md#스택에-맞는-폴더-선택)마다 EC2 대수가 다릅니다. 아래는 스택 하나에 기본값을 적용했을 때의 구성입니다.

| Terraform 폴더 | DB 구성 | EC2 대수 | 인스턴스 유형 |
| --- | --- | ---: | --- |
| `amazon` | 단일 DB | 5대 | `t3.small` 5대 |
| `ubuntu` | DB 이중화 | 8대 | `t3.small` 7대와 `t3.micro` 1대 |
| `target-v2-amazon`, `target-v2-ubuntu` | [DB 이중화](../../README.md#시스템-구성도) | 8대 | `t3.small` 7대와 `t3.micro` 1대 |

EC2 외에 NAT 게이트웨이와 로드 밸런서 등에도 요금이 발생합니다. 개인 설정이나 일반 Terraform 폴더를 쓴다면 적용 전에 계획에서 자원 수와 유형을 확인하세요.

ALB 접속을 허용할 PC의 공인 IP는 선택한 폴더의 `edge_ipv4_cidrs`에 지정합니다. [Amazon Linux 설정 예시](../../terraform/target-v2-amazon/README.md#로컬-입력과-alb-접속-허용-ip)처럼 해당 PC만 허용하려면 `/32`를 쓰세요. 기존 팀 설치에서 AWS 연결 시 입력 파일을 자동으로 생성하는 경우, 첫 연결 전에 `deploy/.env`의 `MGMT_TEAM_EDGE_IPV4_CIDRS`에 허용 대역을 쉼표로 구분해 적습니다. 이 환경변수의 기본값은 문서 예제 주소만 허용합니다.

이전에 등록한 관측 전용 VPC에 Terraform 구성을 연결하려면 스택 카드의 연필을 누르고 호환 구성을 선택합니다. 예시 `existing-vpc-security-group`은 기존 VPC에 보안 그룹 하나를 둡니다. 기존 Terraform state 등록과 **서비스 가동·중지** 워커 설정은 [실습 스택 등록](lifecycle.md)을 참고합니다.

웹 등록 목록과 이름은 운영 디렉터리의 `terraform/web-stacks.json`에, 새 스택 상태는 같은 디렉터리 아래 스택별 폴더에 보관합니다. 기존 설치의 `inventory/stacks.json`도 백업에 포함합니다.

#### EC2 할당량으로 구성이 실패했을 때

EC2 시작 오류가 `VcpuLimitExceeded`이면 선택한 리전에서 On-Demand 표준 인스턴스의 vCPU 할당량과 기존 사용량을 확인합니다. 계획에 나온 인스턴스 유형별로 필요한 vCPU를 합산해 남은 할당량과 비교하세요. 실행 기록에서 상세 오류를 찾기 어려우면 AWS CloudTrail의 `RunInstances` 이벤트를 확인합니다. [EC2 서비스 할당량](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-resource-limits.html)

중간에 실패한 경우에도 VPC, NAT 게이트웨이, ALB가 남을 수 있습니다. 실습을 중단하려면 같은 스택에서 **인프라 삭제 → 삭제 실행**을 누릅니다. 작업이 완료되면 실행 기록과 AWS 구성도에서 결과를 확인합니다.

## 기존 팀 VM 전환

예전 `mgmt-docker` 설치가 있는 VM에서는 통합 저장소를 별도 경로에 clone합니다. 이전 `.env`를 새 저장소의 `deploy/.env`에 복사하고 다음 값을 확인합니다.

- `COMPOSE_PROJECT_NAME`을 현재 관리 컨테이너의 Compose 프로젝트명으로 맞춥니다. 기본 팀 설치에서는 `albatross-mgmt`입니다.
- `MGMT_OPS_DIR`은 기존 설치의 `ops`에 대한 **절대 경로**를 사용합니다. 관리 DB 암호 파일, AWS 연결, 인벤토리와 Terraform state가 이 디렉터리에 있습니다.
- 기존 포트와 접속 주소를 유지합니다. `MGMT_AUTH_ORIGIN`이 있으면 그 주소가 우선입니다. [배포와 롤백](team-deploy.md)

진행 중인 Terraform과 서비스 작업이 완료된 뒤 새 checkout에서 설치 명령을 실행합니다. 이전 볼륨과 관리 DB를 재사용하며, 관리 웹 로그인과 실행 기록을 확인합니다.

## 통합 저장소 업데이트

진행 중인 Terraform과 서비스 작업이 끝나면, VM의 기존 `albatross-mgmt` 디렉터리에서 실행합니다.

```sh
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
```

공통 릴리스의 Compose와 이미지를 별도 경로에 준비해 기존 프로젝트에 적용합니다. 설치된 호스트 Ansible 워커도 같은 릴리스의 실행기와 이미지로 갱신합니다. 현재 작업 브랜치와 Terraform·Ansible 소스 마운트, 기존 DB 볼륨과 AWS 연결 및 Terraform 상태를 계속 사용합니다. 단일 Compose로 처음 전환하는 VM은 [기존 설치 전환](team-deploy.md#기존-설치-전환)을 먼저 진행합니다.

이전 업데이트 스크립트를 쓰는 브랜치는 이 설치 도구를 포함한 버전을 한 번 반영합니다. 그 뒤 공통 릴리스 전환에는 사전 `git pull`이 필요 없습니다. 이전 `update`가 `/run/albatross-terraform` 마운트에서 멈추면 아래 명령으로 호스트 실행기를 설치한 뒤 `update`를 다시 실행하세요.

```sh
ansible-playbook -i localhost, -K deploy/ansible/configure-terraform-sandbox.yml
```

`update`는 공식 저장소의 [팀 릴리스 설정](../../deploy/releases/README.md)을 사용합니다. 개인 이미지 핀은 별도 테스트 VM의 직접 배포에 사용합니다. [이미지 버전 선택](team-deploy.md#실행과-버전-선택)

이미 AWS에서 가동 중인 Patroni 스택에 초기 S3 백업과 오전 3시 일정을 추가하려면 [DB 운영 가이드](../../ansible/docs/db-operations.md#patroni의-s3-백업)를 따릅니다. 새 서비스 가동은 VM이 등록한 Ansible 작업 트리나 고정 배포 버전을 사용합니다. 호스트 워커의 최초 등록과 CCE 점검 소스는 [호스트 워커](lifecycle.md#호스트-워커와-ssm-연결)와 [CCE 준비](cce-audit.md)를 참고합니다.

일반 Terraform 폴더는 [호스트 실행기](../../deploy/README.md#terraform-호스트-실행기)에서 공급자와 `local-exec`를 사용합니다. `target-v2-amazon`과 `target-v2-ubuntu`에는 기존 공급자 검사를 유지합니다. 원격 모듈 등 지원하지 않는 구성이 있으면 등록된 state와 마지막 적용본을 보존하고 실행을 중단합니다.

이전 팀 설치에서 실행 대상을 준비한 뒤 **인프라 구성**이 계속 비활성화돼 있으면 [AWS 연결 화면](http://127.0.0.1:8080/setup/aws/)에서 **Terraform 실행 대상 준비**를 누르고 운영 현황을 다시 엽니다.

운영자용 구성과 배포 절차는 [운영 설정](management.md)을 참고합니다.

## 개발 변경 확인

- 웹은 [Vite 개발 화면](../../web/README.md#화면-코드-수정)에서 수정 결과를 확인합니다. API는 [로컬 실행](../../api/README.md#api만-실행하기)과 `api/`에서 `uv run --locked python -m unittest discover -s tests`로 확인합니다.
- **Terraform 파일**에서 같은 체크아웃의 `terraform/`에 파일을 만들거나 저장합니다. **인프라 구성**에서 같은 구성을 골라 계획 확인을 누릅니다. 별도 루트 구성은 [Terraform 구성 목록](lifecycle.md#웹에서-별도-terraform-구성-선택)을 참고하세요.
- Ansible은 `ansible/deployment/`에서 수정하고 [호스트 워커 작업 트리](lifecycle.md#개인-팀-vm의-git-작업-트리-사용)를 사용할 때 개인 테스트 스택에서 확인합니다.
- 실제 컨테이너 이미지를 시험할 때는 테스트 VM에 빌드한 이미지를 [한 번의 배포에만 지정](team-deploy.md#테스트-vm에서-로컬-이미지-확인)할 수 있습니다. 팀에서 승격한 이미지는 [한 줄 업데이트](../../README.md#기존-vm-업데이트)로 받습니다.

## AWS 인벤토리가 비어 있을 때

웹 로그인으로 연결한 VM에서 세션이 만료되면 관리 웹의 **AWS 로그인**으로 같은 계정에 다시 연결합니다. CLI 방식으로 연결한 VM은 `deploy/.env`의 `AWS_PROFILE`이 그 VM에서 준비한 프로필과 일치하는지 확인합니다. 이전 버전이 수동 `[default]` 프로필을 `albatross-team`으로 바꾼 경우에는 `AWS_PROFILE=default`로 복원합니다.

업데이트와 수동 배포는 각 VM에 명시한 프로필을 유지합니다. 프로필 설정이 비어 있으면 기존 웹 로그인 디렉터리 또는 수동 `[default]` 설정을 확인합니다. 조회에 성공했는데 목록이 비어 있으면 AWS 계정과 리전, VPC의 `Project` 태그가 선택한 스택과 맞는지 확인합니다.

기존 CLI 방식은 VM에서 `aws sts get-caller-identity --profile albatross`로 세션을 확인한 뒤 관리 API의 자격 증명을 갱신합니다. 임시 자격 증명을 파일에 복사하는 구성에서는 CLI보다 그 파일이 먼저 만료될 수 있습니다. 개인 VM에서 갱신을 자동화하려면 로컬 타이머로 만료 시각이 포함된 임시 자격 증명을 받고 `credential_process`로 읽도록 구성할 수 있습니다. CLI 세션이 끝나면 다시 로그인해야 합니다. [운영 이미지와 AWS 프로필 설정](team-deploy.md#실행과-버전-선택) · [AWS 자격 증명 프로세스](https://docs.aws.amazon.com/sdkref/latest/guide/feature-process-credentials.html)
