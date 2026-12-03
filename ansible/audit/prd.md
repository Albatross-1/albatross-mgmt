# Albatross 서비스 배포와 CCE 실행 PRD

## 목적

Terraform에서 생성한 인벤토리로 AWS와 VMware 노드를 설정한다. 예시 Web·API·PostgreSQL의 배포와 지표 수집, CCE 점검 및 조치, 백업과 복원을 실행하고 MGMT에 결과 근거를 반환한다.

## 배포와 관측

| 대상 | 요구사항 | 완료 기준 |
| --- | --- | --- |
| 인벤토리 | `deployment_inventory`와 등록된 SSH 호스트 키를 사용한다. 배포 그룹, 접근 주소, SSH 계정과 키가 실제 인스턴스 ID에 연결돼야 한다. | 등록한 대상에 VPN 경로로 접속하고 실제 OS와 해당 그룹을 확인한다. |
| Web | 두 AZ의 프라이빗 Web EC2에 Nginx와 `example-fe/dist`를 배포한다. | 각 노드에서 `/healthz`와 React 파일을 제공하고 ALB 경로와 SPA 새로고침이 동작한다. |
| API | `example-be` 소스와 잠금 파일을 배포하고 FastAPI를 systemd로 시작한다. 앱 DB 마이그레이션과 계정 준비 후 두 AZ의 API를 연결한다. | `db-readiness`가 앱 DB 조회를 통과하고 응답의 노드 식별값이 인벤토리와 매칭된다. |
| PostgreSQL | 프라이빗 운영 DB의 앱 계정과 DB를 준비한다. 복구 EC2는 대기 상태에서 관측하고 복원 시 PostgreSQL을 준비한다. | API에서 사설 DB 이름으로 접속하고 샘플 데이터 쓰기와 읽기를 확인한다. |
| Telegraf | AWS와 VMware에 서비스에 맞는 Telegraf 검사를 배포한다. HTTP, PostgreSQL과 systemd의 관측 근거를 설정한다. | Prometheus가 관리 IP의 TCP 9273을 읽고 서비스 결과와 수집기 연결 결과를 구별한다. |

첫 배포는 호스트 준비, 관측 설정, DB, API, Web 순서로 실행한다. Terraform 인벤토리에 `albatross_priority_proxy`가 있는 AZ-A 노드에는 Web·API 이후에 별도 systemd 서비스로 HAProxy를 설치한다. ALB용 헬스체크는 로컬 원본을 확인하고 일반 요청은 같은 역할의 AZ-C 원본을 예비 대상으로 사용한다. 백업 설정이 있는 환경에서는 초기 백업을 만든다. 빌드 결과, API 소스, 대상 아키텍처의 Linux 바이너리와 환경 변수는 [배포 안내](README.md#첫-배포)를 따르며, 기본 소스 경로는 플레이북 위치 기준의 형제 저장소를 사용한다.

전체 배포와 개별 배포는 각각 `example_db`, `example_api`, `example_web` 역할을 공유한다. DB 복구 시에도 기존 PostgreSQL 준비 플레이북을 통해 `example_db` 역할을 실행한다.

## 배포·DB 복구 진행 상태

- `deploy.yml`은 사전 확인, 호스트 준비, Telegraf, OpenSCAP, PostgreSQL, FastAPI, Nginx, 초기 백업을 기록한다. `recover-db.yml`은 복구 대상의 호스트 준비, PostgreSQL 준비, 백업 복원과 앱 계정 조회를 기록한다.
- MGMT는 실행 ID, VPC ID, 인벤토리 세트, 사고 ID(자동 복구 시), 단계, 상태, 순서, 시각과 확인 근거를 기록한다. 단계 완료는 해당 검증 태스크가 실제로 통과했을 때 기록한다. 조건부 단계는 검증 대상이 없으면 건너뜀으로 표시한다.
- 실행별 스냅샷을 MGMT 공유 디렉터리에 원자적으로 갱신하고, 관리 화면은 관리 API를 통해 5초마다 조회한다. Ansible 결과는 서비스 배포와 복원 여부를 보여주며, 장애 복구 완료는 DNS 전환 후 FastAPI의 복구 DB 조회로 확인한다.
- 완료 기준은 새로고침 후 같은 실행의 단계와 확인 시각이 보이고, Rocky와 Ubuntu의 실행을 구분하며, 호스트 연결 실패나 검증 실패가 완료로 표시되지 않는 것이다.

## CCE 점검과 조치

- 프로젝트의 평가 범위는 Unix, Web의 Nginx, DBMS의 PostgreSQL이다. 등록한 Ubuntu 24.04, Rocky Linux 9, Amazon Linux 2023의 OS 정보 및 서비스 유닛을 확인해 해당 노드의 자동 범위를 선택한다.
- `audit.yml`은 승인된 Git 커밋에서 해당 항목의 스크립트를 준비해 노드로 보내고 읽기 전용 설정 근거를 모은다. OS·서비스 확인, 전송, 실행, 수집의 실제 단계와 항목 코드를 MGMT에 반환한다.
- 팀이 `CCE-UNIX`, `CCE-WEB`, `CCE-DBMS`에서 작성하는 규칙은 검토한 커밋에서 `files/checks/unix/`, `files/checks/web/`, `files/checks/db/`에 항목 코드로 연결한다. `kisa_controls.json`에 실행 가능한 항목을 등록한다.
- 결과는 KISA 코드 및 중요도, 판정 근거, 조회 시각, 조치 가이드를 포함한다. 스크립트는 표준 출력에 UTF-8 JSON 한 건과 `pass`, `fail` 또는 `not_applicable`을 쓰며 실행 오류와 수동 확인은 보고서에 별도로 표시한다.
- 지원하는 조치는 변경 계획 확인 후 실행한다. 표준 설정의 `WEB-16`은 승인한 설정 지문을 확인한 뒤 검증·reload하고 응답을 재점검한다. 승인한 OS·서비스 항목은 해당 설정의 조치 방법과 같은 범위 재점검을 제공한다.
- OpenSCAP은 등록한 배포판에 맞는 데이터스트림과 프로파일을 적용한다. KISA 항목 코드와 SCAP 규칙의 실제 식별값을 보고서에서 확인할 수 있어야 한다.

## 백업·복원과 완료 기준

1. `backup-db.yml`로 운영 DB를 덤프해 S3에 저장한다. 같은 프로젝트·운영 DB에서 만든 백업의 시각, 크기, 체크섬과 완료 확인서를 확인한다.
2. 지정된 복구 EC2에서 백업을 검증하고 복원한다. 앱 계정으로 읽기가 성공한 뒤 복구 확인서를 남겨 MGMT의 DNS 전환 작업에 넘긴다.
3. 실습에서 Nginx 점검, `WEB-16` 계획·조치·재점검을 수행한다. 변경 후 현재 보고서에 근거가 표시되고 같은 상태에서 다시 실행할 때 불필요한 변경이 반복되지 않는지 확인한다.
4. 대상 OS별로 해당 범위가 선택되는지, 미지원 구성과 실행 실패가 양호 판정으로 집계되지 않는지 확인한다. 판정과 조치 근거를 점검 결과 및 시연 기록으로 남긴다.

실행 명령과 적용 항목은 [README](README.md), 기준 데이터는 [kisa_controls.json](files/kisa_controls.json)에 있다.
