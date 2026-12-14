# Albatross 관리 화면

Albatross의 AWS·VMware 서버와 서비스 상태, 서버 지표, 장애 기록, CCE 점검 결과를 확인하는 화면입니다. 처음이라면 데모에서 예시 데이터로 화면을 둘러보세요.

## 준비물

- 데모 실행에는 Git, Docker와 Docker Compose가 필요합니다. Windows에서는 Docker에 연결된 WSL 터미널에서 Compose 명령을 실행할 수 있습니다.
- 화면 코드를 수정하는 경우에는 Node.js 24와 npm도 설치하세요.

## 데모 실행

1. [통합 저장소](../README.md)를 clone합니다.
2. 저장소 루트에서 아래 명령을 실행합니다.

   ```sh
   cd deploy
   MGMT_OPS_DIR=./ops/demo sh init.sh
   docker build --build-arg MGMT_ENV=dev -t albatross-local/albatross-mgmt-web:demo ../web
   MGMT_ENV=dev MGMT_OPS_DIR=./ops/demo MGMT_API_APP=app.main:app MGMT_FE_IMAGE=albatross-local/albatross-mgmt-web:demo docker compose -p albatross-mgmt-demo up -d --wait postgres schema api gateway
   ```

3. 브라우저에서 [데모 화면](http://127.0.0.1:8080)을 엽니다. **운영 현황**에서 예시 구성도를 확인하고 **CCE 점검**이나 **보고서**에서 데모를 이어갈 수 있습니다.

## 화면 코드 수정

기능별 화면과 전용 코드는 `src/features/`에 있습니다. 운영 현황은 `overview/`, 지표와 Loki 로그는 `monitoring/`에서 수정합니다. 여러 화면이 함께 쓰는 대화상자와 상태 표시는 `src/components/`, 관리 API 요청과 오류 처리는 `src/api/client.ts`에 모았습니다.

데모를 켜 둔 상태에서 별도 터미널을 열고 `web/`에서 아래 명령을 실행합니다. 개발 화면은 Compose의 데모 API를 사용합니다.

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

- 데모 주소가 열리지 않으면 `deploy/`에서 `docker compose -p albatross-mgmt-demo ps --all`로 실행 상태를 봅니다. API는 [상태 확인 주소](http://127.0.0.1:8080/api/health)에서 `"status":"ok"`와 `"environment":"dev"`를 반환합니다.
- API는 정상인데 예시 데이터가 안 보이면 `docker compose -p albatross-mgmt-demo logs schema`로 데모 DB 초기화가 끝났는지 확인하세요.
- 새 VMware에서 운영 화면을 실행하려면 [팀 설치 가이드](../docs/operations/team-install.md)와 [FastAPI 설정](../api/README.md)을 참고합니다.

운영 홈에서는 등록된 계정의 AWS 리소스와 공개 요금표를 봅니다. **사용량 조회**를 누르면 이번 달 무료 한도와 Free Tier 크레딧 잔액을 갱신합니다. 운영 현황의 **VPC 추가**에서 새 VPC를 등록하거나 기존 VPC를 연결합니다. VPC 카드의 연필을 누르면 이름을 바꾸거나 관측 전용 VPC에 호환 Terraform 구성을 연결할 수 있습니다. 카드가 필요 없으면 **목록에서 숨기기**를 누르세요. **숨긴 VPC**에서 다시 표시할 수 있습니다. VPC를 고른 뒤 구성도의 서버를 누르면 지표와 로그가 열립니다. 모니터링 서버의 로고는 응답을 확인한 서비스를 나타냅니다.

구성도에서 Web·FastAPI·PostgreSQL 서버를 고르세요. 오른쪽 **모의 장애**에서 **모의 서비스 중지** 또는 **모의 서버 중지**를 누르면 확인창이 열립니다. 조회 중에도 확인창을 열 수 있습니다. 선택한 서버와 작업의 복구 조건을 확인하면 **자동 복구 준비 완료**가 표시됩니다. DB를 선택하면 Writer가 확인한 서버에 **리더** 표시가 붙습니다. 리더가 바뀌면 대상을 다시 확인하세요. **시연 시작**을 누르면 표시된 한 대에서 서비스나 EC2가 실제로 멈춥니다. 관리 콘솔에서 재기동을 예약하지 않습니다. 준비가 안 된 작업은 사유를 확인하고 **다시 확인**을 누르세요. 시연 결과 옆의 **상세**를 펼치면 중지부터 복구까지 확인된 기록을 시간순으로 볼 수 있습니다. **다른 AZ 응답 미확인**은 다른 AZ가 요청을 처리했는지 확인하지 못했다는 뜻입니다. **장애 타임라인**에서는 모의 사고와 일반 장애 기록을 최신순으로 확인합니다. [시연 설정](../docs/operations/failover-demo.md) [화면 요구사항과 API](../docs/development/web-requirements.md) · [운영 현황 예시 화면](docs/screenshots/01-overview.png)

**EC2 상태**와 **서비스 상태**는 각각 확인하세요. 초록 체크는 정상, 주황은 중지·삭제 진행 중, 빨강은 중지·삭제 완료 또는 응답 실패, 파랑은 시작·준비 중, 회색은 상태 미확인입니다. 아이콘에 마우스를 올리면 상태가 나옵니다.

Web이나 FastAPI 서버를 선택하면 상세에서 최근 5분간의 성공 건수와 전체 건수를 볼 수 있습니다. Web은 웹 페이지 조회, FastAPI는 로그인·회원 가입과 Items 요청을 셉니다. 헬스체크와 정적 파일은 집계에서 뺍니다. 서버를 선택하면 **Loki 로그**에 원문이 나옵니다. 긴 줄은 가로로 스크롤하세요. 실패한 헬스체크는 항상 표시됩니다. 정상 응답까지 보려면 **헬스체크 포함**을 켜세요.

운영 현황의 **Terraform 파일**에서 구성을 선택한 뒤 `.tf` 또는 `.tf.json`을 추가하거나 수정해 저장합니다. **인프라 구성**에서 같은 구성을 선택해 저장한 파일로 운영 Plan을 확인하고 적용을 승인합니다. **인프라 삭제**를 확정하면 선택한 스택의 삭제를 요청합니다. 관리 API가 DB 백업 보존을 지원하면 확인창에서 등록된 S3와 객체 버전을 보존한다고 안내합니다. 삭제가 끝나면 기존 백업 연결은 구성도에서 사라집니다. Terraform과 Ansible의 실행 출력은 **인프라 콘솔 로그**에서 확인합니다.

계획에 Telegram 설정 저장 안내가 보이면 승인 전에 AWS 계정과 리전을 확인하세요. [같은 SSM 경로를 쓰는 스택](../docs/operations/team-install.md#telegram-알림-설정)은 이 설정을 공유합니다.

Terraform 실행이 끝나면 AWS 리소스를 확인합니다. 확인이 지연되거나 조회에 실패하면 상단에 해당 상태가 표시됩니다. **새로고침**으로 현재 구성과 실행 상태를 다시 확인할 수 있습니다.

운영 현황은 EC2와 서비스 상태를 5초마다 갱신합니다. 서버를 선택하면 해당 서버의 지표와 Loki 로그도 5초마다 불러옵니다. 다른 메뉴로 이동하거나 브라우저 탭을 숨기면 운영 현황 조회를 멈춥니다.

예시 서비스는 평소 30초마다 최근 실행 한 건을 확인합니다. **이전 실행**을 펼치면 최대 19건을 더 볼 수 있습니다. 가동·중지 중에는 1초마다 진행 상황을 확인하고, 완료되면 같은 VPC의 서비스 상태를 다시 읽습니다. 다른 팀원이 시작한 작업을 바로 보려면 **새로고침**을 누르세요. [운영 현황 성능 측정](../docs/development/console-benchmark.md)

인프라 구성·삭제, 예시 서비스 가동·중지, CCE 점검의 접수와 결과는 화면 오른쪽 위에 잠시 나타납니다. 여러 서버를 점검할 때는 같은 알림에서 진행률을 볼 수 있습니다. 실패 알림에서 **실행 상세 보기**를 누르면 실행 기록이 열립니다. 알림이 사라진 뒤에도 운영 현황과 CCE 점검 화면에서 기록을 확인할 수 있습니다. 알림음을 끄려면 오른쪽 위 **Account → Notification sounds**를 누르세요.

## 서비스 장애 복구

운영 현황에서 Web 또는 API 서버를 선택하면 **장애 복구**에 자동 재시작 설정과 최근 작업이 표시됩니다. 계획한 중지라면 먼저 **점검 시작**을 누르세요. 점검 중에도 수동으로 복구할 수 있습니다.

**장애 타임라인**에서 VPC별 통계를 확인하고 최근 작업을 선택해 HTML이나 Excel 보고서를 받으세요. [감지 조건과 시간 계산](../docs/operations/service-recovery.md)

## 예시 앱 배포

운영 현황의 예시 서비스에서 Web과 FastAPI 자동 배포를 따로 켭니다. `AppDeliveryPanel`은 기존 Ansible 조회 응답의 배포 기록을 사용합니다. 최초 조회는 알림을 띄우지 않고, 진행 중인 작업과 결과가 바뀔 때만 알립니다. [운영 절차](../deploy/README.md#예시-서비스-자동-배포)
