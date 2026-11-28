# 관리 DB 설계

## 데이터 흐름

```mermaid
flowchart LR
    subgraph Prod["운영 MGMT"]
        UI["mgmt-fe · prod"]
        API["mgmt-fastapi · 관리 API"]
        Worker["CCE worker · Ansible 실행"]
        Recovery["DB 복구 감시 · Ansible · Route 53"]
        AuditDB[("PostgreSQL · albatross")]
        Registry["Terraform·VMware 등록 인벤토리"]
        Monitoring["Prometheus · 실측 시계열"]
        UI <-->|"조회·작업 등록"| API
        API <-->|"점검 큐·현재 판정·사고 기록"| AuditDB
        Recovery -->|"감지·복원·DNS 이벤트"| AuditDB
        Worker <-->|"큐 선점·실행 결과 저장"| AuditDB
        Registry --> API
        Registry --> Worker
        Monitoring --> API
    end
    subgraph Demo["데모"]
        Seed["schema · 데모 SQL 시드"]
        DemoDB[("PostgreSQL · demo-database")]
        DemoAPI["mgmt-fastapi · /api/demo · /api/incidents"]
        Dev["mgmt-fe · dev"]
        Seed --> DemoDB
        Dev <-->|"환경·노드 지표·복구 사고 요청"| DemoAPI
        DemoAPI -->|"시드 데이터 조회"| DemoDB
    end
```

