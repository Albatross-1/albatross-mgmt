# Albatross 관리 서버

AWS 서버의 CCE 취약점 점검·조치와 인프라 운영을 위한 관리 화면입니다.

## 팀원 설치

Ubuntu 24.04 또는 Rocky Linux 8/9 x86-64 VM에 일반 계정으로 SSH 접속합니다. Git과 Ansible이 없다면 한 번 설치합니다.

- Ubuntu에서 `sudo apt-get update && sudo apt-get install -y git ansible-core`
- Rocky Linux에서 `sudo dnf install -y git ansible-core`

```sh
git clone https://github.com/Albatross-1/mgmt-docker.git
cd mgmt-docker
ansible-playbook -K ansible/install.yml
```

플레이북이 DB·Terraform·Ansible 소스와 GHCR 이미지를 받아 관리 화면을 시작합니다. GitHub 토큰 없이 설치할 수 있습니다.

1. Windows에서 접속할 경우 PowerShell에서 SSH 포워딩을 켜 둡니다.

   ```powershell
   ssh -N -L 127.0.0.1:8080:127.0.0.1:8080 사용자@VM_IP
   ```

2. [관리 화면](http://127.0.0.1:8080)에서 `albatross`로 로그인합니다. 최초 암호는 VM에서 확인합니다.

   ```sh
   cat ops/secrets/console-auth/initial-password && printf '\n'
   ```

3. 홈·운영 현황·AWS 비용에서 **AWS 로그인**을 누릅니다. 같은 탭의 AWS 공식 화면에서 로그인 또는 MFA를 마치면 Albatross로 돌아옵니다. 세션이 만료되면 **AWS 로그인**이 다시 표시됩니다.

AWS 로그인은 브라우저의 `http://127.0.0.1` 관리 주소를 콜백에 사용합니다. SSH 로컬 포트가 8080과 다르면 VM의 `.env`에서 `MGMT_AUTH_ORIGIN`에 브라우저 주소를 지정합니다. 인증 기본 리전은 `us-east-1`이며, 필요한 경우 `MGMT_TEAM_AWS_SIGNIN_REGION`으로 변경할 수 있습니다. `MGMT_TEAM_AWS_ACCOUNT_ID`를 지정하면 해당 AWS 계정만 연결할 수 있습니다.

기존 기본 설치 VM은 `git pull --ff-only` 후 같은 플레이북을 실행합니다. 관리 DB와 초기 비밀번호 파일을 재사용합니다. 기본 인벤토리는 서울의 `albatross-amazon`과 `albatross-ubuntu`를 조회합니다.

새 AWS 실습 스택의 Terraform 실행 대상은 AWS 로그인 후 준비됩니다. 운영 현황에서 Amazon Linux 또는 Ubuntu를 선택한 뒤 **인프라 구성 → 계획 확인 → 승인하고 적용** 순서로 진행합니다. 계획을 승인하면 연결한 AWS 계정에서 프로비저닝을 시작하고, 같은 화면에서 실행 기록과 AWS 구성도를 확인할 수 있습니다. 스택당 EC2 5대, NAT 게이트웨이와 ALB 등을 사용하므로 AWS 요금이 발생할 수 있습니다. 허용할 ALB 클라이언트 IP가 있으면 첫 연결 전에 VM의 `.env`에 `MGMT_TEAM_EDGE_IPV4_CIDRS`를 쉼표로 구분하여 지정합니다. 기본값은 문서 예제 주소만 허용합니다.

업데이트 전에 실행 대상을 준비한 VM에서 **인프라 구성**이 비활성화돼 있으면 [AWS 연결 화면](http://127.0.0.1:8080/setup/aws/)에서 **Terraform 실행 대상 준비**를 누르고 운영 현황을 다시 엽니다.

기존 AWS 환경의 Terraform state 등록과 **서비스 가동·중지**에 필요한 워커 설정은 [실습 스택 등록](TEAM-LIFECYCLE.md)을 참고합니다.
