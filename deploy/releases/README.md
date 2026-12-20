# 팀 실행용 릴리스

처음 설치할 때와 기존 VM에서 `update`를 실행할 때 모두 공식 `main`의 [team-version](team-version)을 읽습니다. 이 파일이 가리키는 Git 태그에서 Compose와 호스트 워커 소스를 가져오고, 같은 버전의 `<버전>.env`에서 이미지 다이제스트를 읽습니다.

## 팀 릴리스 적용

[처음 설치하는 VM](../../docs/operations/team-install.md)은 설치 가이드부터 확인하세요. 이미 설치한 VM에서는 작업이 끝난 뒤 저장소 루트에서 실행합니다.

```sh
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
```

이미 등록된 다른 릴리스로 전환하려면 `update <버전>`처럼 버전을 전달합니다. 작업 브랜치, `deploy/.env`, 관리 DB 볼륨과 AWS 인증·Terraform 상태는 기존 경로를 사용합니다. 릴리스 소스 캐시와 현재 선택은 `MGMT_OPS_DIR/releases`에 보관합니다. Terraform과 Ansible 작업 소스는 현재 체크아웃의 마운트를 계속 사용하며, 호스트 Ansible 워커의 스택과 배포 소스 선택도 VM 설정을 따릅니다.

## 새 릴리스 게시 순서

1. 검증한 `main` 커밋에 버전 태그를 붙이고 [이미지 빌드](../../.github/workflows/publish-images.yml)가 끝나면 웹과 API의 소스 커밋을 대조합니다.
2. 새 `<버전>.env`에 웹 이미지를 고정하고 API, CCE 워커, Ansible 실행 이미지에 같은 API 다이제스트를 지정합니다. 이전 버전 파일은 보존합니다.
3. [설치 검증](../../.github/workflows/verify-install.yml)으로 새 설치와 이전 팀 버전에서의 업데이트를 확인합니다.
4. 검증한 버전을 `team-version`에 반영한 뒤 GitHub Release를 게시합니다. [이미지 승격](../../.github/workflows/promote-team-images.yml)이 끝나면 GHCR의 `latest`와 버전 태그가 같은 다이제스트인지 확인합니다.

CI에서 아직 게시 전인 버전 파일을 확인할 때는 기존 `MGMT_IMAGE_ENV_FILE=releases/<버전>.env` 방식으로 현재 체크아웃의 전체 릴리스 파일을 전달할 수 있습니다. 공식 Git 태그와 고정 이미지가 모두 있어야 합니다. `update`가 없는 이전 브랜치에는 갱신 도구를 한 번 반영합니다.
