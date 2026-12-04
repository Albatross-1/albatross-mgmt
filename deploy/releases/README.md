# 팀 실행용 이미지 조합

[`v0.1.8.env`](v0.1.8.env)는 같은 릴리스에서 빌드한 웹, FastAPI와 워커를 이미지 다이제스트로 고정합니다. [`v0.1.7-web.1.env`](v0.1.7-web.1.env)는 이전 웹 전용 패키지와 `v0.1.7` FastAPI·워커 조합입니다.

## 기존 팀 VM에서 실행

Terraform·Ansible·CCE 작업을 마친 뒤 VM의 기존 `albatross-mgmt` 디렉터리에서 실행합니다.

기본 `latest` 설정을 쓰는 VM은 평소와 같은 명령으로 팀 공용 이미지를 받습니다.

```sh
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
```

이 웹·API·워커 조합을 고정해 실행할 때는 패키지 설정을 지정합니다.

```sh
git pull --ff-only && MGMT_DOCKER_SUDO=1 MGMT_IMAGE_ENV_FILE=releases/v0.1.8.env sh deploy/scripts/team-compose.sh update
```

이 설정은 이미지 주소만 제공합니다. VM의 `deploy/.env`, 관리 DB 볼륨, AWS 프로필과 운영 경로를 사용합니다. 같은 조합으로 다시 갱신할 때도 `MGMT_IMAGE_ENV_FILE`을 지정합니다. 셸에 `MGMT_FE_IMAGE`, `MGMT_API_IMAGE`, `MGMT_WORKER_IMAGE`를 내보낸 경우에는 해당 변수들이 이 파일보다 우선하므로 실행 전에 셸에서 해제합니다.

새 VM은 [팀 설치 가이드](../../docs/operations/team-install.md)로 먼저 준비합니다.
