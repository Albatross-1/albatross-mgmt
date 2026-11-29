# Albatross 관리 서버

Ubuntu 24.04 또는 Rocky Linux 8/9 VMware에서 Git, `sudo`, 팀 GitHub 저장소 읽기 권한을 준비합니다.

1. VM에서 아래 명령을 실행합니다.

   ```sh
   git clone --branch main https://github.com/Albatross-1/mgmt-docker.git
   cd mgmt-docker
   sh scripts/install.sh
   ```

2. AWS 설정 질문에 Enter를 누르면 서울 리전을 사용합니다. 평소 쓰던 브라우저에서 AWS 콘솔에 먼저 로그인하고, 터미널이 보여 주는 링크에서 승인한 뒤 코드를 터미널에 붙여넣습니다.
3. GitHub 사용자명과 `read:packages` 권한이 있는 classic PAT를 입력합니다. [GitHub 토큰 안내](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#authenticating-to-the-container-registry)
4. 설치가 끝나면 VM에서 [관리 화면](http://127.0.0.1:8080)을 엽니다. Windows에서 열려면 `ssh -N -L 8080:127.0.0.1:8080 사용자@VM_IP`를 실행해 둔 뒤 같은 주소로 접속합니다.

`albatross` 계정의 첫 암호는 VM의 `ops/secrets/console-auth/initial-password`에 준비됩니다. 로그인한 뒤 우측 계정 메뉴에서 바꿀 수 있습니다. [Terraform·Ansible 운영 설정](OPERATIONS.md)

## 예시 서비스 배포

1. 관리 화면에서 스택을 선택해 **인프라 구성 → 서비스 가동**을 실행합니다.
2. SSM을 쓸 스택은 워커 설정의 `management_transport`를 `ssm`으로 지정하고 관리 VM에 AWS Session Manager 플러그인을 설치합니다.
3. `github_releases`를 활성화한 워커는 검증된 비공개 GitHub 릴리스에서 자료를 고릅니다. 30분 동안 EC2가 설치를 시작할 때마다 새 URL을 발급합니다. 관리 VM에는 두 저장소의 릴리스 읽기 권한이 필요합니다.
4. 예시 FE·BE의 `main`에 푸시하면 관리 VM에서 검증하고 릴리스를 게시합니다. 실행 중인 EC2가 해당 파일을 받아 검증한 뒤 서비스를 갱신합니다.
