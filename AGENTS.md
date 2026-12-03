# Albatross 관리 저장소 작업 지침

- VMware `261201-mgmt`의 관리 코드와 Compose 설정 작업은 `/home/user1/albatross-mgmt`에서 진행한다. 시작할 때 `git rev-parse --show-toplevel`로 경로를 확인한다.
- 관련 계약을 확인하고 해당 서비스의 기존 테스트를 실행한다. [화면](docs/development/web-requirements.md) · [API](docs/development/api-requirements.md) · [관리 DB](docs/development/db-requirements.md)
- 실행 경로와 팀 설치가 함께 바뀌면 통합 Compose 구성과 [팀 설치 가이드](docs/operations/team-install.md)를 대조한다.
- 로컬 환경 설정과 작업 자료는 각 경로의 `.gitignore`와 루트의 `.local/`을 사용한다.
- 커밋 제목은 핵심 변경 내용을 짧은 한국어 한 줄로 요약한다.
- 변경한 폴더의 `README.md`를 확인하고 실제 코드·설정·사용법과 달라진 내용은 같은 변경에서 갱신한다.
- 관리 Compose의 `AWS_PROFILE`은 기존 값을 유지하고, 운영자가 변경을 요청한 경우에만 수정한다. 팀 웹 AWS 로그인은 `albatross-team`을 사용하며, 수동 AWS 연동은 운영자가 지정한 프로필을 사용한다.
