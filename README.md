# Albatross 관리 서버

Ubuntu 24.04 또는 Rocky Linux 8/9 VMware에서 Git, `sudo`, 팀 GitHub 저장소 읽기 권한을 준비합니다.

1. VM에서 아래 명령을 실행합니다.

   ```sh
   git clone --branch main https://github.com/Albatross-1/mgmt-docker.git
   cd mgmt-docker
   sh scripts/install.sh
   ```

2. AWS 프로필 이름은 Enter로 넘깁니다. 평소 AWS 콘솔에 로그인하던 분은 기본 옵션을 고르고 화면에 나온 브라우저 안내를 따릅니다. 관리 화면의 `albatross` 암호를 정한 뒤 GitHub 사용자명과 `read:packages` 권한이 있는 classic PAT를 입력합니다.
3. 설치가 끝나면 VM에서 [관리 화면](http://127.0.0.1:8080)을 엽니다. Windows에서 열려면 `ssh -N -L 8080:127.0.0.1:8080 사용자@VM_IP`를 실행해 둔 뒤 같은 주소로 접속합니다.

설치 스크립트가 관리 DB·Terraform·Ansible 저장소를 받고 검증된 FE·FastAPI 이미지를 실행합니다. Terraform이나 Ansible을 실제 AWS에서 실행할 때는 [운영 설정](OPERATIONS.md)을 참고하세요.