`example-be`가 사용하는 업무용 PostgreSQL은 [mgmt-ansible](https://github.com/Albatross-1/mgmt-ansible)의 배포·백업·복구 흐름에서 운영합니다. 관리 API는 복구 EC2의 앱 조회가 성공하면 사고의 마지막 이벤트를 저장합니다.

## 물리 ERD

```mermaid
erDiagram
    ALBATROSS_INCIDENT ||--o{ ALBATROSS_INCIDENT_EVENT : records
    ALBATROSS_AUDIT_RUN ||--o| ALBATROSS_WEB16_PLAN : reviews
    ALBATROSS_INCIDENT {
        uuid id PK
        text environment "dev 또는 prod"
        text region
        text project
        text vpc_id
        text primary_id
        text target_id "복구 EC2 ID"
        timestamptz outage_at
        timestamptz detected_at
        integer target_rto_seconds
        integer target_rpo_seconds
        text backup_id
        timestamptz backup_created_at
        text phase
        timestamptz dns_ready_at
        timestamptz recovered_at
    }
    ALBATROSS_INCIDENT_EVENT {
        bigint id PK
        uuid incident_id FK
        text kind
        timestamptz occurred_at
        text source
        text subject
        text evidence
    }
    INCIDENT_CCE {
        text node_id PK "dev 복구 노드 ID"
        timestamptz checked_at
        integer passed
        integer failed
        integer unknown
    }
    ALBATROSS_AUDIT_RUN {
        uuid id PK
        text node_id "EC2 인스턴스 ID 또는 VMware 등록 ID"
        text node_name "작업 생성 당시 표시 이름"
        text enrollment_hash "등록 설정의 지문"
        text revision "점검 스크립트 Git 커밋"
        text audit_scope "auto linux nginx fastapi postgresql"
        text kind "scan 또는 repair"
        text state "queued running succeeded failed"
        timestamptz requested_at
        timestamptz started_at
        timestamptz finished_at
        jsonb report "현재 점검 관측"
        text error "실행 실패 사유"
        uuid web16_plan_id "조치 요청에 사용한 계획 ID"
        jsonb progress "현재 단계 및 적용한 범위·항목"
    }
    ALBATROSS_WEB16_PLAN {
        uuid id PK
        uuid source_id FK,UK "현재 점검 ID"
        text state "queued running ready failed used"
        timestamptz requested_at
        timestamptz started_at
        jsonb change "변경 대상, 관측 근거, 설정 지문"
        text error
    }
    FIXTURE_DOCUMENT {
        text fixture_key PK "environment 또는 metrics"
        jsonb payload "데모 JSON 문서"
    }
```

| 물리 테이블 | 사용 위치 | 관계 |
| --- | --- | --- |
| `public.albatross_audit_run` | 운영 관리 DB `albatross` | 등록 대상과 `node_id` 및 `enrollment_hash`로 매칭 |
| `public.albatross_web16_plan` | 운영 관리 DB `albatross` | 현재 취약 결과의 `source_id`에 연결된 한 건의 변경 계획 |
| `public.albatross_incident` | 관리 PostgreSQL | prod 사고는 리전·프로젝트 범위에서 조회 |
| `public.albatross_incident_event` | 관리 PostgreSQL | `incident_id`에 연결된 이벤트 |
| `albatross_demo.incident_cce` | 데모 DB | 사고의 `target_id`에 연결된 최신 CCE 시드 |
| `albatross_demo.fixture_document` | dev 전용 PostgreSQL 볼륨 `demo-database` | `fixture_key`로 문서 조회 및 노드별 지표 선택 |

등록 대상은 외부 인벤토리에서 읽습니다. 검증한 호스트 키는 등록 설정에서 관리하고, `enrollment_hash`는 `NodeSettings`의 지문을 저장합니다. 사고 보고서는 `target_id`와 현재 등록의 지문으로 CCE 결과를 조회합니다.

## 현재 점검 결과

- `id`는 점검 실행 UUID입니다. EC2를 교체하면 새 인스턴스 ID를 사용하므로 이름과 사설 IP가 같아도 앞 인스턴스의 판정이 연결되지 않습니다.
- `albatross_audit_one_pending`은 `queued`·`running`인 행을 노드당 하나로 제한합니다. `albatross_audit_one_current`는 `succeeded` 행을 노드당 하나로 제한합니다. 진행 중 작업과 유효한 현재 결과는 함께 존재할 수 있습니다.
- `report`에는 `platform`, `services`, `address`, `audit_scope`와 `findings[]`가 저장됩니다. `findings[]`에는 코드, 범위, 판정 `pass`·`fail`·`unknown`, 판정 방식 `assessment`, 증적, 가이드, 실제 점검 시각 `checked_at`이 포함됩니다.
- 같은 등록과 스크립트 버전으로 범위를 재점검하면 해당 범위의 판정만 갱신하고 다른 범위의 기존 점검 시각을 보존합니다. 재점검이 완료되면 이전 완료 결과는 같은 트랜잭션에서 교체됩니다. 실패한 실행 정보는 `error`에 기록됩니다.
- WEB-16 변경 계획은 원본 현재 점검 결과에 연결합니다. 적용을 등록하면 계획이 사용 처리되고, 재점검 결과가 저장되면 원본 결과와 계획이 함께 정리됩니다.

[운영 초기화와 저장 구현](https://github.com/Albatross-1/mgmt-fastapi/blob/9b36b0756435b6bb25d868aae2b504bf4c9cc821/app/audit_store.py) · [관측·결과 데이터 모델](https://github.com/Albatross-1/mgmt-fastapi/blob/9b36b0756435b6bb25d868aae2b504bf4c9cc821/app/audit_models.py)

## 데모 기준 데이터

| fixture_key | `payload`의 구조 |
| --- | --- |
| `environment` | AWS·VMware 구성, VPN, 노드·실행 서비스, CCE 대상·가이드·예시 리비전, WEB-16 시연, 비용 데이터 |
| `metrics` | 데모 노드 ID를 키로 쓰는 메트릭 스냅샷 객체 |

FastAPI는 환경 문서와 선택한 노드의 지표를 요청마다 조회합니다. Compose에서 시드를 재실행하면 기존 문서를 보존합니다. [데모 시드 SQL](../sql/11_demo_seed.sql) · [프런트 데이터 로더](https://github.com/Albatross-1/mgmt-fe/blob/main/src/demoData.ts)
