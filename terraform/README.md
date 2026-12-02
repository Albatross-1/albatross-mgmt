# Albatross Terraform 스택

Albatross의 AWS 인프라를 만드는 Terraform 소스입니다.

| 폴더 | 용도 |
|---|---|
| [target-v2-amazon](target-v2-amazon/README.md) | `amazon/`을 확장한 새 구성 (DB 이중화, 모니터링, 자동 복구). 파일 설명, 실행 매뉴얼, 장애조치 보고서는 이 링크의 문서에 있습니다. |
| `amazon/` | Amazon Linux 2023용 스택. [입력 예시](amazon/terraform.tfvars.example) |
| `ubuntu/` | Ubuntu 24.04용 스택 |

`amazon/`과 `ubuntu/`를 관리 서버에 연결하는 방법은 [실습 스택 등록](../docs/operations/lifecycle.md)을 보세요.

`terraform.tfvars`, `certs/`, state 파일은 커밋하지 않습니다.

## target-v2-amazon 알림 규칙

Grafana가 [alert-rules.yml](target-v2-amazon/monitoring/grafana/alert-rules.yml)로 판단하고, 자동 조치는 `recovery.py`가 합니다.

| 알림 | 조건 | 자동 조치 |
|---|---|---|
| `InstanceStopped` | 중지 30초 | 시작 |
| `InstanceStatusCheckFailed` | 인스턴스 검사 실패 2분 | 재부팅 |
| `SystemStatusCheckFailed` | AWS 시스템 검사 실패 2분 | 없음 (확인 필요) |
| `InstanceTerminated` | 삭제됐고 같은 이름의 서버 없음 | 없음 (Terraform으로 재구성) |
| `RecoveryNotWorking` | 중지 15분 | 없음 (직접 확인) |
| `MonitoringTargetDown` | 모니터링 대상 무응답 1분 | 없음 |
| `EC2CollectFailed` | EC2 조회 실패 2분 | 없음 |

`MonitoringTargetDown`은 API·DB 서버에 Telegraf를 설치하기 전에도 울립니다. 경고 등급이며 자동 조치는 없습니다.

## 이전 구성의 고가용성 시험 결과 (2026-12-01 ~ 12-02, KST)

> **현재 구성의 결과가 아닙니다.** 내부 ALB, Fargate HAProxy, Alertmanager를 쓰던 이전 구성에서 측정했습니다. 현재 구성의 결과는 [장애조치 보고서](target-v2-amazon/README.md#6-장애조치-보고서)에 있습니다.

- 대상: albatross-amazon (ap-northeast-2), Terraform 구성 `terraform/target-v2-amazon`
- 목적: Terraform으로 만든 인프라가 장애 상황에서 동작하는지 확인
- 시험 조건: 서비스(etcd, PostgreSQL, Nginx)는 **시험용 임시 Ansible**로 배포했고 저장소에는 포함하지 않았습니다. API는 팀 FastAPI가 아닌 시험용 대역입니다.

### 결과
| 시험 | 가장 긴 연속 중단 | DB 유실 | 판정 |
|---|---|---|---|
| Web Nginx 중지 / 강제 종료 | Web 2.0초 / 1.7초 (간헐 실패 25 / 21회) | 0 | 전환 |
| Web EC2 중지 | Web 7.0초, API 10.3초 | 0 | 전환, 재시작 90초 |
| API 중지 / API EC2 / HAProxy 작업 1개 | 0초 (GET 요청만 측정) | 0 | 전환 |
| DB 계획 전환 | 14.3초 | 0 | 정상 |
| DB 프로세스 강제 종료 | 25.0초 | 0 | 승격 |
| DB Leader EC2 중지 (정상 종료 방식) | 15.1초 | 0 | 승격 |
| DB 대기 EC2 중지 | 0.3초 | 0 | 영향 거의 없음 |
| DB 네트워크 격리 (재시험) | 40.0초 | 0 | 승격, 기존 Leader 복제 재합류 |
| etcd 1대 중지 | 0.2초 | 0 | 재시험 필요 (대기 DB 비정상 상태에서 측정) |
| etcd 2대 중지 | 45.3초 | 0 | 재시험 필요 (같은 이유), 중단은 예상 동작 |
| monitoring EC2 중지 | 서비스 영향 없음 | 0 | 재시작 103초 |
| Web 2대 Nginx 중지 | 31.8초 | 0 | 예상된 중단 |
| AZ 서버 전체 중지 (재시험, AZ C) | Web 10.3초, API 7.0초, DB 17.0초 | 0 | 전환, 재시작 100초 |

격리 시험 보고서의 "90초 시점에 Leader 없음"은 시험 도구의 조회 실패입니다. 재시험에서 Leader는 db-a에서 db-c로 바뀌었습니다.

### 발견한 문제와 해결 (Ansible 담당자 참고)
- 증상: 첫 AZ A 시험에서 DB 중단 116.2초. db-c가 승격하지 않고 db-a 복귀를 기다렸습니다.
- 원인: 시험용 `patroni.yml.j2`의 pg_hba에 로컬 복제 접속 허용이 없었습니다. 격리 시험 뒤 db-c가 타임라인 4에 머물러 복제가 멈췄습니다 (Leader는 7).
- 해결: 아래 줄을 추가하고 Patroni 설정을 다시 적용했습니다.
  `- host replication replicator 127.0.0.1/32 scram-sha-256`
- 확인: db-c가 Sync Standby / streaming / 타임라인 7 / 지연 0. 대기 DB는 `streaming`이어야 정상으로 판정해야 합니다.
- 비교 주의: 첫 시험은 AZ A, 재시험은 AZ C입니다.

### 한계
- EC2 중지는 운영체제 정상 종료라서 갑작스러운 전원 장애와 다릅니다.
- Web·API의 POST 요청 무중단은 검증하지 않았습니다.
