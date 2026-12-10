# 실습 VPC의 장애·복구 시연

운영 현황에서 실습 VPC를 고른 뒤 구성도의 Web, FastAPI 또는 PostgreSQL EC2를 누릅니다. 서버 상세에서 **모의 서비스 중지** 또는 **모의 서버 중지**를 선택합니다. 확인창에서 대상의 이름, AZ, EC2 ID를 확인합니다. DB에서는 현재 Primary와 전환 대상 Standby가 함께 표시됩니다. 중지가 관측되면 **지금 복구**로 중지한 서비스를 시작하거나 EC2를 재기동할 수 있습니다.

## 실습 VPC 등록

Team V2의 실제 서비스와 PostgreSQL 복제를 먼저 가동합니다. Web과 FastAPI는 각 서비스가 서로 다른 AZ에서 응답해야 합니다. 관리 콘솔에는 스택의 공개 HTTPS ALB 확인 경로를 등록합니다.

| 시연 | 관측 경로 | SSM Command 문서 이름 |
| --- | --- | --- |
| Web | 공개 ALB의 기본 경로와 `/healthz` 응답 | [`Albatross-WebFailoverDemo`](../../deploy/failover-demo/ssm-document.json) |
| FastAPI | 공개 ALB의 `/api/*` 또는 Ubuntu V2의 내부 ALB와 HAProxy에서 실제 FastAPI의 응답 | [`Albatross-ApiFailoverDemo`](../../deploy/failover-demo/api-ssm-document.json). 내부 ALB는 지정한 Web에서 [`Albatross-ApiProxyObservation`](../../deploy/failover-demo/api-proxy-ssm-document.json)도 실행 |
| PostgreSQL | 내부 Writer NLB, Patroni, etcd 3개 투표 노드, 예시 FastAPI가 쓰는 Writer 연결 | [`Albatross-DatabaseFailoverDemoTls`](../../deploy/failover-demo/db-ssm-document.json). 예시 API에서 Writer를 확인하므로 FastAPI 문서도 등록 |

