# Albatross 관리 서버

Albatross 팀원이 각자 VMware에서 관리 웹을 실행하고, 자신의 AWS 계정을 연결해 인프라와 운영 현황을 관리합니다.

## 시작하기

Git과 Ansible이 설치된 Ubuntu 24.04 또는 Rocky Linux 8/9 x86-64 VM에 일반 계정으로 접속합니다. 팀 이미지를 받으려면 처음 한 번 GHCR 읽기 인증을 설정합니다. [GHCR 접속 준비](docs/operations/team-install.md#ghcr-읽기-인증)

```sh
git clone https://github.com/Albatross-1/albatross-mgmt.git
cd albatross-mgmt
ansible-playbook -K deploy/ansible/install.yml -e team_personal_recovery=true
```

SSH 포워딩으로 [관리 웹](http://127.0.0.1:8080)을 열고 `albatross`로 로그인합니다. 접속 명령과 AWS 연결, 웹에서 인프라를 구성하는 절차는 [팀 설치 가이드](docs/operations/team-install.md)에 있습니다.

| 경로 | 내용 |
| --- | --- |
| [`web/`](web/) | React 관리 화면과 Nginx 게이트웨이 |
| [`api/`](api/) | FastAPI 관리 API와 워커 |
| [`db/`](db/) | PostgreSQL 스키마와 데모 데이터 |
| [`deploy/`](deploy/) | Ansible 설치, Compose와 모니터링 |
| [`docs/`](docs/) | 개발 문서와 운영 절차 |

[개발 시작](web/README.md) · [기존 VM 전환](docs/operations/team-install.md#기존-팀-vm-전환) · [운영 설정](docs/operations/management.md)
