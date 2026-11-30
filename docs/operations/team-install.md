# Albatross 관리 서버

Albatross는 VMware에 설치하는 관리 서버입니다. 팀원은 각자 VM에 같은 구성을 설치하고, 한 관리 웹에서 자신의 AWS 계정을 연결해 인프라를 구성하고 운영 현황을 확인합니다.

## 팀원 설치

### 1. VM에 관리 서버 설치

인터넷에 연결된 Ubuntu 24.04 또는 Rocky Linux 8/9 x86-64 VM을 준비합니다. 본인 SSH 키로 접속하고, `sudo`를 사용할 수 있는 일반 계정에서 실행합니다. Git과 Ansible이 없다면 운영체제에 맞춰 설치합니다.

- Ubuntu에서 `sudo apt-get update && sudo apt-get install -y git ansible-core`
- Rocky Linux에서 `sudo dnf install -y git ansible-core`

```sh
git clone https://github.com/Albatross-1/albatross-mgmt.git
cd albatross-mgmt
```

#### GHCR 읽기 인증

비공개 팀 이미지를 처음 받을 VM은 아래 명령으로 Docker를 설치한 뒤, 본인 GitHub 계정으로 GHCR에 로그인합니다. 비밀번호 프롬프트에 `read:packages` 권한을 갖고 조직 패키지를 읽을 수 있는 토큰을 입력합니다. [GitHub Container registry 인증](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#authenticating-to-the-container-registry)

```sh
ansible-playbook -K deploy/ansible/install.yml --tags bootstrap
sudo -H "$(command -v docker)" login ghcr.io
```

개인 VMware에 관리 웹을 설치하고 로그인 화면에서 비밀번호 초기화를 쓸 수 있게 합니다.

```sh
ansible-playbook -K deploy/ansible/install.yml -e team_personal_recovery=true
```

설치에 필요한 [DB 스키마](../../db/sql/), [Terraform](../../terraform/)과 [Ansible](../../ansible/)은 같은 저장소에 있습니다. 플레이북은 [팀 이미지 목록](../../deploy/images.team.env)에 있는 이미지를 받아 관리 서버를 시작합니다.

### 2. 관리 웹 접속

Windows PowerShell에서 본인 접속 정보로 SSH 포워딩을 열어 둡니다.

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8080:127.0.0.1:8080 -i "개인키_경로" "사용자@VM_IP"
```

[관리 화면](http://127.0.0.1:8080)에서 `albatross`로 로그인합니다. 처음 로그인할 때 쓸 비밀번호는 VM에서 확인합니다.

```sh
cat deploy/ops/secrets/console-auth/initial-password
```

Windows의 8080 포트를 이미 쓰고 있다면 포워딩의 첫 번째 포트를 바꿉니다. 예를 들어 `127.0.0.1:18086:127.0.0.1:8080`을 사용하면 브라우저 주소는 `http://127.0.0.1:18086`입니다. VM의 `deploy/.env`에 `MGMT_AUTH_ORIGIN=http://127.0.0.1:18086`을 지정하고 설치 명령을 한 번 더 실행합니다.

개인 VM에서 비밀번호 초기화를 켜려면 복구 기능이 포함된 이미지로 설치할 때 `-e team_personal_recovery=true`를 추가합니다. 이후 설치 갱신에도 설정이 유지됩니다. VM 루프백 또는 SSH 포워딩으로 접속한 경우 로그인 화면의 비밀번호 초기화에서 새 비밀번호를 설정할 수 있습니다. [복구 경로와 배포 설정](api.md#개인-vm-비밀번호-복구)

### 3. 내 AWS 계정 연결

홈, 운영 현황, AWS 비용 중 하나에서 **AWS 로그인**을 누릅니다. 연결 팝업에서 공식 AWS 로그인과 필요한 MFA를 마치면 원래 보고 있던 화면의 AWS 정보가 갱신됩니다. 팝업을 차단한 브라우저에서는 같은 탭으로 진행할 수 있습니다. 연결이 만료되면 같은 버튼으로 다시 로그인합니다.

AWS 로그인 기본 리전은 `us-east-1`이고, 기본 인벤토리와 실습 인프라는 서울(`ap-northeast-2`)의 `albatross-amazon`, `albatross-ubuntu`를 기준으로 합니다. 특정 AWS 계정만 연결할 VM은 `.env`에 `MGMT_TEAM_AWS_ACCOUNT_ID`를 지정합니다.

### 4. 같은 웹에서 AWS 인프라 구성

1. **운영 현황**에서 **Amazon Linux 2023** 또는 **Ubuntu 24.04**를 선택합니다. AWS 연결 후 새 스택은 실행 대상이 자동으로 준비됩니다.
2. **인프라 구성 → 계획 확인**을 눌러 선택한 스택과 리전, 생성될 리소스를 검토합니다. **승인하고 적용**을 누르면 백엔드가 연결 계정에서 Terraform을 실행합니다. 설치를 마친 뒤 이 과정은 관리 웹에서 진행합니다.
3. **인프라 구성 완료**가 표시되면 같은 화면의 **실행 기록**과 **AWS 구성도**에서 결과를 확인합니다.

스택당 EC2 5대와 NAT 게이트웨이, ALB 등을 사용하므로 AWS 요금이 발생합니다. 허용할 ALB 클라이언트 IP가 있으면 첫 AWS 연결 전에 `.env`에 `MGMT_TEAM_EDGE_IPV4_CIDRS`를 쉼표로 구분하여 지정합니다. 기본값은 문서 예제 주소만 허용합니다.

같은 프로젝트의 VPC가 이미 있으면 운영 현황에서 조회할 수 있습니다. 구성하려면 기존 Terraform state를 먼저 등록합니다. 기존 state 등록과 **서비스 가동·중지** 워커 설정은 [실습 스택 등록](lifecycle.md)을 참고합니다.

## 기존 팀 VM 전환

예전 `mgmt-docker` 설치가 있는 VM에서는 통합 저장소를 별도 경로에 clone합니다. 이전 `.env`를 새 저장소의 `deploy/.env`에 복사하고 다음 값을 확인합니다.

- `COMPOSE_PROJECT_NAME`을 현재 관리 컨테이너의 Compose 프로젝트명으로 맞춥니다. 기본 팀 설치에서는 `albatross-mgmt`입니다.
- `MGMT_OPS_DIR`은 기존 설치의 `ops`에 대한 **절대 경로**를 사용합니다. 관리 DB 암호 파일, AWS 연결, 인벤토리와 Terraform state가 이 디렉터리에 있습니다.
- 기존 `MGMT_HTTP_PORT`와 `MGMT_AUTH_ORIGIN` 값을 유지합니다. [배포와 롤백](team-deploy.md)

진행 중인 Terraform과 서비스 작업이 완료된 뒤 새 checkout에서 설치 명령을 실행합니다. 이전 볼륨과 관리 DB를 재사용하며, 관리 웹 로그인과 실행 기록을 확인합니다.

## 통합 저장소 업데이트

`albatross-mgmt` 디렉터리에서 실행합니다.

```sh
git pull --ff-only
ansible-playbook -K deploy/ansible/install.yml
```

이전 팀 설치에서 실행 대상을 준비한 뒤 **인프라 구성**이 계속 비활성화돼 있으면 [AWS 연결 화면](http://127.0.0.1:8080/setup/aws/)에서 **Terraform 실행 대상 준비**를 누르고 운영 현황을 다시 엽니다.

운영자용 구성과 배포 절차는 [운영 설정](management.md)을 참고합니다.

## AWS 인벤토리가 비어 있을 때

인증 오류가 뜨면 관리 웹에서 **AWS 로그인**을 다시 누릅니다. 조회에 성공했는데 목록이 비어 있으면 AWS 계정과 리전, VPC의 `Project` 태그가 선택한 스택과 맞는지 확인합니다.

기존 CLI 방식은 VM에서 `aws sts get-caller-identity --profile albatross`로 세션을 확인한 뒤 관리 API의 자격 증명을 갱신합니다. 임시 자격 증명을 파일에 복사하는 구성에서는 CLI보다 그 파일이 먼저 만료될 수 있습니다. 개인 VM에서 갱신을 자동화하려면 로컬 타이머로 만료 시각이 포함된 임시 자격 증명을 받고 `credential_process`로 읽도록 구성할 수 있습니다. CLI 세션이 끝나면 다시 로그인해야 합니다. [운영 이미지와 AWS 프로필 설정](team-deploy.md#운영-이미지-선택과-배포) · [AWS 자격 증명 프로세스](https://docs.aws.amazon.com/sdkref/latest/guide/feature-process-credentials.html)
