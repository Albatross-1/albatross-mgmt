# Albatross 관리 저장소 작업 지침

- VMware `261201-mgmt`의 관리 코드와 Compose 설정 작업은 `/home/user1/albatross-mgmt`에서 진행한다. 시작할 때 `git rev-parse --show-toplevel`로 경로를 확인한다.
- 관련 계약을 확인하고 해당 서비스의 기존 테스트를 실행한다. [화면](docs/development/web-requirements.md) · [API](docs/development/api-requirements.md) · [관리 DB](docs/development/db-requirements.md)
- 실행 경로와 팀 설치가 함께 바뀌면 통합 Compose 구성과 [팀 설치 가이드](docs/operations/team-install.md)를 대조한다.
- 로컬 환경 설정과 작업 자료는 각 경로의 `.gitignore`와 루트의 `.local/`을 사용한다.
- 커밋 제목은 핵심 변경 내용을 짧은 한국어 한 줄로 요약한다.
- 변경한 폴더의 `README.md`를 확인하고 실제 코드·설정·사용법과 달라진 내용은 같은 변경에서 갱신한다.

## VM별 운영 설정

- 팀원별 `deploy/.env`, AWS 인증과 SSH 키, Terraform 입력 파일(`*.tfvars`, `*.tfvars.json`)과 state는 운영자가 해당 변경을 명시했을 때만 수정하거나 교체하거나 삭제한다. 이 규칙은 `MGMT_OPS_DIR` 등으로 지정한 외부 경로에도 적용한다.
- 공통 기본값은 설정 예시와 설치 코드에서 관리한다. Ansible 재설치와 `update`는 각 VM에 설정된 값을 보존하고 해당 단계에 필요한 누락값만 채운다.
- 팀 웹 AWS 로그인은 `albatross-team`을 사용한다. 수동 AWS 연동은 운영자가 지정한 `AWS_PROFILE`을 유지한다.
