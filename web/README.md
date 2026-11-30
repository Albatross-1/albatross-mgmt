# Albatross 관리 화면

Albatross의 AWS·VMware 서버와 서비스 상태, 서버 지표, 장애 기록, CCE 점검 결과를 확인하는 화면입니다. 처음이라면 데모에서 예시 데이터로 화면을 둘러보세요.

## 준비물

- 데모 실행에는 Git, Docker와 Docker Compose가 필요합니다. Windows에서는 Docker에 연결된 WSL 터미널에서 Compose 명령을 실행할 수 있습니다.
- 화면 코드를 수정하는 경우에는 Node.js 24와 npm도 설치하세요.

## 데모 실행

1. `mgmt-fe`, `mgmt-docker`, `mgmt-fastapi`, `mgmt-db`를 같은 상위 폴더에 받아 둡니다. 처음 받는 팀원은 저장소에 접근할 수 있는지 확인하세요. [mgmt-docker](https://github.com/Albatross-1/mgmt-docker) · [mgmt-fastapi](https://github.com/Albatross-1/mgmt-fastapi) · [mgmt-db](https://github.com/Albatross-1/mgmt-db)
2. 상위 폴더에서 터미널을 열고 아래 명령을 실행합니다.

   ```sh
   cd mgmt-docker
   sh init.sh
   MGMT_ENV=dev docker compose up -d --build --wait
   ```

3. 브라우저에서 [데모 화면](http://127.0.0.1:8080)을 엽니다. **운영 현황**에서 예시 구성도를 확인하고 **CCE 점검**이나 **보고서**에서 데모를 이어갈 수 있습니다.

## 화면 코드 수정

데모를 켜 둔 상태에서 별도 터미널을 열고 `mgmt-fe` 폴더에서 아래 명령을 실행합니다. 개발 화면은 Compose의 데모 API를 사용합니다.

**Windows PowerShell**

```powershell
npm ci
$env:MGMT_API_TARGET = 'http://127.0.0.1:8080'
npm run dev -- --host 127.0.0.1
```

**Bash**

```bash
npm ci
MGMT_API_TARGET=http://127.0.0.1:8080 npm run dev -- --host 127.0.0.1
```

브라우저에서 터미널에 나온 주소를 엽니다. 기본 주소는 `http://127.0.0.1:5173`입니다. 변경을 보내기 전에 빌드와 테스트를 실행하세요. 기본 빌드 결과는 `dist/`에 저장됩니다.

```sh
npm run build
node --test tests/*.test.mjs
```

## 화면이 안 열리거나 비어 있을 때

- 데모 주소가 열리지 않으면 `mgmt-docker`에서 `MGMT_ENV=dev docker compose ps --all`로 실행 상태를 봅니다. API는 [상태 확인 주소](http://127.0.0.1:8080/api/health)에서 `"status":"ok"`와 `"environment":"dev"`를 반환합니다.
- API는 정상인데 예시 데이터가 안 보이면 `MGMT_ENV=dev docker compose logs schema`로 데모 DB 초기화가 끝났는지 확인하세요.
- 새 VMware에서 운영 화면을 실행하려면 팀에서 승인한 Compose와 이미지 버전을 사용하세요. 로그인 주소와 AWS 권한은 운영 문서에 정리돼 있습니다. [VMware 설치와 배포](https://github.com/Albatross-1/mgmt-docker/blob/main/TEAM-VMWARE.md) · [FastAPI 설정](https://github.com/Albatross-1/mgmt-fastapi/blob/main/README.md)

운영 홈에서는 등록된 계정의 AWS 리소스와 공개 요금표를 봅니다. **사용량 조회**를 누르면 이번 달 무료 한도와 Free Tier 크레딧 잔액을 갱신합니다. 운영 현황에서 VPC를 고른 뒤 구성도의 서버를 누르면 지표와 로그가 열립니다. [화면 요구사항과 API](prd.md) · [운영 현황 예시 화면](docs/screenshots/01-overview.png)