1. 실습 계정과 스택의 리전에 필요한 SSM 문서를 표의 이름과 Command 유형으로 등록합니다. API는 버전 `1`을 사용합니다. DB 문서의 이름은 TLS 방식에 맞춰 새로 지정했습니다. 대상 Linux EC2에는 문서의 환경변수 보간을 지원하는 SSM Agent 3.3.2746.0 이상이 필요합니다. 서비스 시연은 Web·FastAPI 1분, PostgreSQL 2분 뒤에 자동 시작을 먼저 예약합니다. [SSM 문서 스키마](https://docs.aws.amazon.com/systems-manager/latest/userguide/documents-schemas-features.html) · [SSM Agent 환경변수 지원](https://docs.aws.amazon.com/systems-manager/latest/userguide/parameter-troubleshooting.html)
2. EC2 시연을 쓰려면 [FIS 템플릿 예시](../../deploy/failover-demo/fis-template.example.json)로 EC2별 템플릿을 등록합니다. 예시의 EC2 ARN과 실험 역할 ARN을 실습용으로 바꿉니다. 역할은 해당 EC2의 중지·시작만 허용하고, 암호화된 EBS에 필요한 KMS 권한은 사용 중인 키에 맞춥니다. DB 두 대는 현재 Primary가 바뀔 수 있으므로 각각 템플릿을 사용합니다. [FIS EC2 동작](https://docs.aws.amazon.com/fis/latest/userguide/fis-actions-reference.html#ec2-stop-instances)
3. 관리 VM의 `deploy/ops/inventory/failover-demo.json`에 스택을 등록합니다. 별도 `MGMT_OPS_DIR`을 쓰는 VM은 그 경로의 `inventory`에 둡니다. 실습 VPC ID와 역할에 맞는 EC2 ID를 입력합니다. FIS 템플릿이 생략됐거나 `null`인 EC2는 서비스 시연만 할 수 있습니다. Web과 FastAPI EC2를 여러 대 등록하려면 `web`이나 `api`에 대상 배열을 씁니다. 기존 단일 대상과 이전 Web 등록의 `node_id`·`fis_template_id`도 처리합니다.

```json
{
  "lab-stack": {
    "vpc_id": "vpc-0123456789abcdef0",
    "web": [
      { "node_id": "i-0123456789abcdef0", "fis_template_id": "EXTWebA" },
      { "node_id": "i-0123456789abcdef6", "fis_template_id": "EXTWebC" }
    ],
    "api": { "node_id": "i-0123456789abcdef1", "fis_template_id": "EXTApi" },
    "db": {
      "members": { "i-0123456789abcdef2": "EXTDbA", "i-0123456789abcdef3": "EXTDbC" },
      "writer_probe_node_id": "i-0123456789abcdef4"
    }
  }
}
```

Ubuntu V2처럼 공개 ALB가 Web만 연결하는 스택에서는 `api.proxy_probe_node_id`에 공개 ALB의 정상 Web EC2 한 대를 등록합니다. API는 같은 VPC에서 발견한 내부 ALB의 고정 헬스 경로를 확인합니다. DB의 `writer_probe_node_id`에는 예시 FastAPI가 실행 중인 EC2를 등록합니다. 해당 호스트의 앱 전용 DB 계정이 임시 테이블을 만들고 쓸 수 있어야 합니다. DB 호스트에서 Patroni의 상태를 조회합니다. etcd의 사설 `2379` 포트에는 배포 때 만든 `/etc/albatross/db-ha`의 CA와 멤버 인증서로 연결합니다.

관리 API에 기존 EC2·ELB 조회 권한과 SSM의 `DescribeInstanceInformation`, `SendCommand`, `GetCommandInvocation`, `ListCommands`를 부여합니다. `SendCommand`는 역할별 문서와 실습 EC2로 한정합니다. 내부 ALB 확인을 위한 FastAPI 헬스 조회는 실습 API EC2와 등록된 확인용 Web에만 보냅니다. EC2 시연에는 해당 템플릿에 대한 `fis:GetExperimentTemplate`, `fis:StartExperiment`, `fis:TagResource`와 실행 기록을 읽는 `fis:GetExperiment`, `fis:ListExperiments`가 필요합니다. 조기 EC2 복구는 해당 EC2의 `ec2:StartInstances`를 사용합니다. [SSM 권한](https://docs.aws.amazon.com/systems-manager/latest/userguide/run-command.html) · [AWS FIS 권한](https://docs.aws.amazon.com/service-authorization/latest/reference/list_fis.html)

EC2의 이름은 화면에 표시합니다. 대상은 VPC와 인스턴스 ID, AWS `Role` 태그, 가용 영역으로 확인합니다. DB 시연을 승인하면 Patroni에서 현재 Primary와 Standby를 다시 확인합니다. EC2를 교체하면 실습 등록에 새 ID를 넣습니다.

## 조회와 저장

- `GET /api/stacks/{stack_id}/failover-demo?node_id=…`의 `workloads`는 선택한 EC2의 대상, 실행 가능 여부와 최근 기록을 반환합니다. `active_run`으로 이 VPC에서 진행 중인 시연을 확인합니다. 시작 요청은 같은 경로의 `POST`에 `Idempotency-Key`와 `workload`, `kind`, `vpc_id`, `node_id`를 보냅니다. DB 시연은 확인창의 `standby_id`도 보냅니다. `POST /api/stacks/{stack_id}/failover-demo/{run_id}/restore`는 중지가 확인된 대상의 조기 복구를 요청합니다.
- 관리 PostgreSQL의 `albatross_failover_demo_run`과 `albatross_failover_demo_event`에 시연과 관측 시각을 저장합니다. 같은 스택이나 VPC에서 한 시연만 실행하며, 같은 스택의 Terraform 변경과 서비스 시작·중지도 잠급니다.
- Web과 FastAPI는 대상 중지 뒤 해당 경로의 다른 AZ HTTP 응답과 원래 노드 응답을 확인합니다. DB는 새 Primary 승격, 예시 앱 계정의 Writer 임시 쓰기·롤백, 기존 노드가 새 Primary의 복제를 다시 받는 시점을 각각 기록합니다. EC2 재기동과 서비스 정상 응답 시각도 따로 저장합니다. [Patroni 상태 읽기](https://patroni.readthedocs.io/en/latest/rest_api.html#health-check-endpoints)
- **장애 타임라인**에서 스택의 최근 시연 50개 이벤트를 최신순으로 읽습니다. 시연에서 확인한 중지와 복구는 **모의 사고**로 표시합니다. 전체 인프라 삭제는 운영 현황의 정상 Terraform 실행 기록에 남습니다. `GET /api/stacks/{stack_id}/failover-demo/timeline`은 이전 VPC 기록도 읽습니다. `vpc_id`를 주면 지정한 VPC의 기록만 조회합니다.
