# 팀 실행용 릴리스

최초 Ansible 설치와 기존 VM 업데이트가 같은 릴리스 파일을 사용합니다. 기존 VM의 저장소에서 한 줄로 적용합니다.

```sh
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
```

공식 `main`의 [`team-version`](team-version)이 팀 버전을 가리킵니다. 그 버전의 Git 태그에는 Compose와 호스트 워커 소스가 있고, [`v0.1.8.env`](v0.1.8.env)와 같은 버전 파일에는 웹·FastAPI·CCE 워커·호스트 Ansible 실행 이미지가 고정돼 있습니다. 검증한 새 조합을 게시할 때 버전 파일을 추가하고 `team-version`을 변경합니다. 기존 버전에서는 이미지 설정을 다시 쓰지 않습니다.

이미 등록된 다른 릴리스로 전환하려면 `update v0.1.8`처럼 버전을 전달합니다. 작업 브랜치, `deploy/.env`, 관리 DB 볼륨과 AWS 인증·Terraform 상태는 기존 경로를 사용합니다. 릴리스 소스 캐시와 현재 선택은 `MGMT_OPS_DIR/releases`에 보관합니다. Terraform과 Ansible 작업 소스는 현재 체크아웃의 마운트를 계속 사용하며, 호스트 Ansible 워커의 스택과 배포 소스 선택도 VM 설정을 따릅니다.

CI에서 아직 게시 전인 버전 파일을 확인할 때는 기존 `MGMT_IMAGE_ENV_FILE=releases/<버전>.env` 방식으로 현재 체크아웃의 전체 릴리스 파일을 전달할 수 있습니다. 공식 Git 태그와 고정 이미지가 모두 있어야 합니다. `update`가 없는 이전 브랜치에는 갱신 도구를 한 번 반영합니다.

[`v0.1.7-web.1.env`](v0.1.7-web.1.env)는 이전 웹 전용 조합의 기록입니다. 새 VM은 [팀 설치 가이드](../../docs/operations/team-install.md)로 먼저 준비합니다.
