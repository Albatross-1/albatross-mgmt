---
name: albatross-mgmt
description: Clone an Albatross VM in Windows VMware Workstation, or install and update Albatross on an existing Linux VM through VS Code Remote SSH. Use for VMware setup, first Ansible install on a connected guest, and team Compose release updates.
---

# Albatross 관리 VM

[저장소 README](../../../README.md)의 **설치**, **관리 웹 열기**, **기존 VM 업데이트**를 먼저 읽는다. 설치 명령, 경로, 포트와 릴리스 처리 방식은 최신 README를 우선한다. [AGENTS.md](../../../AGENTS.md)와 [공용 환경변수 예시](../../../deploy/.env.example)도 확인한다.

작업 전에 새 VM을 만들지, 이미 있는 VM에 처음 설치할지, 설치된 Albatross를 업데이트할지 확인한다. VM을 복제할 때는 실제 VMX를 확인하고 접속한 VM에서 작업할 때는 대상 호스트와 계정을 확인한다. 필요한 **기존** 파일·디렉터리·계정이나 권한을 찾지 못하면 사용자에게 해당 이름이나 경로를 묻는다. 새로 만들기로 한 폴더는 예외다. 기존 VM의 비밀값이나 state를 다른 VM에서 가져오지 않는다. AWS 로그인이나 Terraform Plan은 요청된 범위에서 별도로 진행한다.

## 이미 VS Code Remote SSH로 접속한 VM

1. VS Code의 `SSH: <별칭>` 표시와 실제 명령 실행 위치를 따로 확인한다. 실행할 셸에서 `hostname -s`, `id -un`, `pwd`를 확인해 대상 Linux VM과 계정을 대조한다. Codex 셸이 Windows에서 실행 중이면 확인한 기존 SSH 별칭을 통해 VM에서 명령을 실행한다. 대상이 일치하면 VMware 복제나 Windows SSH 재설정 단계는 건너뛴다.
2. **신규 설치**는 VM의 `/home/user1`에서 [README의 Git clone과 Ansible 설치](../../../README.md#1-vm에-관리-서버-설치)를 따른다. 공식 저장소를 이미 clone만 해 둔 경우 Git 루트와 `origin`을 확인해 같은 체크아웃을 쓴다. 기존 Compose 프로젝트나 운영 데이터가 있으면 상태를 확인한 뒤 [기존 VM 업데이트](#기존-vm-업데이트)로 진행한다. 설치 여부가 불명확하거나 sudo 암호가 필요하면 사용자에게 확인한다.
3. **업데이트**는 원격 터미널에서 기존 Albatross 체크아웃을 확인한 뒤 [기존 VM 업데이트](#기존-vm-업데이트) 절차를 실행한다. Git 소스 갱신과 팀 릴리스 전환은 README에 적힌 순서를 따른다.
4. 설치나 업데이트가 끝나면 VM에서 `MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh ps`를 실행하고 VM의 루프백 주소에서 `/api/health` 응답을 확인한다. Windows 브라우저는 실제 사용 중인 VS Code **Ports** 포워딩이나 [README의 Windows SSH 포워딩](../../../README.md#2-관리-웹-열기)으로 확인한다. VM 포트는 `MGMT_HTTP_PORT`, 브라우저 주소는 `MGMT_AUTH_ORIGIN`을 기준으로 삼고 기존 포워딩과 설정값을 우선 사용한다.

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
6. 연결이 확인되면 [이미 VS Code Remote SSH로 접속한 VM](#이미-vs-code-remote-ssh로-접속한-vm)의 신규 설치와 접속 확인을 따른다.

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
