# 팀 설치 가이드

## 팀원 설치

### 1. VM에 관리 서버 설치

VM에 SSH로 접속한 뒤 루트 README의 설치 명령을 실행합니다. [VM 준비와 설치](../../README.md#설치)

### 2. 관리 웹 접속

Windows PowerShell에서 SSH 포워딩을 열어 둡니다. [포워딩 명령](../../README.md#2-관리-웹-열기)

[관리 화면](http://127.0.0.1:8080)에서 `albatross`로 로그인합니다. 처음 로그인할 때 쓸 비밀번호는 VM에서 확인합니다.

```sh
cat deploy/ops/secrets/console-auth/initial-password
```

Windows의 8080 포트를 이미 쓰고 있다면 포워딩의 첫 번째 포트를 바꿉니다. 예를 들어 `127.0.0.1:18086:127.0.0.1:8080`을 사용하면 브라우저 주소는 `http://127.0.0.1:18086`입니다. VM의 `deploy/.env`에 `MGMT_AUTH_ORIGIN=http://127.0.0.1:18086`을 지정하고 설치 명령을 한 번 더 실행합니다.

개인 VM에서 비밀번호 초기화를 켜려면 복구 기능이 포함된 이미지로 설치할 때 `-e team_personal_recovery=true`를 추가합니다. 이후 설치 갱신에도 설정이 유지됩니다. VM 루프백 또는 SSH 포워딩으로 접속한 경우 로그인 화면의 비밀번호 초기화에서 새 비밀번호를 설정할 수 있습니다. [복구 경로와 배포 설정](api.md#개인-vm-비밀번호-복구)

## VM별로 수정할 설정

값은 모두 `deploy/.env`에 둡니다. 처음 설치할 때는 [설정 예시](../../deploy/.env.example)를 복사하고, 이후에는 VM의 기존 파일을 사용합니다.

| 설정 | 언제 수정하는가 |
| --- | --- |
| `COMPOSE_PROJECT_NAME`, `MGMT_OPS_DIR` | 동일 VM의 기존 DB·운영 파일을 재사용할 때는 실제 기존 값을 사용합니다. |
| `MGMT_HTTP_PORT`, `MGMT_AUTH_ORIGIN` | VM 접속 포트나 Windows 브라우저 출처가 기본과 다를 때 지정합니다. |
| `MGMT_IMAGE_TAG`, `MGMT_FE_IMAGE`, `MGMT_API_IMAGE` | 팀 태그나 특정 다이제스트를 선택할 때 지정합니다. |
| `COMPOSE_PROFILES`, `MGMT_GATEWAY_PORT` | 개인 복구를 켤 때 `personal-recovery`와 별도 게이트웨이 포트를 설정합니다. |
| `MGMT_PROMETHEUS_SSM_HOST` | 준비된 호스트 Prometheus·Loki SSM 경로를 연결합니다. |
| `MGMT_ANSIBLE_WEB_STATE_HOST`, `MGMT_AUDIT_REVISION` | 웹 서비스 배포 또는 CCE를 사용할 VM에서 설정합니다. |
| `MGMT_TERRAFORM_CONFIGURATIONS_HOST`, `MGMT_TERRAFORM_*_HOST` | 별도 구성 목록 또는 외부 실행 상태가 있는 VM에서 지정합니다. |

설치용 `.env.example`, `compose.yaml`, Ansible 역할과 템플릿은 Git에 포함합니다. 실제 `.env`, `ops/`, 로컬 Galaxy 다운로드인 `.ansible/`, Terraform 상태는 VM에서 보관합니다. 경로 하나가 무시되는 이유는 `git check-ignore -v --no-index -- <경로>`로 확인할 수 있습니다.

### 3. 내 AWS 계정 연결

홈, 운영 현황, AWS 비용 중 하나에서 **AWS 로그인**을 누릅니다. 연결 팝업에서 공식 AWS 로그인과 필요한 MFA를 마치면 원래 보고 있던 화면의 AWS 정보가 갱신됩니다. 팝업을 차단한 브라우저에서는 같은 탭으로 진행할 수 있습니다. 연결이 만료되면 같은 버튼으로 다시 로그인합니다.

AWS 로그인 기본 리전은 `us-east-1`이고, 기본 인벤토리와 실습 인프라는 서울(`ap-northeast-2`)의 `albatross-amazon`, `albatross-ubuntu`를 기준으로 합니다. 특정 AWS 계정만 연결할 VM은 `.env`에 `MGMT_TEAM_AWS_ACCOUNT_ID`를 지정합니다.

### 4. 같은 웹에서 AWS 인프라 구성

1. **운영 현황**에서 **Amazon Linux 2023** 또는 **Ubuntu 24.04**를 선택합니다. AWS 연결 후 새 스택은 실행 대상이 자동으로 준비됩니다.
2. **인프라 구성 → 계획 확인**을 눌러 선택한 스택과 리전, 생성될 리소스를 검토합니다. **승인하고 적용**을 누르면 백엔드가 연결 계정에서 Terraform을 실행합니다. 설치를 마친 뒤 이 과정은 관리 웹에서 진행합니다.
3. **인프라 구성 완료**가 표시되면 같은 화면의 **실행 기록**과 **AWS 구성도**에서 결과를 확인합니다.

Amazon v2를 쓰려면 **인프라 구성**에서 `target-v2-amazon`을 선택합니다. 관리 Ansible 설치기는 VM 사용자 홈의 `~/.ssh/albatross-amazon.pub`를 우선 사용합니다. 공개키 파일이 없으면 같은 이름의 기존 개인키에서 공개키를 추출하고, 두 파일이 모두 없으면 설치기가 준비한 VM의 기존 워크로드 공개키를 사용합니다. 공개키 사본과 Terraform 입력은 같은 체크아웃의 `terraform/target-v2-amazon` 아래 Git에서 제외된 경로에 준비합니다. 개인키는 원래 위치에 둡니다. 기존 입력에 직접 지정한 SSH 키가 있으면 그 값을 사용합니다.

스택당 EC2 5대와 NAT 게이트웨이, ALB 등을 사용하므로 AWS 요금이 발생합니다. 허용할 ALB 클라이언트 IP가 있으면 첫 AWS 연결 전에 `.env`에 `MGMT_TEAM_EDGE_IPV4_CIDRS`를 쉼표로 구분하여 지정합니다. 기본값은 문서 예제 주소만 허용합니다.

같은 프로젝트의 VPC가 이미 있으면 운영 현황에서 조회할 수 있습니다. 구성하려면 기존 Terraform state를 먼저 등록합니다. 기존 state 등록과 **서비스 가동·중지** 워커 설정은 [실습 스택 등록](lifecycle.md)을 참고합니다.

#### EC2 할당량으로 구성이 실패했을 때

EC2 시작 오류가 `VcpuLimitExceeded`이면 선택한 리전에서 On-Demand 표준 인스턴스의 vCPU 할당량과 기존 사용량을 확인합니다. 기본 구성은 스택마다 `t3.small` 5대를 시작합니다. 실행 기록에서 상세 오류를 찾기 어려우면 AWS CloudTrail의 `RunInstances` 이벤트를 확인합니다. [EC2 서비스 할당량](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-resource-limits.html)

중간에 실패한 경우에도 VPC, NAT 게이트웨이, ALB가 남을 수 있습니다. 실습을 중단하려면 같은 스택에서 **인프라 삭제**를 누르고 삭제 계획을 확인한 뒤 **삭제 실행**을 누릅니다. 작업이 완료되면 실행 기록과 AWS 구성도에서 결과를 확인합니다.

## 기존 팀 VM 전환

예전 `mgmt-docker` 설치가 있는 VM에서는 통합 저장소를 별도 경로에 clone합니다. 이전 `.env`를 새 저장소의 `deploy/.env`에 복사하고 다음 값을 확인합니다.

- `COMPOSE_PROJECT_NAME`을 현재 관리 컨테이너의 Compose 프로젝트명으로 맞춥니다. 기본 팀 설치에서는 `albatross-mgmt`입니다.
- `MGMT_OPS_DIR`은 기존 설치의 `ops`에 대한 **절대 경로**를 사용합니다. 관리 DB 암호 파일, AWS 연결, 인벤토리와 Terraform state가 이 디렉터리에 있습니다.
- 기존 `MGMT_HTTP_PORT`와 `MGMT_AUTH_ORIGIN` 값을 유지합니다. [배포와 롤백](team-deploy.md)

진행 중인 Terraform과 서비스 작업이 완료된 뒤 새 checkout에서 설치 명령을 실행합니다. 이전 볼륨과 관리 DB를 재사용하며, 관리 웹 로그인과 실행 기록을 확인합니다.

## 통합 저장소 업데이트

진행 중인 Terraform과 서비스 작업이 끝나면, VM의 기존 `albatross-mgmt` 디렉터리에서 실행합니다.

```sh
ansible-playbook -K deploy/ansible/install.yml
```

설치기는 공개 GHCR의 `latest`를 확인하고 이미지가 바뀌면 새 컨테이너를 띄웁니다. 관리 DB 볼륨, AWS 연결 설정, Terraform 상태는 기존 VM의 것을 사용합니다.

`v0.1.2`에서 처음 전환하거나 설치 파일도 바뀐 경우에는 `main`에서 `git pull --ff-only`를 먼저 실행합니다. Git 태그에서 설치한 VM은 먼저 `main`으로 전환합니다.

이전 팀 설치에서 실행 대상을 준비한 뒤 **인프라 구성**이 계속 비활성화돼 있으면 [AWS 연결 화면](http://127.0.0.1:8080/setup/aws/)에서 **Terraform 실행 대상 준비**를 누르고 운영 현황을 다시 엽니다.

운영자용 구성과 배포 절차는 [운영 설정](management.md)을 참고합니다.

## 개발 이미지 사용

개발자가 아직 발행되지 않은 API 소스를 확인하려면 VM에서 명시적으로 빌드합니다. 설치 플레이북은 사전에 발행한 이미지를 사용합니다. 테스트 VM의 `deploy/.env`에 아래 태그를 `MGMT_API_IMAGE`로 지정하면 표준 워커도 같은 이미지를 사용합니다.

```sh
sudo "$(command -v docker)" build -t albatross-local/albatross-mgmt-api:dev api
cd deploy
sudo "$(command -v docker)" compose up -d --wait
```

팀 기본 운영 이미지로 복귀하려면 테스트용 `MGMT_API_IMAGE` 값을 지우고 같은 Compose 명령을 실행합니다.

- Terraform은 `terraform/amazon/` 또는 `terraform/ubuntu/`에서 수정합니다. **인프라 구성 → Git 작업 트리 → 계획 확인**을 선택하면 커밋하지 않은 `.tf` 수정과 추가도 Plan에 반영됩니다. 실행 계정의 입력과 state는 `deploy/ops/terraform/`의 등록된 디렉터리에서 읽습니다.
- 별도 구성을 선택하려면 같은 체크아웃에 `terraform/newtf/main.tf`처럼 폴더를 추가합니다. **인프라 구성** 창을 다시 열면 `newtf`가 선택지에 나타납니다. [구성 폴더와 실행 범위](lifecycle.md#웹에서-별도-terraform-구성-선택)
- Ansible은 같은 체크아웃의 `ansible/deployment/`에서 수정합니다. 첫 사용 때 [호스트 워커 설정](lifecycle.md#개인-팀-vm의-git-작업-트리-사용)이 필요합니다. 이미 연결한 VM은 설치 갱신 후 호스트 워커를 `sudo systemctl restart albatross-ansible-web`으로 갱신합니다.
- 개인 테스트 스택에서 **서비스 가동**으로 현재 소스를 실행합니다. 서비스가 이미 가동 중이면 변경 없음으로 끝납니다. 기존 테스트 서비스에 수정한 플레이북을 다시 적용할 때는 **서비스 중지 → 서비스 가동** 순서로 실행합니다.

## AWS 인벤토리가 비어 있을 때

인증 오류가 뜨면 관리 웹에서 **AWS 로그인**을 다시 누릅니다. 조회에 성공했는데 목록이 비어 있으면 AWS 계정과 리전, VPC의 `Project` 태그가 선택한 스택과 맞는지 확인합니다.

기존 CLI 방식은 VM에서 `aws sts get-caller-identity --profile albatross`로 세션을 확인한 뒤 관리 API의 자격 증명을 갱신합니다. 임시 자격 증명을 파일에 복사하는 구성에서는 CLI보다 그 파일이 먼저 만료될 수 있습니다. 개인 VM에서 갱신을 자동화하려면 로컬 타이머로 만료 시각이 포함된 임시 자격 증명을 받고 `credential_process`로 읽도록 구성할 수 있습니다. CLI 세션이 끝나면 다시 로그인해야 합니다. [운영 이미지와 AWS 프로필 설정](team-deploy.md#운영-이미지-선택과-배포) · [AWS 자격 증명 프로세스](https://docs.aws.amazon.com/sdkref/latest/guide/feature-process-credentials.html)
