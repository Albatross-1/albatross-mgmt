---
name: albatross-mgmt
description: Prepare a new Albatross management VM in Windows VMware Workstation or update an existing team VM. Use for Albatross VMware cloning, SSH and VS Code setup, first Ansible install, or team Compose release updates.
---

# Albatross 관리 VM

[저장소 README](../../../README.md)의 **설치**, **관리 웹 열기**, **기존 VM 업데이트**를 먼저 읽는다. 설치 명령, 경로, 포트와 릴리스 처리 방식은 최신 README를 우선한다. [AGENTS.md](../../../AGENTS.md)와 [공용 환경변수 예시](../../../deploy/.env.example)도 확인한다.

작업 전에 신규 설치인지 기존 VM 업데이트인지, 대상 VM 이름과 실제 VMX 또는 SSH 별칭을 확인한다. 필요한 **기존** 파일·디렉터리·계정이나 권한을 찾지 못하면 멈추고 사용자에게 해당 이름이나 경로를 묻는다. 새로 만들기로 한 폴더는 예외다. 기존 VM의 비밀값이나 state를 다른 VM에서 가져오지 않는다.

## 신규 VM 설치

1. 원본은 VMware Workstation 라이브러리의 `mgmt`다. 없으면 사용자가 지정한 기존 VM을 원본으로 쓴다. 원본 또는 새 이름이 정해지지 않았으면 질문한다. 라이브러리와 실제 `.vmx`를 대조한다. `vmrun -T ws list`는 실행 중인 VM만 표시한다. 원본 종료 상태, 대상 경로, 가용 디스크와 메모리를 확인한다. 원본이 사용 중이거나 새 이름에 기존 VM이 있으면 사용자에게 확인한다.
2. Workstation의 전체 복제 기능이나 `vmrun`의 `full` 옵션을 사용한다. 복제본에 사용자 지정 이름과 **4 vCPU·8 GiB(8192 MiB)**를 할당하고 VMware 설정에서 총 자원을 확인한다. 원본과 다른 UUID·NIC MAC을 사용한다. Workstation이 물으면 새 복제본에서 **I copied it**을 선택한다. 원본 고정 IP가 있으면 분리된 상태에서 복제본 네트워크를 확인해 충돌을 피한다.

   ```powershell
   & $vmrun -T ws clone $sourceVmx $targetVmx full "-cloneName=$vmName"
   ```

3. 복제본에서 Linux hostname을 새 이름으로 맞춘 뒤 VMware Tools 또는 게스트 콘솔의 `ip -br addr`, `ip route`로 접속 주소를 확인한다. NAT와 호스트 전용 NIC가 따로 있으면 기존 주소 할당과 기본 경로를 확인한다. 복제본의 호스트 키가 원본과 같으면 복제본에서만 재생성하고 게스트 콘솔에서 확인한 지문으로 첫 연결을 검증한다. 접속 주소나 지문을 확인할 수 없으면 사용자에게 묻는다.
4. Windows의 `C:/mykeys`에서 `vmware_key` 또는 `vmware_key.pem`을 확인한다. 폴더가 없거나 키를 하나로 특정할 수 없으면 사용자에게 경로를 묻는다. 개인 키는 Windows에서 그대로 사용한다. Windows OpenSSH의 기존 별칭을 보존한 채 새 별칭을 등록한다. 아래 주소와 키 경로는 팀 공용 예시다.

   ```sshconfig
   Host mgmt-team-test
       HostName 192.0.2.10
       User user1
       Port 22
       IdentityFile "C:/mykeys/vmware_key.pem"
       IdentitiesOnly yes
   ```

5. `ssh -G`로 별칭을 확인하고 검증한 호스트 키로 `user1` SSH 접속을 시험한다. `user1`과 `/home/user1`이 일치하는지 확인한다. 실제 계정이나 홈 경로가 다르면 사용자에게 묻는다. VS Code에서 **Remote-SSH: Connect to Host…**로 같은 별칭에 접속하고 원격 상태 표시나 **Remote - SSH** 로그에서 연결 결과를 확인한다.
6. 게스트의 `/home/user1`에서 README의 Git clone 및 Ansible 설치 명령을 실행한다. 설치 대상은 `/home/user1/albatross-mgmt`다. 기존 체크아웃이나 기존 Compose 프로젝트가 있다면 새 설치로 간주하지 말고 사용자에게 대상을 확인한다. Git·Ansible·sudo가 준비된 뒤 README의 일반 사용자 설치 절차를 따른다. sudo가 암호를 요구하면 사용자 입력을 받는다.
7. README의 Windows SSH 포워딩을 열고 웹과 `/api/health`를 확인한다. 포트 사용 중이면 변경할 포트와 브라우저 주소를 사용자와 확인한다. AWS 로그인이나 Terraform Plan은 요청된 범위에서만 따로 진행한다.

## 기존 VM 업데이트

1. SSH 별칭 뒤의 실제 hostname과 Git 루트가 대상 VM의 Albatross 체크아웃인지 확인한다. `git status --short --branch`, Compose 상태와 진행 중인 Terraform·Ansible·CCE 작업을 확인한다. 운영 경로·DB 볼륨·AWS 인증·SSH 키·개인 tfvars와 state는 기존 것을 사용한다.
2. 팀 릴리스만 갱신할 때는 README의 `MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update`를 실행한다. 소스도 함께 갱신하려면 README대로 깨끗한 `main`에서 `git pull --ff-only origin main`을 먼저 실행한다. 작업 브랜치 정책이 불명확하면 사용자에게 확인한다. 현재 래퍼가 공식 릴리스의 Compose와 이미지를 정상적으로 전환하면 사전 중지는 생략한다.
3. 이미지 충돌로 공식 업데이트가 실패했고 정지가 필요한 경우에만 아래 순서로 복구한다. **정지 전에** 체크아웃, 업데이트 스크립트와 `main`, 깨끗한 작업 트리, 운영 경로를 확인한다. Terraform·Ansible·CCE 작업이 모두 끝났는지 확인하고 현재 적용된 릴리스를 기록한다. 미커밋 변경이나 분기된 이력이 있으면 사용자에게 물어보고 대기한다.

   1. `MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh stop`으로 해당 VM의 기존 프로젝트를 중지한다.
   2. `main`이 아니면 `git switch main`을 실행하고, `git pull --ff-only origin main`으로 갱신한다.
   3. 공식 `update` 명령으로 새 릴리스의 Compose를 기동한다.
   4. 같은 프로젝트의 컨테이너 상태, 기존 웹 주소, `/api/health`를 확인한다.

4. 중지 후 Git 갱신이나 `update`가 실패하면 현재 적용된 릴리스와 컨테이너를 다시 확인한다. 이전 릴리스와 기존 컨테이너가 그대로 있으면 `MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh start`로 재개하고 상태를 확인한다. 복구 대상을 특정할 수 없으면 사용자에게 확인한다.
5. 확인한 VM 이름, Git 기준과 적용 릴리스, SSH·VS Code·웹의 확인 결과를 보고한다. 실패 시 실패 단계와 사용자에게 필요한 입력을 전달한다.
