# 관리 DB 설계

## 데이터 흐름

```mermaid
flowchart LR
    subgraph Prod["운영 MGMT"]
        UI["mgmt-fe · prod"]
        API["mgmt-fastapi · 관리 API"]
        Worker["CCE worker · Ansible 실행"]
        AuditDB[("PostgreSQL · albatross")]
        Registry["Terraform·VMware 등록 인벤토리"]
        Monitoring["Prometheus · 실측 시계열"]
        UI <-->|"조회·작업 등록"| API
        API <-->|"점검 큐·현재 판정"| AuditDB
        Worker <-->|"큐 선점·실행 결과 저장"| AuditDB
        Registry --> API
        Registry --> Worker
        Monitoring --> API
    end
    subgraph Demo["데모"]
        Seed["11_demo_seed.sql"]
        DemoDB[("PostgreSQL · albatross_demo")]
        Export["export_demo.py"]
        Files["environment.json · metrics.json"]
        Dev["mgmt-fe · dev"]
        Seed --> DemoDB --> Export --> Files --> Dev
    end
```

`example-be`가 사용하는 업무용 PostgreSQL은 [mgmt-ansible](https://github.com/Albatross-1/mgmt-ansible)의 배포·백업·복구 흐름에서 운영합니다. 이 저장소의 관리 DB는 CCE 큐와 현재 보고서를 관리합니다.

## 물리 ERD

```mermaid
erDiagram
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
    }
    FIXTURE_DOCUMENT {
        text fixture_key PK "environment 또는 metrics"
        jsonb payload "데모 JSON 문서"
    }
```

| 물리 테이블 | 사용 위치 | 관계 |
| --- | --- | --- |
| `public.albatross_audit_run` | 운영 관리 DB `albatross` | 등록 대상과 `node_id` 및 `enrollment_hash`로 매칭 |
| `albatross_demo.fixture_document` | 데모 DB `albatross_demo` | `fixture_key`로 각 JSON 문서 조회 |

등록 대상은 외부 인벤토리에서 읽습니다. 검증한 호스트 키는 별도 등록 설정에서 관리하고, `enrollment_hash`는 `NodeSettings`의 지문을 저장합니다. 테이블 사이에 외래 키가 필요 없는 구조입니다.

## 현재 점검 결과

- `id`는 점검 실행 UUID입니다. EC2를 교체하면 새 인스턴스 ID를 사용하므로 이름과 사설 IP가 같아도 앞 인스턴스의 판정이 연결되지 않습니다.
- `albatross_audit_one_pending`은 `queued`·`running`인 행을 노드당 하나로 제한합니다. `albatross_audit_one_current`는 `succeeded` 행을 노드당 하나로 제한합니다. 진행 중 작업과 유효한 현재 결과는 함께 존재할 수 있습니다.
- `report`에는 `platform`, `services`, `address`, `audit_scope`와 `findings[]`가 저장됩니다. `findings[]`에는 코드, 범위, 판정 `pass`·`fail`·`unknown`, 증적, 가이드, 실제 점검 시각 `checked_at`이 포함됩니다.
- 같은 등록과 스크립트 버전으로 범위를 재점검하면 해당 범위의 판정만 갱신하고 다른 범위의 기존 점검 시각을 보존합니다. 재점검이 완료되면 이전 완료 결과는 같은 트랜잭션에서 교체됩니다. 실패한 실행 정보는 `error`에 기록됩니다.

[운영 초기화와 저장 구현](https://github.com/Albatross-1/mgmt-fastapi/blob/9b36b0756435b6bb25d868aae2b504bf4c9cc821/app/audit_store.py) · [관측·결과 데이터 모델](https://github.com/Albatross-1/mgmt-fastapi/blob/9b36b0756435b6bb25d868aae2b504bf4c9cc821/app/audit_models.py)

## 데모 기준 데이터

| fixture_key | `payload`의 구조 |
| --- | --- |
| `environment` | AWS·VMware 구성, VPN, 노드·실행 서비스, CCE 대상·가이드·예시 리비전, 비용 데이터 |
| `metrics` | 데모 노드 ID를 키로 쓰는 메트릭 스냅샷 객체 |

두 문서의 노드 ID를 내보낼 때 대조합니다. JSONB는 기존 관리 화면의 데모 데이터 계약을 유지합니다. [데모 데이터 원본](https://github.com/Albatross-1/mgmt-fe/tree/e9d883117e148627d2b32ce08cc6a706638fc19a/fixtures) · [프런트 데이터 로더](https://github.com/Albatross-1/mgmt-fe/blob/e9d883117e148627d2b32ce08cc6a706638fc19a/src/demoData.ts)
