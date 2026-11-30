# Albatross 관리 서버

AWS 서버의 CCE 취약점 점검·조치와 인프라 운영을 위한 관리 화면입니다.

## 팀원 설치

Ubuntu 24.04 또는 Rocky Linux 8/9 x86-64 VM에서 Git, `sudo`, 팀 저장소와 GHCR 패키지 읽기 권한을 준비합니다.

1. VM에서 본인 계정으로 실행합니다.

   ```sh
   git clone --branch main https://github.com/Albatross-1/mgmt-docker.git
   cd mgmt-docker
   sh scripts/install.sh
   ```

2. AWS CLI 프로필은 Enter를 누르면 `albatross`입니다. 평소 AWS 콘솔 로그인으로 접속한다면 브라우저 로그인을 선택합니다. 서울 리전은 `ap-northeast-2`입니다. [AWS CLI 브라우저 로그인](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html)
3. GitHub 사용자명과 본인의 `read:packages` 권한이 있는 classic PAT를 입력합니다. 입력한 토큰은 화면에 보이지 않습니다. 조직이 SSO를 요구하면 토큰도 승인합니다. [GHCR 인증 안내](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#authenticating-to-the-container-registry)
4. VM의 [관리 화면](http://127.0.0.1:8080)에 접속합니다. Windows에서 보려면 PowerShell에 포워딩을 열어 둔 뒤 같은 주소를 사용합니다.

   ```powershell
   ssh -N -L 127.0.0.1:8080:127.0.0.1:8080 사용자@VM_IP
   ```

첫 로그인 계정은 `albatross`입니다. 초기 암호는 아래 명령으로 확인하세요. 끝에 줄바꿈을 붙여 암호만 편하게 복사할 수 있습니다.

```sh
cat ops/secrets/console-auth/initial-password && printf '\n'
```

최초 기동 때 만들어진 계정과 변경한 암호는 관리 DB에 남습니다. 기존 DB 볼륨으로 다시 설치해도 초기 암호 파일이 현재 암호를 덮어쓰지 않습니다. 로그인 뒤 우측 계정 메뉴에서 암호를 변경할 수 있습니다.

설치기는 DB·Terraform·Ansible 소스와 [고정된 GHCR 이미지](images.team.env)를 받아 Docker Compose를 시작합니다.

## 관리 서버 다시 실행

`install.sh`가 끝나면 관리 서버가 이미 실행 중입니다. 기본 설치를 다시 올리려면 VM의 `mgmt-docker` 폴더에서 실행합니다.

```sh
sh scripts/team-compose.sh deploy
sh scripts/team-compose.sh ps --all
curl -fsS http://127.0.0.1:8080/api/health
```

`deploy`는 설치 때 저장한 설정과 이미지를 사용합니다. 설치 직후 `docker.sock` 권한 오류가 나면 VM에 SSH로 다시 접속한 뒤 `docker info`로 권한을 확인하세요. 지금 터미널에서 바로 기동하려면 아래처럼 실행합니다.

```sh
sudo -v && MGMT_DOCKER_SUDO=1 sh scripts/team-compose.sh deploy
```

이미지를 새로 받아야 하는데 GHCR 인증 오류가 나면 `sh scripts/team-compose.sh deploy-interactive`로 본인의 토큰을 다시 입력하세요.

AWS 실습 스택을 연결한 VM에서는 [실습 스택 등록](TEAM-LIFECYCLE.md#호스트-워커와-ssm-연결)의 기동 명령을 사용합니다. `ops/terraform-team.env`와 `ops/ansible-team.env`는 실습 등록 중에 직접 만드는 파일입니다. 기본 설치 중에 실습용 환경 변수를 이미 설정했다면 아래 명령으로 지운 뒤 기본 기동 명령을 실행합니다.

```sh
unset MGMT_TERRAFORM_ENABLED MGMT_TERRAFORM_ENV MGMT_ANSIBLE_ENV
```

AWS 실습의 **인프라 구성 → 서비스 가동 → 서비스 중지 → 인프라 삭제**까지 사용하려면 [실습 스택 등록](TEAM-LIFECYCLE.md)을 이어서 진행하세요.
