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

3. 홈·운영 현황·AWS 비용에서 **AWS 로그인**을 누릅니다. AWS에서 받은 일회용 코드를 [AWS 연결 화면](http://127.0.0.1:8080/setup/aws/)에 넣고 **연결 완료**를 누릅니다. 세션이 만료되면 **AWS 로그인**이 다시 표시됩니다.

기존 기본 설치 VM은 `git pull --ff-only` 후 같은 플레이북을 실행합니다. 관리 DB와 초기 비밀번호 파일을 재사용합니다. 기본 인벤토리는 서울의 `albatross-amazon`과 `albatross-ubuntu`를 조회합니다.

웹에서 **인프라 구성·삭제, 서비스 가동·중지**에 사용할 AWS 환경은 [실습 스택 등록](TEAM-LIFECYCLE.md)에서 연결합니다.
