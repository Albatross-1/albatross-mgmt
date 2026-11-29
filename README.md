# Albatross Ansible 작업본

운영 VMware에서 사용한 두 Ansible 소스를 보관합니다.

- `deployment/`에는 웹·API·DB를 배포하는 플레이북과 역할이 있습니다.
- `audit/`에는 관리 스택의 CCE 점검·재점검·조치 플레이북과 스크립트가 있습니다.

실제 서버에서 실행할 때는 해당 환경의 인벤토리, SSH 접속 설정과 필요한 변수 파일을 준비합니다. 전체 배포 순서는 [배포 플레이북](deployment/deploy.yml), CCE 사용법은 [점검 문서](audit/README.md)에서 확인할 수 있습니다.

EC2는 Telegraf와 uv를 HTTPS로 직접 받고 SHA-256을 확인합니다. GitHub 릴리스로 앱을 설치하려면 Web과 API에 각각 `web_github_release`, `api_github_release`를 전달합니다. 값은 만료 URL인 `url`과 압축 파일의 `sha256`입니다. 관리 VM에서 URL을 발급하고, 각 EC2는 파일을 검증한 후 설치합니다.
