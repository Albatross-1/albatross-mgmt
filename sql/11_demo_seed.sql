-- Synthetic dev data from the mgmt-fe fixtures at e9d883117e148627d2b32ce08cc6a706638fc19a.
-- Reapplying the seed preserves a demo fixture edited in PostgreSQL.
BEGIN;

INSERT INTO albatross_demo.fixture_document (fixture_key, payload) VALUES
    ('environment', $environment$
{
  "cloud": {
    "name": "AWS 서울",
    "region": "ap-northeast-2",
    "cidr": "10.0.0.0/16",
    "zones": [
      {
        "id": "A",
        "name": "ap-northeast-2a"
      },
      {
        "id": "C",
        "name": "ap-northeast-2c"
      }
    ],
    "ingress": {
      "name": "Public ALB",
      "protocol": "HTTPS 443",
      "routes": [
        {
          "path": "/",
          "service": "Nginx",
          "layer": "web"
        },
        {
          "path": "/api/*",
          "service": "FastAPI",
          "layer": "api"
        }
      ]
    },
    "databaseRoute": {
      "service": "FastAPI",
      "endpoint": "db.cce.internal:5432",
      "primaryNodeId": "db-01",
      "restoreNodeId": "db-restore-01"
    }
  },
  "local": {
    "id": "VMware",
    "name": "로컬 VMware",
    "network": "VMnet"
  },
  "vpn": {
    "name": "AWS Client VPN",
    "detail": "SSH · 지표 수집"
  },
  "initialNodeId": "api-01",
  "nodes": [
    {
      "id": "web-01",
      "location": "A",
      "layer": "web",
      "network": "프라이빗 앱",
      "os": "ubuntu",
      "services": [
        {
          "name": "Nginx",
          "evidence": "nginx.service · TCP 80",
          "scope": "nginx"
        }
      ],
      "scan": true,
      "drill": true
    },
    {
      "id": "web-03",
      "location": "C",
      "layer": "web",
      "network": "프라이빗 앱",
      "os": "ubuntu",
      "services": [
        {
          "name": "Nginx",
          "evidence": "nginx.service · TCP 80",
          "scope": "nginx"
        }
      ],
      "scan": true,
      "drill": true
    },
    {
      "id": "api-01",
      "location": "A",
      "layer": "api",
      "network": "프라이빗 앱",
      "os": "ubuntu",
      "services": [
        {
          "name": "FastAPI",
          "evidence": "fastapi.service · Uvicorn · TCP 8000",
          "scope": "fastapi"
        }
      ],
      "scan": true,
      "drill": true
    },
    {
      "id": "api-03",
      "location": "C",
      "layer": "api",
      "network": "프라이빗 앱",
      "os": "ubuntu",
      "services": [
        {
          "name": "FastAPI",
          "evidence": "fastapi.service · Uvicorn · TCP 8000",
          "scope": "fastapi"
        }
      ],
      "scan": true,
      "drill": true
    },
    {
      "id": "db-01",
      "location": "A",
      "layer": "db",
      "network": "프라이빗 DB",
      "os": "rocky",
      "services": [
        {
          "name": "PostgreSQL",
          "evidence": "postgresql.service · TCP 5432",
          "scope": "postgresql"
        }
      ],
      "scan": true,
      "drill": true
    },
    {
      "id": "db-restore-01",
      "location": "C",
      "layer": "db",
      "network": "프라이빗 복구",
      "os": "rocky",
      "services": [
        {
          "name": "PostgreSQL",
          "evidence": "postgresql.service · TCP 5432",
          "scope": "postgresql"
        }
      ],
      "scan": false,
      "standby": true
    },
    {
      "id": "mgmt-01",
      "location": "VMware",
      "layer": "management",
      "network": "관리 네트워크",
      "os": "rocky",
      "scan": false,
      "serviceLabel": "Docker Compose",
      "services": [
        {
          "name": "Nginx",
          "evidence": "Docker Compose · 관리 UI"
        },
        {
          "name": "FastAPI",
          "evidence": "Docker Compose · 관리 API"
        },
        {
          "name": "PostgreSQL",
          "evidence": "Docker Compose · 보고서 DB"
        },
        {
          "name": "Prometheus",
          "evidence": "Docker Compose · 지표 수집"
        },
        {
          "name": "Grafana",
          "evidence": "Docker Compose · 대시보드 및 알림"
        },
        {
          "name": "Ansible",
          "evidence": "Docker Compose · 작업 실행"
        }
      ]
    },
    {
      "id": "lab-01",
      "location": "VMware",
      "layer": "lab",
      "network": "실습 네트워크",
      "os": "rocky",
      "services": [
        {
          "name": "FastAPI",
          "evidence": "fastapi.service · Uvicorn · TCP 8000",
          "scope": "fastapi"
        },
        {
          "name": "PostgreSQL",
          "evidence": "postgresql.service · TCP 5432",
          "scope": "postgresql"
        }
      ],
      "scan": true,
      "drill": true
    }
  ],
  "audit": {
    "repository": "Albatross-1/mgmt-ansible",
    "revisions": [
      {
        "version": "v1.2.0",
        "commit": "05a4d1f"
      },
      {
        "version": "v1.1.0",
        "commit": "8d2bc95"
      }
    ],
    "initialTargetIds": [
      "api-01",
      "db-01",
      "lab-01"
    ],
    "remediationNodeId": "lab-01",
    "guides": {
      "ssh": {
        "code": "U-01",
        "label": "root 계정 원격 접속 제한",
        "guide": {
          "edition": 2026,
          "page": 12,
          "severity": "상",
          "category": "계정 관리",
          "check": "원격 관리 수단과 SSH의 실제 PermitRootLogin 값을 확인합니다. Match 분기와 Telnet 사용 여부도 검토합니다.",
          "remediation": "별도 관리자 계정으로 SSH 키 접속과 sudo를 확인한 뒤 root 직접 접속을 금지합니다. SSH 설정 검증 후 reload하고 기존 관리 접속을 확인합니다.",
          "method": "manual"
        }
      },
      "auditd": {
        "code": "linux.auditd.service",
        "label": "감사 서비스 활성화",
        "guide": {
          "category": "프로젝트 기준",
          "check": "auditd의 설치, 부팅 활성화, 현재 가동 여부를 확인합니다.",
          "remediation": "대상 OS에서 audit 패키지를 설치하고 auditd를 활성화합니다. 감사 규칙·보존 설정과 로그 생성은 기관 정책에 따라 별도 확인합니다.",
          "method": "automatic"
        }
      },
      "tokens": {
        "code": "WEB-16",
        "label": "웹 서비스 헤더 정보 노출 제한",
        "guide": {
          "edition": 2026,
          "page": 316,
          "severity": "중",
          "category": "서비스 관리",
          "check": "유효 설정의 server_tokens와 로컬 정상 HTTP 응답에서 Nginx 버전 노출을 확인합니다. 외부 경계 헤더는 별도 확인합니다.",
          "remediation": "server_tokens off로 버전 노출을 줄입니다. 외부 ALB·프록시와 애플리케이션 응답의 제품·버전 헤더도 검토합니다.",
          "method": "automatic"
        }
      },
      "reload": {
        "code": "fastapi.service.reload",
        "label": "서비스 실행 인자에서 자동 재로드 비활성화",
        "guide": {
          "category": "프로젝트 기준",
          "check": "현재 fastapi.service의 직접 실행 명령에서 Uvicorn 자동 재로드 인자를 확인합니다.",
          "remediation": "운영 systemd 유닛의 ExecStart에서 --reload 인자를 제거하고 배포 설정에도 반영합니다. daemon-reload 및 재기동 후 API 헬스체크를 확인합니다.",
          "method": "automatic"
        }
      },
      "auth": {
        "code": "D-08",
        "label": "안전한 암호화 알고리즘 사용",
        "guide": {
          "edition": 2026,
          "page": 621,
          "severity": "상",
          "category": "계정 관리",
          "check": "로컬 기본 클러스터의 password_encryption과 저장된 비밀번호 알고리즘 분류별 개수를 읽습니다. 해시 원문은 수집하지 않습니다.",
          "remediation": "기본 방식을 SCRAM으로 바꿉니다. 기존 약한 비밀번호는 클라이언트 호환을 확인하고 계정별 재발급 후 앱에서 새 비밀로 접속을 검증합니다.",
          "method": "automatic"
        }
      }
    }
  },
  "costs": {
    "project": "cce-platform",
    "services": [
      "EC2",
      "EBS",
      "VPC",
      "Elastic Load Balancing",
      "S3"
    ],
    "days": [
      {
        "date": "2026-11-01",
        "cents": [
          188,
          62,
          48,
          27,
          2
        ]
      },
      {
        "date": "2026-11-02",
        "cents": [
          195,
          63,
          50,
          28,
          3
        ]
      },
      {
        "date": "2026-11-03",
        "cents": [
          202,
          64,
          52,
          29,
          2
        ]
      },
      {
        "date": "2026-11-04",
        "cents": [
          209,
          62,
          54,
          30,
          3
        ]
      },
      {
        "date": "2026-11-05",
        "cents": [
          188,
          63,
          49,
          31,
          2
        ]
      },
      {
        "date": "2026-11-06",
        "cents": [
          195,
          64,
          51,
          27,
          3
        ]
      },
      {
        "date": "2026-11-07",
        "cents": [
          202,
          62,
          53,
          28,
          2
        ]
      },
      {
        "date": "2026-11-08",
        "cents": [
          209,
          63,
          48,
          29,
          3
        ]
      },
      {
        "date": "2026-11-09",
        "cents": [
          188,
          64,
          50,
          30,
          2
        ]
      },
      {
        "date": "2026-11-10",
        "cents": [
          195,
          62,
          52,
          31,
          3
        ]
      },
      {
        "date": "2026-11-11",
        "cents": [
          202,
          63,
          54,
          27,
          2
        ]
      },
      {
        "date": "2026-11-12",
        "cents": [
          209,
          64,
          49,
          28,
          3
        ]
      },
      {
        "date": "2026-11-13",
        "cents": [
          188,
          62,
          51,
          29,
          2
        ]
      },
      {
        "date": "2026-11-14",
        "cents": [
          195,
          63,
          53,
          30,
          3
        ]
      },
      {
        "date": "2026-11-15",
        "cents": [
          202,
          64,
          48,
          31,
          2
        ]
      },
      {
        "date": "2026-11-16",
        "cents": [
          209,
          62,
          50,
          27,
          3
        ]
      },
      {
        "date": "2026-11-17",
        "cents": [
          188,
          63,
          52,
          28,
          2
        ]
      },
      {
        "date": "2026-11-18",
        "cents": [
          195,
          64,
          54,
          29,
          3
        ]
      },
      {
        "date": "2026-11-19",
        "cents": [
          202,
          62,
          49,
          30,
          2
        ]
      },
      {
        "date": "2026-11-20",
        "cents": [
          209,
          63,
          51,
          31,
          3
        ]
      },
      {
        "date": "2026-11-21",
        "cents": [
          188,
          64,
          53,
          27,
          2
        ]
      },
      {
        "date": "2026-11-22",
        "cents": [
          195,
          62,
          48,
          28,
          3
        ]
      },
      {
        "date": "2026-11-23",
        "cents": [
          202,
          63,
          50,
          29,
          2
        ]
      },
      {
        "date": "2026-11-24",
        "cents": [
          209,
          64,
          52,
          30,
          3
        ]
      }
    ]
  }
}
$environment$::jsonb),
    ('metrics', $metrics$
{
  "web-01": {
    "source": "demo",
    "collected_at": "2026-11-25T12:00:00Z",
    "limited": false,
    "series": [
      {
        "id": "cpu_usage_active",
        "name": "CPU 사용률",
        "unit": "%",
        "labels": {
          "cpu": "cpu-total"
        },
        "latest": 26,
        "points": [
          {
            "at": 1795607100000,
            "value": 15.1
          },
          {
            "at": 1795607130000,
            "value": 21.4
          },
          {
            "at": 1795607160000,
            "value": 18.7
          },
          {
            "at": 1795607190000,
            "value": 21.8
          },
          {
            "at": 1795607220000,
            "value": 28
          },
          {
            "at": 1795607250000,
            "value": 22.3
          },
          {
            "at": 1795607280000,
            "value": 29
          },
          {
            "at": 1795607310000,
            "value": 30.2
          },
          {
            "at": 1795607340000,
            "value": 26.6
          },
          {
            "at": 1795607370000,
            "value": 26.5
          },
          {
            "at": 1795607400000,
            "value": 28
          },
          {
            "at": 1795607430000,
            "value": 37.7
          },
          {
            "at": 1795607460000,
            "value": 30.5
          },
          {
            "at": 1795607490000,
            "value": 26.9
          },
          {
            "at": 1795607520000,
            "value": 33.7
          },
          {
            "at": 1795607550000,
            "value": 28.4
          },
          {
            "at": 1795607580000,
            "value": 28.6
          },
          {
            "at": 1795607610000,
            "value": 31.9
          },
          {
            "at": 1795607640000,
            "value": 34
          },
          {
            "at": 1795607670000,
            "value": 32
          },
          {
            "at": 1795607700000,
            "value": 27.7
          },
          {
            "at": 1795607730000,
            "value": 35.3
          },
          {
            "at": 1795607760000,
            "value": 36.7
          },
          {
            "at": 1795607790000,
            "value": 29.2
          },
          {
            "at": 1795607820000,
            "value": 29.3
          },
          {
            "at": 1795607850000,
            "value": 32.8
          },
          {
            "at": 1795607880000,
            "value": 40.4
          },
          {
            "at": 1795607910000,
            "value": 32.2
          },
          {
            "at": 1795607940000,
            "value": 28.3
          },
          {
            "at": 1795607970000,
            "value": 28.4
          },
          {
            "at": 1795608000000,
            "value": 26
          }
        ]
      },
      {
        "id": "mem_used_percent",
        "name": "메모리 사용률",
        "unit": "%",
        "labels": {},
        "latest": 45,
        "points": [
          {
            "at": 1795607100000,
            "value": 42.1
          },
          {
            "at": 1795607130000,
            "value": 43
          },
          {
            "at": 1795607160000,
            "value": 43.4
          },
          {
            "at": 1795607190000,
            "value": 44.5
          },
          {
            "at": 1795607220000,
            "value": 45.3
          },
          {
            "at": 1795607250000,
            "value": 44
          },
          {
            "at": 1795607280000,
            "value": 45
          },
          {
            "at": 1795607310000,
            "value": 46.5
          },
          {
            "at": 1795607340000,
            "value": 45.8
          },
          {
            "at": 1795607370000,
            "value": 44.9
          },
          {
            "at": 1795607400000,
            "value": 45.5
          },
          {
            "at": 1795607430000,
            "value": 47.3
          },
          {
            "at": 1795607460000,
            "value": 46.6
          },
          {
            "at": 1795607490000,
            "value": 45.8
          },
          {
            "at": 1795607520000,
            "value": 46.8
          },
          {
            "at": 1795607550000,
            "value": 45.6
          },
          {
            "at": 1795607580000,
            "value": 44.9
          },
          {
            "at": 1795607610000,
            "value": 47
          },
          {
            "at": 1795607640000,
            "value": 47.7
          },
          {
            "at": 1795607670000,
            "value": 46.4
          },
          {
            "at": 1795607700000,
            "value": 45.4
          },
          {
            "at": 1795607730000,
            "value": 46.7
          },
          {
            "at": 1795607760000,
            "value": 48.2
          },
          {
            "at": 1795607790000,
            "value": 46.4
          },
          {
            "at": 1795607820000,
            "value": 45.7
          },
          {
            "at": 1795607850000,
            "value": 46.8
          },
          {
            "at": 1795607880000,
            "value": 48
          },
          {
            "at": 1795607910000,
            "value": 47
          },
          {
            "at": 1795607940000,
            "value": 46.2
          },
          {
            "at": 1795607970000,
            "value": 45.4
          },
          {
            "at": 1795608000000,
            "value": 45
          }
        ]
      },
      {
        "id": "disk_used_percent",
        "name": "디스크 사용률",
        "unit": "%",
        "labels": {
          "path": "/"
        },
        "latest": 32,
        "points": [
          {
            "at": 1795607100000,
            "value": 30.9
          },
          {
            "at": 1795607130000,
            "value": 31.3
          },
          {
            "at": 1795607160000,
            "value": 31.2
          },
          {
            "at": 1795607190000,
            "value": 31.7
          },
          {
            "at": 1795607220000,
            "value": 32
          },
          {
            "at": 1795607250000,
            "value": 31.6
          },
          {
            "at": 1795607280000,
            "value": 32.1
          },
          {
            "at": 1795607310000,
            "value": 32.3
          },
          {
            "at": 1795607340000,
            "value": 32.1
          },
          {
            "at": 1795607370000,
            "value": 31.9
          },
          {
            "at": 1795607400000,
            "value": 32.2
          },
          {
            "at": 1795607430000,
            "value": 32.9
          },
          {
            "at": 1795607460000,
            "value": 32.4
          },
          {
            "at": 1795607490000,
            "value": 32.2
          },
          {
            "at": 1795607520000,
            "value": 32.6
          },
          {
            "at": 1795607550000,
            "value": 32.2
          },
          {
            "at": 1795607580000,
            "value": 32
          },
          {
            "at": 1795607610000,
            "value": 32.5
          },
          {
            "at": 1795607640000,
            "value": 32.9
          },
          {
            "at": 1795607670000,
            "value": 32.4
          },
          {
            "at": 1795607700000,
            "value": 32.2
          },
          {
            "at": 1795607730000,
            "value": 32.7
          },
          {
            "at": 1795607760000,
            "value": 33
          },
          {
            "at": 1795607790000,
            "value": 32.4
          },
          {
            "at": 1795607820000,
            "value": 32.2
          },
          {
            "at": 1795607850000,
            "value": 32.7
          },
          {
            "at": 1795607880000,
            "value": 33.2
          },
          {
            "at": 1795607910000,
            "value": 32.5
          },
          {
            "at": 1795607940000,
            "value": 32.3
          },
          {
            "at": 1795607970000,
            "value": 32.1
          },
          {
            "at": 1795608000000,
            "value": 32
          }
        ]
      },
      {
        "id": "net_receive_kilobytes",
        "name": "네트워크 수신",
        "unit": "KB/s",
        "labels": {
          "interface": "eth0"
        },
        "latest": 254,
        "points": [
          {
            "at": 1795607100000,
            "value": 206.6
          },
          {
            "at": 1795607130000,
            "value": 227.4
          },
          {
            "at": 1795607160000,
            "value": 225.4
          },
          {
            "at": 1795607190000,
            "value": 248.8
          },
          {
            "at": 1795607220000,
            "value": 252.7
          },
          {
            "at": 1795607250000,
            "value": 237.8
          },
          {
            "at": 1795607280000,
            "value": 260.5
          },
          {
            "at": 1795607310000,
            "value": 275.5
          },
          {
            "at": 1795607340000,
            "value": 269.6
          },
          {
            "at": 1795607370000,
            "value": 246.2
          },
          {
            "at": 1795607400000,
            "value": 262.5
          },
          {
            "at": 1795607430000,
            "value": 298.2
          },
          {
            "at": 1795607460000,
            "value": 276.8
          },
          {
            "at": 1795607490000,
            "value": 270.9
          },
          {
            "at": 1795607520000,
            "value": 277.4
          },
          {
            "at": 1795607550000,
            "value": 264.4
          },
          {
            "at": 1795607580000,
            "value": 258.6
          },
          {
            "at": 1795607610000,
            "value": 282.6
          },
          {
            "at": 1795607640000,
            "value": 301.5
          },
          {
            "at": 1795607670000,
            "value": 270.3
          },
          {
            "at": 1795607700000,
            "value": 261.2
          },
          {
            "at": 1795607730000,
            "value": 287.8
          },
          {
            "at": 1795607760000,
            "value": 303.4
          },
          {
            "at": 1795607790000,
            "value": 280.7
          },
          {
            "at": 1795607820000,
            "value": 258.6
          },
          {
            "at": 1795607850000,
            "value": 283.3
          },
          {
            "at": 1795607880000,
            "value": 309.9
          },
          {
            "at": 1795607910000,
            "value": 283.9
          },
          {
            "at": 1795607940000,
            "value": 276.8
          },
          {
            "at": 1795607970000,
            "value": 254.7
          },
          {
            "at": 1795608000000,
            "value": 254
          }
        ]
      },
      {
        "id": "http_requests_per_second",
        "name": "요청 처리량",
        "unit": "req/s",
        "labels": {},
        "latest": 49,
        "points": [
          {
            "at": 1795607100000,
            "value": 27.8
          },
          {
            "at": 1795607130000,
            "value": 38.6
          },
          {
            "at": 1795607160000,
            "value": 31.9
          },
          {
            "at": 1795607190000,
            "value": 43.8
          },
          {
            "at": 1795607220000,
            "value": 54.2
          },
          {
            "at": 1795607250000,
            "value": 41.8
          },
          {
            "at": 1795607280000,
            "value": 53.4
          },
          {
            "at": 1795607310000,
            "value": 54.2
          },
          {
            "at": 1795607340000,
            "value": 53.1
          },
          {
            "at": 1795607370000,
            "value": 51.3
          },
          {
            "at": 1795607400000,
            "value": 52.8
          },
          {
            "at": 1795607430000,
            "value": 70.2
          },
          {
            "at": 1795607460000,
            "value": 54.8
          },
          {
            "at": 1795607490000,
            "value": 53.6
          },
          {
            "at": 1795607520000,
            "value": 65.2
          },
          {
            "at": 1795607550000,
            "value": 53.6
          },
          {
            "at": 1795607580000,
            "value": 52.5
          },
          {
            "at": 1795607610000,
            "value": 57.4
          },
          {
            "at": 1795607640000,
            "value": 67.3
          },
          {
            "at": 1795607670000,
            "value": 62.1
          },
          {
            "at": 1795607700000,
            "value": 52.2
          },
          {
            "at": 1795607730000,
            "value": 65.5
          },
          {
            "at": 1795607760000,
            "value": 66.7
          },
          {
            "at": 1795607790000,
            "value": 58
          },
          {
            "at": 1795607820000,
            "value": 56.8
          },
          {
            "at": 1795607850000,
            "value": 62.1
          },
          {
            "at": 1795607880000,
            "value": 75.4
          },
          {
            "at": 1795607910000,
            "value": 58
          },
          {
            "at": 1795607940000,
            "value": 56.3
          },
          {
            "at": 1795607970000,
            "value": 55.1
          },
          {
            "at": 1795608000000,
            "value": 49
          }
        ]
      },
      {
        "id": "disk_write_megabytes",
        "name": "디스크 쓰기",
        "unit": "MB/s",
        "labels": {
          "device": "nvme0n1"
        },
        "latest": 5.1,
        "points": [
          {
            "at": 1795607100000,
            "value": 2.2
          },
          {
            "at": 1795607130000,
            "value": 3.9
          },
          {
            "at": 1795607160000,
            "value": 3.1
          },
          {
            "at": 1795607190000,
            "value": 4
          },
          {
            "at": 1795607220000,
            "value": 5.6
          },
          {
            "at": 1795607250000,
            "value": 4.1
          },
          {
            "at": 1795607280000,
            "value": 5.9
          },
          {
            "at": 1795607310000,
            "value": 6.2
          },
          {
            "at": 1795607340000,
            "value": 5.3
          },
          {
            "at": 1795607370000,
            "value": 5.2
          },
          {
            "at": 1795607400000,
            "value": 5.6
          },
          {
            "at": 1795607430000,
            "value": 8.2
          },
          {
            "at": 1795607460000,
            "value": 6.3
          },
          {
            "at": 1795607490000,
            "value": 5.3
          },
          {
            "at": 1795607520000,
            "value": 7.1
          },
          {
            "at": 1795607550000,
            "value": 5.7
          },
          {
            "at": 1795607580000,
            "value": 5.8
          },
          {
            "at": 1795607610000,
            "value": 6.7
          },
          {
            "at": 1795607640000,
            "value": 7.2
          },
          {
            "at": 1795607670000,
            "value": 6.7
          },
          {
            "at": 1795607700000,
            "value": 5.5
          },
          {
            "at": 1795607730000,
            "value": 7.6
          },
          {
            "at": 1795607760000,
            "value": 7.9
          },
          {
            "at": 1795607790000,
            "value": 5.9
          },
          {
            "at": 1795607820000,
            "value": 6
          },
          {
            "at": 1795607850000,
            "value": 6.9
          },
          {
            "at": 1795607880000,
            "value": 8.9
          },
          {
            "at": 1795607910000,
            "value": 6.7
          },
          {
            "at": 1795607940000,
            "value": 5.7
          },
          {
            "at": 1795607970000,
            "value": 5.7
          },
          {
            "at": 1795608000000,
            "value": 5.1
          }
        ]
      }
    ]
  },
  "web-03": {
    "source": "demo",
    "collected_at": "2026-11-25T12:00:00Z",
    "limited": false,
    "series": [
      {
        "id": "cpu_usage_active",
        "name": "CPU 사용률",
        "unit": "%",
        "labels": {
          "cpu": "cpu-total"
        },
        "latest": 19,
        "points": [
          {
            "at": 1795607100000,
            "value": 8
          },
          {
            "at": 1795607130000,
            "value": 14.4
          },
          {
            "at": 1795607160000,
            "value": 11.7
          },
          {
            "at": 1795607190000,
            "value": 14.8
          },
          {
            "at": 1795607220000,
            "value": 21
          },
          {
            "at": 1795607250000,
            "value": 15.3
          },
          {
            "at": 1795607280000,
            "value": 22
          },
          {
            "at": 1795607310000,
            "value": 23.2
          },
          {
            "at": 1795607340000,
            "value": 19.6
          },
          {
            "at": 1795607370000,
            "value": 19.5
          },
          {
            "at": 1795607400000,
            "value": 21
          },
          {
            "at": 1795607430000,
            "value": 30.7
          },
          {
            "at": 1795607460000,
            "value": 23.5
          },
          {
            "at": 1795607490000,
            "value": 19.9
          },
          {
            "at": 1795607520000,
            "value": 26.7
          },
          {
            "at": 1795607550000,
            "value": 21.4
          },
          {
            "at": 1795607580000,
            "value": 21.6
          },
          {
            "at": 1795607610000,
            "value": 24.9
          },
          {
            "at": 1795607640000,
            "value": 27
          },
          {
            "at": 1795607670000,
            "value": 25
          },
          {
            "at": 1795607700000,
            "value": 20.7
          },
          {
            "at": 1795607730000,
            "value": 28.3
          },
          {
            "at": 1795607760000,
            "value": 29.7
          },
          {
            "at": 1795607790000,
            "value": 22.2
          },
          {
            "at": 1795607820000,
            "value": 22.3
          },
          {
            "at": 1795607850000,
            "value": 25.8
          },
          {
            "at": 1795607880000,
            "value": 33.4
          },
          {
            "at": 1795607910000,
            "value": 25.2
          },
          {
            "at": 1795607940000,
            "value": 21.3
          },
          {
            "at": 1795607970000,
            "value": 21.4
          },
          {
            "at": 1795608000000,
            "value": 19
          }
        ]
      },
      {
        "id": "mem_used_percent",
        "name": "메모리 사용률",
        "unit": "%",
        "labels": {},
        "latest": 42,
        "points": [
          {
            "at": 1795607100000,
            "value": 39.1
          },
          {
            "at": 1795607130000,
            "value": 40
          },
          {
            "at": 1795607160000,
            "value": 40.4
          },
          {
            "at": 1795607190000,
            "value": 41.5
          },
          {
            "at": 1795607220000,
            "value": 42.3
          },
          {
            "at": 1795607250000,
            "value": 41
          },
          {
            "at": 1795607280000,
            "value": 42
          },
          {
            "at": 1795607310000,
            "value": 43.5
          },
          {
            "at": 1795607340000,
            "value": 42.8
          },
          {
            "at": 1795607370000,
            "value": 41.9
          },
          {
            "at": 1795607400000,
            "value": 42.5
          },
          {
            "at": 1795607430000,
            "value": 44.3
          },
          {
            "at": 1795607460000,
            "value": 43.6
          },
          {
            "at": 1795607490000,
            "value": 42.8
          },
          {
            "at": 1795607520000,
            "value": 43.8
          },
          {
            "at": 1795607550000,
            "value": 42.6
          },
          {
            "at": 1795607580000,
            "value": 41.9
          },
          {
            "at": 1795607610000,
            "value": 44
          },
          {
            "at": 1795607640000,
            "value": 44.7
          },
          {
            "at": 1795607670000,
            "value": 43.4
          },
          {
            "at": 1795607700000,
            "value": 42.4
          },
          {
            "at": 1795607730000,
            "value": 43.7
          },
          {
            "at": 1795607760000,
            "value": 45.2
          },
          {
            "at": 1795607790000,
            "value": 43.4
          },
          {
            "at": 1795607820000,
            "value": 42.7
          },
          {
            "at": 1795607850000,
            "value": 43.8
          },
          {
            "at": 1795607880000,
            "value": 45
          },
          {
            "at": 1795607910000,
            "value": 44
          },
          {
            "at": 1795607940000,
            "value": 43.2
          },
          {
            "at": 1795607970000,
            "value": 42.4
          },
          {
            "at": 1795608000000,
            "value": 42
          }
        ]
      },
      {
        "id": "disk_used_percent",
        "name": "디스크 사용률",
        "unit": "%",
        "labels": {
          "path": "/"
        },
        "latest": 31,
        "points": [
          {
            "at": 1795607100000,
            "value": 29.9
          },
          {
            "at": 1795607130000,
            "value": 30.3
          },
          {
            "at": 1795607160000,
            "value": 30.2
          },
          {
            "at": 1795607190000,
            "value": 30.7
          },
          {
            "at": 1795607220000,
            "value": 31
          },
          {
            "at": 1795607250000,
            "value": 30.6
          },
          {
            "at": 1795607280000,
            "value": 31.1
          },
          {
            "at": 1795607310000,
            "value": 31.3
          },
          {
            "at": 1795607340000,
            "value": 31.1
          },
          {
            "at": 1795607370000,
            "value": 30.9
          },
          {
            "at": 1795607400000,
            "value": 31.2
          },
          {
            "at": 1795607430000,
            "value": 31.9
          },
          {
            "at": 1795607460000,
            "value": 31.4
          },
          {
            "at": 1795607490000,
            "value": 31.2
          },
          {
            "at": 1795607520000,
            "value": 31.6
          },
          {
            "at": 1795607550000,
            "value": 31.2
          },
          {
            "at": 1795607580000,
            "value": 31
          },
          {
            "at": 1795607610000,
            "value": 31.5
          },
          {
            "at": 1795607640000,
            "value": 31.9
          },
          {
            "at": 1795607670000,
            "value": 31.5
          },
          {
            "at": 1795607700000,
            "value": 31.2
          },
          {
            "at": 1795607730000,
            "value": 31.7
          },
          {
            "at": 1795607760000,
            "value": 32
          },
          {
            "at": 1795607790000,
            "value": 31.4
          },
          {
            "at": 1795607820000,
            "value": 31.2
          },
          {
            "at": 1795607850000,
            "value": 31.7
          },
          {
            "at": 1795607880000,
            "value": 32.2
          },
          {
            "at": 1795607910000,
            "value": 31.5
          },
          {
            "at": 1795607940000,
            "value": 31.3
          },
          {
            "at": 1795607970000,
            "value": 31.1
          },
          {
            "at": 1795608000000,
            "value": 31
          }
        ]
      },
      {
        "id": "net_receive_kilobytes",
        "name": "네트워크 수신",
        "unit": "KB/s",
        "labels": {
          "interface": "eth0"
        },
        "latest": 182,
        "points": [
          {
            "at": 1795607100000,
            "value": 134.6
          },
          {
            "at": 1795607130000,
            "value": 155.4
          },
          {
            "at": 1795607160000,
            "value": 153.4
          },
          {
            "at": 1795607190000,
            "value": 176.8
          },
          {
            "at": 1795607220000,
            "value": 180.7
          },
          {
            "at": 1795607250000,
            "value": 165.8
          },
          {
            "at": 1795607280000,
            "value": 188.5
          },
          {
            "at": 1795607310000,
            "value": 203.5
          },
          {
            "at": 1795607340000,
            "value": 197.6
          },
          {
            "at": 1795607370000,
            "value": 174.2
          },
          {
            "at": 1795607400000,
            "value": 190.5
          },
          {
            "at": 1795607430000,
            "value": 226.2
          },
          {
            "at": 1795607460000,
            "value": 204.8
          },
          {
            "at": 1795607490000,
            "value": 198.9
          },
          {
            "at": 1795607520000,
            "value": 205.4
          },
          {
            "at": 1795607550000,
            "value": 192.4
          },
          {
            "at": 1795607580000,
            "value": 186.6
          },
          {
            "at": 1795607610000,
            "value": 210.6
          },
          {
            "at": 1795607640000,
            "value": 229.5
          },
          {
            "at": 1795607670000,
            "value": 198.3
          },
          {
            "at": 1795607700000,
            "value": 189.2
          },
          {
            "at": 1795607730000,
            "value": 215.8
          },
          {
            "at": 1795607760000,
            "value": 231.4
          },
          {
            "at": 1795607790000,
            "value": 208.7
          },
          {
            "at": 1795607820000,
            "value": 186.6
          },
          {
            "at": 1795607850000,
            "value": 211.3
          },
          {
            "at": 1795607880000,
            "value": 237.9
          },
          {
            "at": 1795607910000,
            "value": 211.9
          },
          {
            "at": 1795607940000,
            "value": 204.8
          },
          {
            "at": 1795607970000,
            "value": 182.7
          },
          {
            "at": 1795608000000,
            "value": 182
          }
        ]
      },
      {
        "id": "http_requests_per_second",
        "name": "요청 처리량",
        "unit": "req/s",
        "labels": {},
        "latest": 55,
        "points": [
          {
            "at": 1795607100000,
            "value": 33.8
          },
          {
            "at": 1795607130000,
            "value": 44.6
          },
          {
            "at": 1795607160000,
            "value": 37.9
          },
          {
            "at": 1795607190000,
            "value": 49.8
          },
          {
            "at": 1795607220000,
            "value": 60.2
          },
          {
            "at": 1795607250000,
            "value": 47.8
          },
          {
            "at": 1795607280000,
            "value": 59.4
          },
          {
            "at": 1795607310000,
            "value": 60.2
          },
          {
            "at": 1795607340000,
            "value": 59.1
          },
          {
            "at": 1795607370000,
            "value": 57.3
          },
          {
            "at": 1795607400000,
            "value": 58.8
          },
          {
            "at": 1795607430000,
            "value": 76.2
          },
          {
            "at": 1795607460000,
            "value": 60.8
          },
          {
            "at": 1795607490000,
            "value": 59.6
          },
          {
            "at": 1795607520000,
            "value": 71.2
          },
          {
            "at": 1795607550000,
            "value": 59.6
          },
          {
            "at": 1795607580000,
            "value": 58.5
          },
          {
            "at": 1795607610000,
            "value": 63.4
          },
          {
            "at": 1795607640000,
            "value": 73.3
          },
          {
            "at": 1795607670000,
            "value": 68.1
          },
          {
            "at": 1795607700000,
            "value": 58.2
          },
          {
            "at": 1795607730000,
            "value": 71.5
          },
          {
            "at": 1795607760000,
            "value": 72.7
          },
          {
            "at": 1795607790000,
            "value": 64
          },
          {
            "at": 1795607820000,
            "value": 62.8
          },
          {
            "at": 1795607850000,
            "value": 68.1
          },
          {
            "at": 1795607880000,
            "value": 81.4
          },
          {
            "at": 1795607910000,
            "value": 64
          },
          {
            "at": 1795607940000,
            "value": 62.3
          },
          {
            "at": 1795607970000,
            "value": 61.1
          },
          {
            "at": 1795608000000,
            "value": 55
          }
        ]
      },
      {
        "id": "disk_write_megabytes",
        "name": "디스크 쓰기",
        "unit": "MB/s",
        "labels": {
          "device": "nvme0n1"
        },
        "latest": 4.3,
        "points": [
          {
            "at": 1795607100000,
            "value": 1.4
          },
          {
            "at": 1795607130000,
            "value": 3.1
          },
          {
            "at": 1795607160000,
            "value": 2.3
          },
          {
            "at": 1795607190000,
            "value": 3.2
          },
          {
            "at": 1795607220000,
            "value": 4.8
          },
          {
            "at": 1795607250000,
            "value": 3.3
          },
          {
            "at": 1795607280000,
            "value": 5.1
          },
          {
            "at": 1795607310000,
            "value": 5.4
          },
          {
            "at": 1795607340000,
            "value": 4.5
          },
          {
            "at": 1795607370000,
            "value": 4.4
          },
          {
            "at": 1795607400000,
            "value": 4.8
          },
          {
            "at": 1795607430000,
            "value": 7.4
          },
          {
            "at": 1795607460000,
            "value": 5.5
          },
          {
            "at": 1795607490000,
            "value": 4.5
          },
          {
            "at": 1795607520000,
            "value": 6.3
          },
          {
            "at": 1795607550000,
            "value": 4.9
          },
          {
            "at": 1795607580000,
            "value": 5
          },
          {
            "at": 1795607610000,
            "value": 5.9
          },
          {
            "at": 1795607640000,
            "value": 6.4
          },
          {
            "at": 1795607670000,
            "value": 5.9
          },
          {
            "at": 1795607700000,
            "value": 4.7
          },
          {
            "at": 1795607730000,
            "value": 6.8
          },
          {
            "at": 1795607760000,
            "value": 7.1
          },
          {
            "at": 1795607790000,
            "value": 5.1
          },
          {
            "at": 1795607820000,
            "value": 5.2
          },
          {
            "at": 1795607850000,
            "value": 6.1
          },
          {
            "at": 1795607880000,
            "value": 8.1
          },
          {
            "at": 1795607910000,
            "value": 5.9
          },
          {
            "at": 1795607940000,
            "value": 4.9
          },
          {
            "at": 1795607970000,
            "value": 4.9
          },
          {
            "at": 1795608000000,
            "value": 4.3
          }
        ]
      }
    ]
  },
  "api-01": {
    "source": "demo",
    "collected_at": "2026-11-25T12:00:00Z",
    "limited": false,
    "series": [
      {
        "id": "cpu_usage_active",
        "name": "CPU 사용률",
        "unit": "%",
        "labels": {
          "cpu": "cpu-total"
        },
        "latest": 38,
        "points": [
          {
            "at": 1795607100000,
            "value": 27.1
          },
          {
            "at": 1795607130000,
            "value": 33.4
          },
          {
            "at": 1795607160000,
            "value": 30.7
          },
          {
            "at": 1795607190000,
            "value": 33.8
          },
          {
            "at": 1795607220000,
            "value": 40
          },
          {
            "at": 1795607250000,
            "value": 34.3
          },
          {
            "at": 1795607280000,
            "value": 41
          },
          {
            "at": 1795607310000,
            "value": 42.2
          },
          {
            "at": 1795607340000,
            "value": 38.6
          },
          {
            "at": 1795607370000,
            "value": 38.5
          },
          {
            "at": 1795607400000,
            "value": 40
          },
          {
            "at": 1795607430000,
            "value": 49.7
          },
          {
            "at": 1795607460000,
            "value": 42.5
          },
          {
            "at": 1795607490000,
            "value": 38.9
          },
          {
            "at": 1795607520000,
            "value": 45.7
          },
          {
            "at": 1795607550000,
            "value": 40.4
          },
          {
            "at": 1795607580000,
            "value": 40.6
          },
          {
            "at": 1795607610000,
            "value": 43.9
          },
          {
            "at": 1795607640000,
            "value": 46
          },
          {
            "at": 1795607670000,
            "value": 44
          },
          {
            "at": 1795607700000,
            "value": 39.7
          },
          {
            "at": 1795607730000,
            "value": 47.3
          },
          {
            "at": 1795607760000,
            "value": 48.7
          },
          {
            "at": 1795607790000,
            "value": 41.2
          },
          {
            "at": 1795607820000,
            "value": 41.3
          },
          {
            "at": 1795607850000,
            "value": 44.8
          },
          {
            "at": 1795607880000,
            "value": 52.4
          },
          {
            "at": 1795607910000,
            "value": 44.2
          },
          {
            "at": 1795607940000,
            "value": 40.3
          },
          {
            "at": 1795607970000,
            "value": 40.4
          },
          {
            "at": 1795608000000,
            "value": 38
          }
        ]
      },
      {
        "id": "mem_used_percent",
        "name": "메모리 사용률",
        "unit": "%",
        "labels": {},
        "latest": 57,
        "points": [
          {
            "at": 1795607100000,
            "value": 54.1
          },
          {
            "at": 1795607130000,
            "value": 55
          },
          {
            "at": 1795607160000,
            "value": 55.4
          },
          {
            "at": 1795607190000,
            "value": 56.5
          },
          {
            "at": 1795607220000,
            "value": 57.3
          },
          {
            "at": 1795607250000,
            "value": 56
          },
          {
            "at": 1795607280000,
            "value": 57
          },
          {
            "at": 1795607310000,
            "value": 58.5
          },
          {
            "at": 1795607340000,
            "value": 57.8
          },
          {
            "at": 1795607370000,
            "value": 56.9
          },
          {
            "at": 1795607400000,
            "value": 57.5
          },
          {
            "at": 1795607430000,
            "value": 59.3
          },
          {
            "at": 1795607460000,
            "value": 58.6
          },
          {
            "at": 1795607490000,
            "value": 57.8
          },
          {
            "at": 1795607520000,
            "value": 58.8
          },
          {
            "at": 1795607550000,
            "value": 57.6
          },
          {
            "at": 1795607580000,
            "value": 56.9
          },
          {
            "at": 1795607610000,
            "value": 59
          },
          {
            "at": 1795607640000,
            "value": 59.7
          },
          {
            "at": 1795607670000,
            "value": 58.4
          },
          {
            "at": 1795607700000,
            "value": 57.4
          },
          {
            "at": 1795607730000,
            "value": 58.7
          },
          {
            "at": 1795607760000,
            "value": 60.2
          },
          {
            "at": 1795607790000,
            "value": 58.4
          },
          {
            "at": 1795607820000,
            "value": 57.7
          },
          {
            "at": 1795607850000,
            "value": 58.8
          },
          {
            "at": 1795607880000,
            "value": 60
          },
          {
            "at": 1795607910000,
            "value": 59
          },
          {
            "at": 1795607940000,
            "value": 58.2
          },
          {
            "at": 1795607970000,
            "value": 57.4
          },
          {
            "at": 1795608000000,
            "value": 57
          }
        ]
      },
      {
        "id": "disk_used_percent",
        "name": "디스크 사용률",
        "unit": "%",
        "labels": {
          "path": "/"
        },
        "latest": 38,
        "points": [
          {
            "at": 1795607100000,
            "value": 36.9
          },
          {
            "at": 1795607130000,
            "value": 37.3
          },
          {
            "at": 1795607160000,
            "value": 37.2
          },
          {
            "at": 1795607190000,
            "value": 37.7
          },
          {
            "at": 1795607220000,
            "value": 38
          },
          {
            "at": 1795607250000,
            "value": 37.6
          },
          {
            "at": 1795607280000,
            "value": 38.1
          },
          {
            "at": 1795607310000,
            "value": 38.3
          },
          {
            "at": 1795607340000,
            "value": 38.1
          },
          {
            "at": 1795607370000,
            "value": 37.9
          },
          {
            "at": 1795607400000,
            "value": 38.2
          },
          {
            "at": 1795607430000,
            "value": 38.9
          },
          {
            "at": 1795607460000,
            "value": 38.4
          },
          {
            "at": 1795607490000,
            "value": 38.2
          },
          {
            "at": 1795607520000,
            "value": 38.6
          },
          {
            "at": 1795607550000,
            "value": 38.2
          },
          {
            "at": 1795607580000,
            "value": 38
          },
          {
            "at": 1795607610000,
            "value": 38.5
          },
          {
            "at": 1795607640000,
            "value": 38.9
          },
          {
            "at": 1795607670000,
            "value": 38.4
          },
          {
            "at": 1795607700000,
            "value": 38.2
          },
          {
            "at": 1795607730000,
            "value": 38.7
          },
          {
            "at": 1795607760000,
            "value": 39
          },
          {
            "at": 1795607790000,
            "value": 38.4
          },
          {
            "at": 1795607820000,
            "value": 38.2
          },
          {
            "at": 1795607850000,
            "value": 38.7
          },
          {
            "at": 1795607880000,
            "value": 39.2
          },
          {
            "at": 1795607910000,
            "value": 38.5
          },
          {
            "at": 1795607940000,
            "value": 38.3
          },
          {
            "at": 1795607970000,
            "value": 38.1
          },
          {
            "at": 1795608000000,
            "value": 38
          }
        ]
      },
      {
        "id": "net_receive_kilobytes",
        "name": "네트워크 수신",
        "unit": "KB/s",
        "labels": {
          "interface": "eth0"
        },
        "latest": 328,
        "points": [
          {
            "at": 1795607100000,
            "value": 280.6
          },
          {
            "at": 1795607130000,
            "value": 301.4
          },
          {
            "at": 1795607160000,
            "value": 299.4
          },
          {
            "at": 1795607190000,
            "value": 322.8
          },
          {
            "at": 1795607220000,
            "value": 326.7
          },
          {
            "at": 1795607250000,
            "value": 311.8
          },
          {
            "at": 1795607280000,
            "value": 334.5
          },
          {
            "at": 1795607310000,
            "value": 349.5
          },
          {
            "at": 1795607340000,
            "value": 343.6
          },
          {
            "at": 1795607370000,
            "value": 320.2
          },
          {
            "at": 1795607400000,
            "value": 336.5
          },
          {
            "at": 1795607430000,
            "value": 372.2
          },
          {
            "at": 1795607460000,
            "value": 350.8
          },
          {
            "at": 1795607490000,
            "value": 344.9
          },
          {
            "at": 1795607520000,
            "value": 351.4
          },
          {
            "at": 1795607550000,
            "value": 338.4
          },
          {
            "at": 1795607580000,
            "value": 332.6
          },
          {
            "at": 1795607610000,
            "value": 356.6
          },
          {
            "at": 1795607640000,
            "value": 375.5
          },
          {
            "at": 1795607670000,
            "value": 344.3
          },
          {
            "at": 1795607700000,
            "value": 335.2
          },
          {
            "at": 1795607730000,
            "value": 361.8
          },
          {
            "at": 1795607760000,
            "value": 377.4
          },
          {
            "at": 1795607790000,
            "value": 354.7
          },
          {
            "at": 1795607820000,
            "value": 332.6
          },
          {
            "at": 1795607850000,
            "value": 357.3
          },
          {
            "at": 1795607880000,
            "value": 383.9
          },
          {
            "at": 1795607910000,
            "value": 357.9
          },
          {
            "at": 1795607940000,
            "value": 350.8
          },
          {
            "at": 1795607970000,
            "value": 328.7
          },
          {
            "at": 1795608000000,
            "value": 328
          }
        ]
      },
      {
        "id": "http_requests_per_second",
        "name": "요청 처리량",
        "unit": "req/s",
        "labels": {},
        "latest": 174,
        "points": [
          {
            "at": 1795607100000,
            "value": 152.8
          },
          {
            "at": 1795607130000,
            "value": 163.6
          },
          {
            "at": 1795607160000,
            "value": 156.9
          },
          {
            "at": 1795607190000,
            "value": 168.8
          },
          {
            "at": 1795607220000,
            "value": 179.2
          },
          {
            "at": 1795607250000,
            "value": 166.8
          },
          {
            "at": 1795607280000,
            "value": 178.4
          },
          {
            "at": 1795607310000,
            "value": 179.2
          },
          {
            "at": 1795607340000,
            "value": 178.1
          },
          {
            "at": 1795607370000,
            "value": 176.3
          },
          {
            "at": 1795607400000,
            "value": 177.8
          },
          {
            "at": 1795607430000,
            "value": 195.2
          },
          {
            "at": 1795607460000,
            "value": 179.8
          },
          {
            "at": 1795607490000,
            "value": 178.6
          },
          {
            "at": 1795607520000,
            "value": 190.2
          },
          {
            "at": 1795607550000,
            "value": 178.6
          },
          {
            "at": 1795607580000,
            "value": 177.5
          },
          {
            "at": 1795607610000,
            "value": 182.4
          },
          {
            "at": 1795607640000,
            "value": 192.3
          },
          {
            "at": 1795607670000,
            "value": 187.1
          },
          {
            "at": 1795607700000,
            "value": 177.2
          },
          {
            "at": 1795607730000,
            "value": 190.5
          },
          {
            "at": 1795607760000,
            "value": 191.7
          },
          {
            "at": 1795607790000,
            "value": 183
          },
          {
            "at": 1795607820000,
            "value": 181.8
          },
          {
            "at": 1795607850000,
            "value": 187.1
          },
          {
            "at": 1795607880000,
            "value": 200.4
          },
          {
            "at": 1795607910000,
            "value": 183
          },
          {
            "at": 1795607940000,
            "value": 181.3
          },
          {
            "at": 1795607970000,
            "value": 180.1
          },
          {
            "at": 1795608000000,
            "value": 174
          }
        ]
      },
      {
        "id": "disk_write_megabytes",
        "name": "디스크 쓰기",
        "unit": "MB/s",
        "labels": {
          "device": "nvme0n1"
        },
        "latest": 7.8,
        "points": [
          {
            "at": 1795607100000,
            "value": 4.9
          },
          {
            "at": 1795607130000,
            "value": 6.6
          },
          {
            "at": 1795607160000,
            "value": 5.8
          },
          {
            "at": 1795607190000,
            "value": 6.7
          },
          {
            "at": 1795607220000,
            "value": 8.3
          },
          {
            "at": 1795607250000,
            "value": 6.8
          },
          {
            "at": 1795607280000,
            "value": 8.6
          },
          {
            "at": 1795607310000,
            "value": 8.9
          },
          {
            "at": 1795607340000,
            "value": 8
          },
          {
            "at": 1795607370000,
            "value": 7.9
          },
          {
            "at": 1795607400000,
            "value": 8.3
          },
          {
            "at": 1795607430000,
            "value": 10.9
          },
          {
            "at": 1795607460000,
            "value": 9
          },
          {
            "at": 1795607490000,
            "value": 8
          },
          {
            "at": 1795607520000,
            "value": 9.8
          },
          {
            "at": 1795607550000,
            "value": 8.4
          },
          {
            "at": 1795607580000,
            "value": 8.5
          },
          {
            "at": 1795607610000,
            "value": 9.4
          },
          {
            "at": 1795607640000,
            "value": 9.9
          },
          {
            "at": 1795607670000,
            "value": 9.4
          },
          {
            "at": 1795607700000,
            "value": 8.2
          },
          {
            "at": 1795607730000,
            "value": 10.3
          },
          {
            "at": 1795607760000,
            "value": 10.6
          },
          {
            "at": 1795607790000,
            "value": 8.6
          },
          {
            "at": 1795607820000,
            "value": 8.7
          },
          {
            "at": 1795607850000,
            "value": 9.6
          },
          {
            "at": 1795607880000,
            "value": 11.6
          },
          {
            "at": 1795607910000,
            "value": 9.4
          },
          {
            "at": 1795607940000,
            "value": 8.4
          },
          {
            "at": 1795607970000,
            "value": 8.4
          },
          {
            "at": 1795608000000,
            "value": 7.8
          }
        ]
      }
    ]
  },
  "api-03": {
    "source": "demo",
    "collected_at": "2026-11-25T12:00:00Z",
    "limited": false,
    "series": [
      {
        "id": "cpu_usage_active",
        "name": "CPU 사용률",
        "unit": "%",
        "labels": {
          "cpu": "cpu-total"
        },
        "latest": 23,
        "points": [
          {
            "at": 1795607100000,
            "value": 12
          },
          {
            "at": 1795607130000,
            "value": 18.4
          },
          {
            "at": 1795607160000,
            "value": 15.7
          },
          {
            "at": 1795607190000,
            "value": 18.8
          },
          {
            "at": 1795607220000,
            "value": 25
          },
          {
            "at": 1795607250000,
            "value": 19.3
          },
          {
            "at": 1795607280000,
            "value": 26
          },
          {
            "at": 1795607310000,
            "value": 27.2
          },
          {
            "at": 1795607340000,
            "value": 23.6
          },
          {
            "at": 1795607370000,
            "value": 23.5
          },
          {
            "at": 1795607400000,
            "value": 25
          },
          {
            "at": 1795607430000,
            "value": 34.7
          },
          {
            "at": 1795607460000,
            "value": 27.5
          },
          {
            "at": 1795607490000,
            "value": 23.9
          },
          {
            "at": 1795607520000,
            "value": 30.7
          },
          {
            "at": 1795607550000,
            "value": 25.4
          },
          {
            "at": 1795607580000,
            "value": 25.6
          },
          {
            "at": 1795607610000,
            "value": 28.9
          },
          {
            "at": 1795607640000,
            "value": 31
          },
          {
            "at": 1795607670000,
            "value": 29
          },
          {
            "at": 1795607700000,
            "value": 24.7
          },
          {
            "at": 1795607730000,
            "value": 32.3
          },
          {
            "at": 1795607760000,
            "value": 33.7
          },
          {
            "at": 1795607790000,
            "value": 26.2
          },
          {
            "at": 1795607820000,
            "value": 26.3
          },
          {
            "at": 1795607850000,
            "value": 29.8
          },
          {
            "at": 1795607880000,
            "value": 37.4
          },
          {
            "at": 1795607910000,
            "value": 29.2
          },
          {
            "at": 1795607940000,
            "value": 25.3
          },
          {
            "at": 1795607970000,
            "value": 25.4
          },
          {
            "at": 1795608000000,
            "value": 23
          }
        ]
      },
      {
        "id": "mem_used_percent",
        "name": "메모리 사용률",
        "unit": "%",
        "labels": {},
        "latest": 55,
        "points": [
          {
            "at": 1795607100000,
            "value": 52.1
          },
          {
            "at": 1795607130000,
            "value": 53
          },
          {
            "at": 1795607160000,
            "value": 53.4
          },
          {
            "at": 1795607190000,
            "value": 54.5
          },
          {
            "at": 1795607220000,
            "value": 55.3
          },
          {
            "at": 1795607250000,
            "value": 54
          },
          {
            "at": 1795607280000,
            "value": 55
          },
          {
            "at": 1795607310000,
            "value": 56.5
          },
          {
            "at": 1795607340000,
            "value": 55.8
          },
          {
            "at": 1795607370000,
            "value": 54.9
          },
          {
            "at": 1795607400000,
            "value": 55.5
          },
          {
            "at": 1795607430000,
            "value": 57.3
          },
          {
            "at": 1795607460000,
            "value": 56.6
          },
          {
            "at": 1795607490000,
            "value": 55.8
          },
          {
            "at": 1795607520000,
            "value": 56.8
          },
          {
            "at": 1795607550000,
            "value": 55.6
          },
          {
            "at": 1795607580000,
            "value": 54.9
          },
          {
            "at": 1795607610000,
            "value": 57
          },
          {
            "at": 1795607640000,
            "value": 57.7
          },
          {
            "at": 1795607670000,
            "value": 56.4
          },
          {
            "at": 1795607700000,
            "value": 55.4
          },
          {
            "at": 1795607730000,
            "value": 56.7
          },
          {
            "at": 1795607760000,
            "value": 58.2
          },
          {
            "at": 1795607790000,
            "value": 56.4
          },
          {
            "at": 1795607820000,
            "value": 55.7
          },
          {
            "at": 1795607850000,
            "value": 56.8
          },
          {
            "at": 1795607880000,
            "value": 58
          },
          {
            "at": 1795607910000,
            "value": 57
          },
          {
            "at": 1795607940000,
            "value": 56.2
          },
          {
            "at": 1795607970000,
            "value": 55.4
          },
          {
            "at": 1795608000000,
            "value": 55
          }
        ]
      },
      {
        "id": "disk_used_percent",
        "name": "디스크 사용률",
        "unit": "%",
        "labels": {
          "path": "/"
        },
        "latest": 37,
        "points": [
          {
            "at": 1795607100000,
            "value": 35.9
          },
          {
            "at": 1795607130000,
            "value": 36.3
          },
          {
            "at": 1795607160000,
            "value": 36.2
          },
          {
            "at": 1795607190000,
            "value": 36.7
          },
          {
            "at": 1795607220000,
            "value": 37
          },
          {
            "at": 1795607250000,
            "value": 36.6
          },
          {
            "at": 1795607280000,
            "value": 37.1
          },
          {
            "at": 1795607310000,
            "value": 37.3
          },
          {
            "at": 1795607340000,
            "value": 37.1
          },
          {
            "at": 1795607370000,
            "value": 36.9
          },
          {
            "at": 1795607400000,
            "value": 37.2
          },
          {
            "at": 1795607430000,
            "value": 37.9
          },
          {
            "at": 1795607460000,
            "value": 37.4
          },
          {
            "at": 1795607490000,
            "value": 37.2
          },
          {
            "at": 1795607520000,
            "value": 37.6
          },
          {
            "at": 1795607550000,
            "value": 37.2
          },
          {
            "at": 1795607580000,
            "value": 37
          },
          {
            "at": 1795607610000,
            "value": 37.5
          },
          {
            "at": 1795607640000,
            "value": 37.9
          },
          {
            "at": 1795607670000,
            "value": 37.4
          },
          {
            "at": 1795607700000,
            "value": 37.2
          },
          {
            "at": 1795607730000,
            "value": 37.7
          },
          {
            "at": 1795607760000,
            "value": 38
          },
          {
            "at": 1795607790000,
            "value": 37.4
          },
          {
            "at": 1795607820000,
            "value": 37.2
          },
          {
            "at": 1795607850000,
            "value": 37.7
          },
          {
            "at": 1795607880000,
            "value": 38.2
          },
          {
            "at": 1795607910000,
            "value": 37.5
          },
          {
            "at": 1795607940000,
            "value": 37.3
          },
          {
            "at": 1795607970000,
            "value": 37.1
          },
          {
            "at": 1795608000000,
            "value": 37
          }
        ]
      },
      {
        "id": "net_receive_kilobytes",
        "name": "네트워크 수신",
        "unit": "KB/s",
        "labels": {
          "interface": "eth0"
        },
        "latest": 241,
        "points": [
          {
            "at": 1795607100000,
            "value": 193.6
          },
          {
            "at": 1795607130000,
            "value": 214.4
          },
          {
            "at": 1795607160000,
            "value": 212.4
          },
          {
            "at": 1795607190000,
            "value": 235.8
          },
          {
            "at": 1795607220000,
            "value": 239.7
          },
          {
            "at": 1795607250000,
            "value": 224.8
          },
          {
            "at": 1795607280000,
            "value": 247.5
          },
          {
            "at": 1795607310000,
            "value": 262.5
          },
          {
            "at": 1795607340000,
            "value": 256.6
          },
          {
            "at": 1795607370000,
            "value": 233.2
          },
          {
            "at": 1795607400000,
            "value": 249.5
          },
          {
            "at": 1795607430000,
            "value": 285.2
          },
          {
            "at": 1795607460000,
            "value": 263.8
          },
          {
            "at": 1795607490000,
            "value": 257.9
          },
          {
            "at": 1795607520000,
            "value": 264.4
          },
          {
            "at": 1795607550000,
            "value": 251.4
          },
          {
            "at": 1795607580000,
            "value": 245.6
          },
          {
            "at": 1795607610000,
            "value": 269.6
          },
          {
            "at": 1795607640000,
            "value": 288.5
          },
          {
            "at": 1795607670000,
            "value": 257.3
          },
          {
            "at": 1795607700000,
            "value": 248.2
          },
          {
            "at": 1795607730000,
            "value": 274.8
          },
          {
            "at": 1795607760000,
            "value": 290.4
          },
          {
            "at": 1795607790000,
            "value": 267.7
          },
          {
            "at": 1795607820000,
            "value": 245.6
          },
          {
            "at": 1795607850000,
            "value": 270.3
          },
          {
            "at": 1795607880000,
            "value": 296.9
          },
          {
            "at": 1795607910000,
            "value": 270.9
          },
          {
            "at": 1795607940000,
            "value": 263.8
          },
          {
            "at": 1795607970000,
            "value": 241.7
          },
          {
            "at": 1795608000000,
            "value": 241
          }
        ]
      },
      {
        "id": "http_requests_per_second",
        "name": "요청 처리량",
        "unit": "req/s",
        "labels": {},
        "latest": 116,
        "points": [
          {
            "at": 1795607100000,
            "value": 94.8
          },
          {
            "at": 1795607130000,
            "value": 105.6
          },
          {
            "at": 1795607160000,
            "value": 98.9
          },
          {
            "at": 1795607190000,
            "value": 110.8
          },
          {
            "at": 1795607220000,
            "value": 121.2
          },
          {
            "at": 1795607250000,
            "value": 108.8
          },
          {
            "at": 1795607280000,
            "value": 120.4
          },
          {
            "at": 1795607310000,
            "value": 121.2
          },
          {
            "at": 1795607340000,
            "value": 120.1
          },
          {
            "at": 1795607370000,
            "value": 118.3
          },
          {
            "at": 1795607400000,
            "value": 119.8
          },
          {
            "at": 1795607430000,
            "value": 137.2
          },
          {
            "at": 1795607460000,
            "value": 121.8
          },
          {
            "at": 1795607490000,
            "value": 120.6
          },
          {
            "at": 1795607520000,
            "value": 132.2
          },
          {
            "at": 1795607550000,
            "value": 120.6
          },
          {
            "at": 1795607580000,
            "value": 119.5
          },
          {
            "at": 1795607610000,
            "value": 124.4
          },
          {
            "at": 1795607640000,
            "value": 134.3
          },
          {
            "at": 1795607670000,
            "value": 129.1
          },
          {
            "at": 1795607700000,
            "value": 119.2
          },
          {
            "at": 1795607730000,
            "value": 132.5
          },
          {
            "at": 1795607760000,
            "value": 133.7
          },
          {
            "at": 1795607790000,
            "value": 125
          },
          {
            "at": 1795607820000,
            "value": 123.8
          },
          {
            "at": 1795607850000,
            "value": 129.1
          },
          {
            "at": 1795607880000,
            "value": 142.4
          },
          {
            "at": 1795607910000,
            "value": 125
          },
          {
            "at": 1795607940000,
            "value": 123.3
          },
          {
            "at": 1795607970000,
            "value": 122.1
          },
          {
            "at": 1795608000000,
            "value": 116
          }
        ]
      },
      {
        "id": "disk_write_megabytes",
        "name": "디스크 쓰기",
        "unit": "MB/s",
        "labels": {
          "device": "nvme0n1"
        },
        "latest": 5.8,
        "points": [
          {
            "at": 1795607100000,
            "value": 2.9
          },
          {
            "at": 1795607130000,
            "value": 4.6
          },
          {
            "at": 1795607160000,
            "value": 3.8
          },
          {
            "at": 1795607190000,
            "value": 4.7
          },
          {
            "at": 1795607220000,
            "value": 6.3
          },
          {
            "at": 1795607250000,
            "value": 4.8
          },
          {
            "at": 1795607280000,
            "value": 6.6
          },
          {
            "at": 1795607310000,
            "value": 6.9
          },
          {
            "at": 1795607340000,
            "value": 6
          },
          {
            "at": 1795607370000,
            "value": 5.9
          },
          {
            "at": 1795607400000,
            "value": 6.3
          },
          {
            "at": 1795607430000,
            "value": 8.9
          },
          {
            "at": 1795607460000,
            "value": 7
          },
          {
            "at": 1795607490000,
            "value": 6
          },
          {
            "at": 1795607520000,
            "value": 7.8
          },
          {
            "at": 1795607550000,
            "value": 6.4
          },
          {
            "at": 1795607580000,
            "value": 6.5
          },
          {
            "at": 1795607610000,
            "value": 7.4
          },
          {
            "at": 1795607640000,
            "value": 7.9
          },
          {
            "at": 1795607670000,
            "value": 7.4
          },
          {
            "at": 1795607700000,
            "value": 6.2
          },
          {
            "at": 1795607730000,
            "value": 8.3
          },
          {
            "at": 1795607760000,
            "value": 8.6
          },
          {
            "at": 1795607790000,
            "value": 6.6
          },
          {
            "at": 1795607820000,
            "value": 6.7
          },
          {
            "at": 1795607850000,
            "value": 7.6
          },
          {
            "at": 1795607880000,
            "value": 9.6
          },
          {
            "at": 1795607910000,
            "value": 7.4
          },
          {
            "at": 1795607940000,
            "value": 6.4
          },
          {
            "at": 1795607970000,
            "value": 6.4
          },
          {
            "at": 1795608000000,
            "value": 5.8
          }
        ]
      }
    ]
  },
  "db-01": {
    "source": "demo",
    "collected_at": "2026-11-25T12:00:00Z",
    "limited": false,
    "series": [
      {
        "id": "cpu_usage_active",
        "name": "CPU 사용률",
        "unit": "%",
        "labels": {
          "cpu": "cpu-total"
        },
        "latest": 17,
        "points": [
          {
            "at": 1795607100000,
            "value": 5.3
          },
          {
            "at": 1795607130000,
            "value": 11.6
          },
          {
            "at": 1795607160000,
            "value": 8.9
          },
          {
            "at": 1795607190000,
            "value": 15.8
          },
          {
            "at": 1795607220000,
            "value": 18.2
          },
          {
            "at": 1795607250000,
            "value": 12.5
          },
          {
            "at": 1795607280000,
            "value": 19.3
          },
          {
            "at": 1795607310000,
            "value": 20.5
          },
          {
            "at": 1795607340000,
            "value": 20.6
          },
          {
            "at": 1795607370000,
            "value": 16.7
          },
          {
            "at": 1795607400000,
            "value": 18.2
          },
          {
            "at": 1795607430000,
            "value": 28
          },
          {
            "at": 1795607460000,
            "value": 20.8
          },
          {
            "at": 1795607490000,
            "value": 20.9
          },
          {
            "at": 1795607520000,
            "value": 23.9
          },
          {
            "at": 1795607550000,
            "value": 18.7
          },
          {
            "at": 1795607580000,
            "value": 18.8
          },
          {
            "at": 1795607610000,
            "value": 22.1
          },
          {
            "at": 1795607640000,
            "value": 28
          },
          {
            "at": 1795607670000,
            "value": 22.3
          },
          {
            "at": 1795607700000,
            "value": 17.9
          },
          {
            "at": 1795607730000,
            "value": 25.6
          },
          {
            "at": 1795607760000,
            "value": 26.9
          },
          {
            "at": 1795607790000,
            "value": 23.2
          },
          {
            "at": 1795607820000,
            "value": 19.6
          },
          {
            "at": 1795607850000,
            "value": 23
          },
          {
            "at": 1795607880000,
            "value": 30.7
          },
          {
            "at": 1795607910000,
            "value": 22.4
          },
          {
            "at": 1795607940000,
            "value": 22.3
          },
          {
            "at": 1795607970000,
            "value": 18.7
          },
          {
            "at": 1795608000000,
            "value": 17
          }
        ]
      },
      {
        "id": "mem_used_percent",
        "name": "메모리 사용률",
        "unit": "%",
        "labels": {},
        "latest": 61,
        "points": [
          {
            "at": 1795607100000,
            "value": 57.9
          },
          {
            "at": 1795607130000,
            "value": 59.8
          },
          {
            "at": 1795607160000,
            "value": 59.2
          },
          {
            "at": 1795607190000,
            "value": 60.3
          },
          {
            "at": 1795607220000,
            "value": 61.1
          },
          {
            "at": 1795607250000,
            "value": 59.8
          },
          {
            "at": 1795607280000,
            "value": 61.8
          },
          {
            "at": 1795607310000,
            "value": 62.3
          },
          {
            "at": 1795607340000,
            "value": 61.6
          },
          {
            "at": 1795607370000,
            "value": 60.7
          },
          {
            "at": 1795607400000,
            "value": 61.3
          },
          {
            "at": 1795607430000,
            "value": 64.1
          },
          {
            "at": 1795607460000,
            "value": 62.4
          },
          {
            "at": 1795607490000,
            "value": 61.6
          },
          {
            "at": 1795607520000,
            "value": 62.6
          },
          {
            "at": 1795607550000,
            "value": 61.4
          },
          {
            "at": 1795607580000,
            "value": 61.7
          },
          {
            "at": 1795607610000,
            "value": 62.8
          },
          {
            "at": 1795607640000,
            "value": 63.5
          },
          {
            "at": 1795607670000,
            "value": 62.2
          },
          {
            "at": 1795607700000,
            "value": 61.2
          },
          {
            "at": 1795607730000,
            "value": 63.5
          },
          {
            "at": 1795607760000,
            "value": 64
          },
          {
            "at": 1795607790000,
            "value": 62.2
          },
          {
            "at": 1795607820000,
            "value": 61.5
          },
          {
            "at": 1795607850000,
            "value": 62.6
          },
          {
            "at": 1795607880000,
            "value": 64.8
          },
          {
            "at": 1795607910000,
            "value": 62.8
          },
          {
            "at": 1795607940000,
            "value": 62
          },
          {
            "at": 1795607970000,
            "value": 61.2
          },
          {
            "at": 1795608000000,
            "value": 61
          }
        ]
      },
      {
        "id": "disk_used_percent",
        "name": "디스크 사용률",
        "unit": "%",
        "labels": {
          "path": "/"
        },
        "latest": 26,
        "points": [
          {
            "at": 1795607100000,
            "value": 24.8
          },
          {
            "at": 1795607130000,
            "value": 25.2
          },
          {
            "at": 1795607160000,
            "value": 25.1
          },
          {
            "at": 1795607190000,
            "value": 25.6
          },
          {
            "at": 1795607220000,
            "value": 26
          },
          {
            "at": 1795607250000,
            "value": 25.6
          },
          {
            "at": 1795607280000,
            "value": 26
          },
          {
            "at": 1795607310000,
            "value": 26.3
          },
          {
            "at": 1795607340000,
            "value": 26.1
          },
          {
            "at": 1795607370000,
            "value": 25.8
          },
          {
            "at": 1795607400000,
            "value": 26.1
          },
          {
            "at": 1795607430000,
            "value": 26.9
          },
          {
            "at": 1795607460000,
            "value": 26.3
          },
          {
            "at": 1795607490000,
            "value": 26.1
          },
          {
            "at": 1795607520000,
            "value": 26.5
          },
          {
            "at": 1795607550000,
            "value": 26.2
          },
          {
            "at": 1795607580000,
            "value": 26
          },
          {
            "at": 1795607610000,
            "value": 26.4
          },
          {
            "at": 1795607640000,
            "value": 26.8
          },
          {
            "at": 1795607670000,
            "value": 26.4
          },
          {
            "at": 1795607700000,
            "value": 26.1
          },
          {
            "at": 1795607730000,
            "value": 26.6
          },
          {
            "at": 1795607760000,
            "value": 26.9
          },
          {
            "at": 1795607790000,
            "value": 26.3
          },
          {
            "at": 1795607820000,
            "value": 26.1
          },
          {
            "at": 1795607850000,
            "value": 26.6
          },
          {
            "at": 1795607880000,
            "value": 27.1
          },
          {
            "at": 1795607910000,
            "value": 26.5
          },
          {
            "at": 1795607940000,
            "value": 26.2
          },
          {
            "at": 1795607970000,
            "value": 26
          },
          {
            "at": 1795608000000,
            "value": 26
          }
        ]
      },
      {
        "id": "net_receive_kilobytes",
        "name": "네트워크 수신",
        "unit": "KB/s",
        "labels": {
          "interface": "eth0"
        },
        "latest": 173,
        "points": [
          {
            "at": 1795607100000,
            "value": 122.3
          },
          {
            "at": 1795607130000,
            "value": 143.1
          },
          {
            "at": 1795607160000,
            "value": 141.2
          },
          {
            "at": 1795607190000,
            "value": 164.6
          },
          {
            "at": 1795607220000,
            "value": 184.7
          },
          {
            "at": 1795607250000,
            "value": 153.5
          },
          {
            "at": 1795607280000,
            "value": 176.3
          },
          {
            "at": 1795607310000,
            "value": 191.2
          },
          {
            "at": 1795607340000,
            "value": 185.4
          },
          {
            "at": 1795607370000,
            "value": 178.2
          },
          {
            "at": 1795607400000,
            "value": 178.2
          },
          {
            "at": 1795607430000,
            "value": 214
          },
          {
            "at": 1795607460000,
            "value": 192.5
          },
          {
            "at": 1795607490000,
            "value": 186.7
          },
          {
            "at": 1795607520000,
            "value": 209.4
          },
          {
            "at": 1795607550000,
            "value": 180.2
          },
          {
            "at": 1795607580000,
            "value": 174.3
          },
          {
            "at": 1795607610000,
            "value": 198.4
          },
          {
            "at": 1795607640000,
            "value": 217.2
          },
          {
            "at": 1795607670000,
            "value": 202.3
          },
          {
            "at": 1795607700000,
            "value": 176.9
          },
          {
            "at": 1795607730000,
            "value": 203.6
          },
          {
            "at": 1795607760000,
            "value": 219.2
          },
          {
            "at": 1795607790000,
            "value": 196.4
          },
          {
            "at": 1795607820000,
            "value": 190.6
          },
          {
            "at": 1795607850000,
            "value": 199
          },
          {
            "at": 1795607880000,
            "value": 225.7
          },
          {
            "at": 1795607910000,
            "value": 199.7
          },
          {
            "at": 1795607940000,
            "value": 192.5
          },
          {
            "at": 1795607970000,
            "value": 186.7
          },
          {
            "at": 1795608000000,
            "value": 173
          }
        ]
      },
      {
        "id": "http_requests_per_second",
        "name": "요청 처리량",
        "unit": "req/s",
        "labels": {},
        "latest": 88,
        "points": [
          {
            "at": 1795607100000,
            "value": 65.4
          },
          {
            "at": 1795607130000,
            "value": 76.1
          },
          {
            "at": 1795607160000,
            "value": 76.7
          },
          {
            "at": 1795607190000,
            "value": 81.3
          },
          {
            "at": 1795607220000,
            "value": 91.8
          },
          {
            "at": 1795607250000,
            "value": 79.3
          },
          {
            "at": 1795607280000,
            "value": 90.9
          },
          {
            "at": 1795607310000,
            "value": 99
          },
          {
            "at": 1795607340000,
            "value": 90.6
          },
          {
            "at": 1795607370000,
            "value": 88.9
          },
          {
            "at": 1795607400000,
            "value": 90.3
          },
          {
            "at": 1795607430000,
            "value": 107.7
          },
          {
            "at": 1795607460000,
            "value": 99.6
          },
          {
            "at": 1795607490000,
            "value": 91.2
          },
          {
            "at": 1795607520000,
            "value": 102.8
          },
          {
            "at": 1795607550000,
            "value": 91.2
          },
          {
            "at": 1795607580000,
            "value": 90
          },
          {
            "at": 1795607610000,
            "value": 102.2
          },
          {
            "at": 1795607640000,
            "value": 104.8
          },
          {
            "at": 1795607670000,
            "value": 99.6
          },
          {
            "at": 1795607700000,
            "value": 89.7
          },
          {
            "at": 1795607730000,
            "value": 103.1
          },
          {
            "at": 1795607760000,
            "value": 111.5
          },
          {
            "at": 1795607790000,
            "value": 95.5
          },
          {
            "at": 1795607820000,
            "value": 94.4
          },
          {
            "at": 1795607850000,
            "value": 99.6
          },
          {
            "at": 1795607880000,
            "value": 112.9
          },
          {
            "at": 1795607910000,
            "value": 102.8
          },
          {
            "at": 1795607940000,
            "value": 93.8
          },
          {
            "at": 1795607970000,
            "value": 92.6
          },
          {
            "at": 1795608000000,
            "value": 88
          }
        ]
      },
      {
        "id": "disk_write_megabytes",
        "name": "디스크 쓰기",
        "unit": "MB/s",
        "labels": {
          "device": "nvme0n1"
        },
        "latest": 11.4,
        "points": [
          {
            "at": 1795607100000,
            "value": 8.3
          },
          {
            "at": 1795607130000,
            "value": 10
          },
          {
            "at": 1795607160000,
            "value": 9.2
          },
          {
            "at": 1795607190000,
            "value": 11.1
          },
          {
            "at": 1795607220000,
            "value": 11.7
          },
          {
            "at": 1795607250000,
            "value": 10.2
          },
          {
            "at": 1795607280000,
            "value": 12
          },
          {
            "at": 1795607310000,
            "value": 12.3
          },
          {
            "at": 1795607340000,
            "value": 12.4
          },
          {
            "at": 1795607370000,
            "value": 11.3
          },
          {
            "at": 1795607400000,
            "value": 11.7
          },
          {
            "at": 1795607430000,
            "value": 14.3
          },
          {
            "at": 1795607460000,
            "value": 12.4
          },
          {
            "at": 1795607490000,
            "value": 12.4
          },
          {
            "at": 1795607520000,
            "value": 13.2
          },
          {
            "at": 1795607550000,
            "value": 11.8
          },
          {
            "at": 1795607580000,
            "value": 11.9
          },
          {
            "at": 1795607610000,
            "value": 12.8
          },
          {
            "at": 1795607640000,
            "value": 14.3
          },
          {
            "at": 1795607670000,
            "value": 12.8
          },
          {
            "at": 1795607700000,
            "value": 11.6
          },
          {
            "at": 1795607730000,
            "value": 13.7
          },
          {
            "at": 1795607760000,
            "value": 14
          },
          {
            "at": 1795607790000,
            "value": 13
          },
          {
            "at": 1795607820000,
            "value": 12.1
          },
          {
            "at": 1795607850000,
            "value": 13
          },
          {
            "at": 1795607880000,
            "value": 15
          },
          {
            "at": 1795607910000,
            "value": 12.8
          },
          {
            "at": 1795607940000,
            "value": 12.8
          },
          {
            "at": 1795607970000,
            "value": 11.8
          },
          {
            "at": 1795608000000,
            "value": 11.4
          }
        ]
      }
    ]
  },
  "db-restore-01": {
    "source": "demo",
    "collected_at": "2026-11-25T12:00:00Z",
    "limited": false,
    "series": []
  },
  "mgmt-01": {
    "source": "demo",
    "collected_at": "2026-11-25T12:00:00Z",
    "limited": false,
    "series": [
      {
        "id": "cpu_usage_active",
        "name": "CPU 사용률",
        "unit": "%",
        "labels": {
          "cpu": "cpu-total"
        },
        "latest": 22,
        "points": [
          {
            "at": 1795607100000,
            "value": 11.8
          },
          {
            "at": 1795607130000,
            "value": 14.4
          },
          {
            "at": 1795607160000,
            "value": 15.4
          },
          {
            "at": 1795607190000,
            "value": 18.6
          },
          {
            "at": 1795607220000,
            "value": 24.7
          },
          {
            "at": 1795607250000,
            "value": 19
          },
          {
            "at": 1795607280000,
            "value": 22
          },
          {
            "at": 1795607310000,
            "value": 27
          },
          {
            "at": 1795607340000,
            "value": 23.4
          },
          {
            "at": 1795607370000,
            "value": 23.2
          },
          {
            "at": 1795607400000,
            "value": 24.7
          },
          {
            "at": 1795607430000,
            "value": 30.7
          },
          {
            "at": 1795607460000,
            "value": 27.3
          },
          {
            "at": 1795607490000,
            "value": 23.7
          },
          {
            "at": 1795607520000,
            "value": 30.4
          },
          {
            "at": 1795607550000,
            "value": 25.2
          },
          {
            "at": 1795607580000,
            "value": 21.6
          },
          {
            "at": 1795607610000,
            "value": 28.6
          },
          {
            "at": 1795607640000,
            "value": 30.7
          },
          {
            "at": 1795607670000,
            "value": 28.8
          },
          {
            "at": 1795607700000,
            "value": 24.4
          },
          {
            "at": 1795607730000,
            "value": 28.3
          },
          {
            "at": 1795607760000,
            "value": 33.4
          },
          {
            "at": 1795607790000,
            "value": 25.9
          },
          {
            "at": 1795607820000,
            "value": 26.1
          },
          {
            "at": 1795607850000,
            "value": 29.5
          },
          {
            "at": 1795607880000,
            "value": 33.4
          },
          {
            "at": 1795607910000,
            "value": 28.9
          },
          {
            "at": 1795607940000,
            "value": 25
          },
          {
            "at": 1795607970000,
            "value": 25.2
          },
          {
            "at": 1795608000000,
            "value": 22
          }
        ]
      },
      {
        "id": "mem_used_percent",
        "name": "메모리 사용률",
        "unit": "%",
        "labels": {},
        "latest": 48,
        "points": [
          {
            "at": 1795607100000,
            "value": 45.3
          },
          {
            "at": 1795607130000,
            "value": 46.2
          },
          {
            "at": 1795607160000,
            "value": 45.6
          },
          {
            "at": 1795607190000,
            "value": 47.7
          },
          {
            "at": 1795607220000,
            "value": 48.5
          },
          {
            "at": 1795607250000,
            "value": 47.2
          },
          {
            "at": 1795607280000,
            "value": 48.2
          },
          {
            "at": 1795607310000,
            "value": 48.7
          },
          {
            "at": 1795607340000,
            "value": 49
          },
          {
            "at": 1795607370000,
            "value": 48.1
          },
          {
            "at": 1795607400000,
            "value": 48.7
          },
          {
            "at": 1795607430000,
            "value": 50.5
          },
          {
            "at": 1795607460000,
            "value": 48.8
          },
          {
            "at": 1795607490000,
            "value": 49
          },
          {
            "at": 1795607520000,
            "value": 50
          },
          {
            "at": 1795607550000,
            "value": 48.8
          },
          {
            "at": 1795607580000,
            "value": 48.1
          },
          {
            "at": 1795607610000,
            "value": 49.2
          },
          {
            "at": 1795607640000,
            "value": 50.9
          },
          {
            "at": 1795607670000,
            "value": 49.6
          },
          {
            "at": 1795607700000,
            "value": 48.6
          },
          {
            "at": 1795607730000,
            "value": 49.9
          },
          {
            "at": 1795607760000,
            "value": 50.4
          },
          {
            "at": 1795607790000,
            "value": 49.6
          },
          {
            "at": 1795607820000,
            "value": 48.9
          },
          {
            "at": 1795607850000,
            "value": 50
          },
          {
            "at": 1795607880000,
            "value": 51.2
          },
          {
            "at": 1795607910000,
            "value": 49.2
          },
          {
            "at": 1795607940000,
            "value": 49.4
          },
          {
            "at": 1795607970000,
            "value": 48.6
          },
          {
            "at": 1795608000000,
            "value": 48
          }
        ]
      },
      {
        "id": "disk_used_percent",
        "name": "디스크 사용률",
        "unit": "%",
        "labels": {
          "path": "/"
        },
        "latest": 40,
        "points": [
          {
            "at": 1795607100000,
            "value": 39
          },
          {
            "at": 1795607130000,
            "value": 39.4
          },
          {
            "at": 1795607160000,
            "value": 39.3
          },
          {
            "at": 1795607190000,
            "value": 39.7
          },
          {
            "at": 1795607220000,
            "value": 40.1
          },
          {
            "at": 1795607250000,
            "value": 39.7
          },
          {
            "at": 1795607280000,
            "value": 40.2
          },
          {
            "at": 1795607310000,
            "value": 40.4
          },
          {
            "at": 1795607340000,
            "value": 40.2
          },
          {
            "at": 1795607370000,
            "value": 40
          },
          {
            "at": 1795607400000,
            "value": 40.3
          },
          {
            "at": 1795607430000,
            "value": 41
          },
          {
            "at": 1795607460000,
            "value": 40.5
          },
          {
            "at": 1795607490000,
            "value": 40.2
          },
          {
            "at": 1795607520000,
            "value": 40.7
          },
          {
            "at": 1795607550000,
            "value": 40.3
          },
          {
            "at": 1795607580000,
            "value": 40.1
          },
          {
            "at": 1795607610000,
            "value": 40.6
          },
          {
            "at": 1795607640000,
            "value": 40.9
          },
          {
            "at": 1795607670000,
            "value": 40.5
          },
          {
            "at": 1795607700000,
            "value": 40.2
          },
          {
            "at": 1795607730000,
            "value": 40.8
          },
          {
            "at": 1795607760000,
            "value": 41.1
          },
          {
            "at": 1795607790000,
            "value": 40.5
          },
          {
            "at": 1795607820000,
            "value": 40.3
          },
          {
            "at": 1795607850000,
            "value": 40.8
          },
          {
            "at": 1795607880000,
            "value": 41.3
          },
          {
            "at": 1795607910000,
            "value": 40.6
          },
          {
            "at": 1795607940000,
            "value": 40.4
          },
          {
            "at": 1795607970000,
            "value": 40.2
          },
          {
            "at": 1795608000000,
            "value": 40
          }
        ]
      },
      {
        "id": "net_receive_kilobytes",
        "name": "네트워크 수신",
        "unit": "KB/s",
        "labels": {
          "interface": "eth0"
        },
        "latest": 82,
        "points": [
          {
            "at": 1795607100000,
            "value": 37.8
          },
          {
            "at": 1795607130000,
            "value": 58.6
          },
          {
            "at": 1795607160000,
            "value": 56.7
          },
          {
            "at": 1795607190000,
            "value": 63.8
          },
          {
            "at": 1795607220000,
            "value": 84
          },
          {
            "at": 1795607250000,
            "value": 69
          },
          {
            "at": 1795607280000,
            "value": 91.8
          },
          {
            "at": 1795607310000,
            "value": 106.7
          },
          {
            "at": 1795607340000,
            "value": 84.6
          },
          {
            "at": 1795607370000,
            "value": 77.5
          },
          {
            "at": 1795607400000,
            "value": 93.7
          },
          {
            "at": 1795607430000,
            "value": 129.5
          },
          {
            "at": 1795607460000,
            "value": 108
          },
          {
            "at": 1795607490000,
            "value": 85.9
          },
          {
            "at": 1795607520000,
            "value": 108.7
          },
          {
            "at": 1795607550000,
            "value": 95.7
          },
          {
            "at": 1795607580000,
            "value": 89.8
          },
          {
            "at": 1795607610000,
            "value": 113.9
          },
          {
            "at": 1795607640000,
            "value": 116.5
          },
          {
            "at": 1795607670000,
            "value": 101.5
          },
          {
            "at": 1795607700000,
            "value": 92.4
          },
          {
            "at": 1795607730000,
            "value": 119.1
          },
          {
            "at": 1795607760000,
            "value": 134.7
          },
          {
            "at": 1795607790000,
            "value": 95.7
          },
          {
            "at": 1795607820000,
            "value": 89.8
          },
          {
            "at": 1795607850000,
            "value": 114.5
          },
          {
            "at": 1795607880000,
            "value": 141.2
          },
          {
            "at": 1795607910000,
            "value": 115.2
          },
          {
            "at": 1795607940000,
            "value": 91.8
          },
          {
            "at": 1795607970000,
            "value": 85.9
          },
          {
            "at": 1795608000000,
            "value": 82
          }
        ]
      },
      {
        "id": "http_requests_per_second",
        "name": "요청 처리량",
        "unit": "req/s",
        "labels": {},
        "latest": 61,
        "points": [
          {
            "at": 1795607100000,
            "value": 41.3
          },
          {
            "at": 1795607130000,
            "value": 52
          },
          {
            "at": 1795607160000,
            "value": 45.3
          },
          {
            "at": 1795607190000,
            "value": 57.2
          },
          {
            "at": 1795607220000,
            "value": 60.4
          },
          {
            "at": 1795607250000,
            "value": 55.2
          },
          {
            "at": 1795607280000,
            "value": 66.8
          },
          {
            "at": 1795607310000,
            "value": 67.7
          },
          {
            "at": 1795607340000,
            "value": 66.5
          },
          {
            "at": 1795607370000,
            "value": 57.5
          },
          {
            "at": 1795607400000,
            "value": 66.2
          },
          {
            "at": 1795607430000,
            "value": 83.6
          },
          {
            "at": 1795607460000,
            "value": 68.3
          },
          {
            "at": 1795607490000,
            "value": 67.1
          },
          {
            "at": 1795607520000,
            "value": 71.4
          },
          {
            "at": 1795607550000,
            "value": 67.1
          },
          {
            "at": 1795607580000,
            "value": 65.9
          },
          {
            "at": 1795607610000,
            "value": 70.9
          },
          {
            "at": 1795607640000,
            "value": 80.7
          },
          {
            "at": 1795607670000,
            "value": 68.3
          },
          {
            "at": 1795607700000,
            "value": 65.6
          },
          {
            "at": 1795607730000,
            "value": 79
          },
          {
            "at": 1795607760000,
            "value": 80.1
          },
          {
            "at": 1795607790000,
            "value": 71.4
          },
          {
            "at": 1795607820000,
            "value": 63
          },
          {
            "at": 1795607850000,
            "value": 75.5
          },
          {
            "at": 1795607880000,
            "value": 88.8
          },
          {
            "at": 1795607910000,
            "value": 71.4
          },
          {
            "at": 1795607940000,
            "value": 69.7
          },
          {
            "at": 1795607970000,
            "value": 61.3
          },
          {
            "at": 1795608000000,
            "value": 61
          }
        ]
      },
      {
        "id": "disk_write_megabytes",
        "name": "디스크 쓰기",
        "unit": "MB/s",
        "labels": {
          "device": "nvme0n1"
        },
        "latest": 4.5,
        "points": [
          {
            "at": 1795607100000,
            "value": 1.8
          },
          {
            "at": 1795607130000,
            "value": 2.5
          },
          {
            "at": 1795607160000,
            "value": 2.7
          },
          {
            "at": 1795607190000,
            "value": 3.6
          },
          {
            "at": 1795607220000,
            "value": 5.2
          },
          {
            "at": 1795607250000,
            "value": 3.7
          },
          {
            "at": 1795607280000,
            "value": 4.5
          },
          {
            "at": 1795607310000,
            "value": 5.8
          },
          {
            "at": 1795607340000,
            "value": 4.9
          },
          {
            "at": 1795607370000,
            "value": 4.8
          },
          {
            "at": 1795607400000,
            "value": 5.2
          },
          {
            "at": 1795607430000,
            "value": 6.8
          },
          {
            "at": 1795607460000,
            "value": 5.9
          },
          {
            "at": 1795607490000,
            "value": 4.9
          },
          {
            "at": 1795607520000,
            "value": 6.7
          },
          {
            "at": 1795607550000,
            "value": 5.3
          },
          {
            "at": 1795607580000,
            "value": 4.4
          },
          {
            "at": 1795607610000,
            "value": 6.3
          },
          {
            "at": 1795607640000,
            "value": 6.8
          },
          {
            "at": 1795607670000,
            "value": 6.3
          },
          {
            "at": 1795607700000,
            "value": 5.1
          },
          {
            "at": 1795607730000,
            "value": 6.2
          },
          {
            "at": 1795607760000,
            "value": 7.5
          },
          {
            "at": 1795607790000,
            "value": 5.5
          },
          {
            "at": 1795607820000,
            "value": 5.6
          },
          {
            "at": 1795607850000,
            "value": 6.5
          },
          {
            "at": 1795607880000,
            "value": 7.5
          },
          {
            "at": 1795607910000,
            "value": 6.3
          },
          {
            "at": 1795607940000,
            "value": 5.3
          },
          {
            "at": 1795607970000,
            "value": 5.3
          },
          {
            "at": 1795608000000,
            "value": 4.5
          }
        ]
      }
    ]
  },
  "lab-01": {
    "source": "demo",
    "collected_at": "2026-11-25T12:00:00Z",
    "limited": false,
    "series": [
      {
        "id": "cpu_usage_active",
        "name": "CPU 사용률",
        "unit": "%",
        "labels": {
          "cpu": "cpu-total"
        },
        "latest": 14,
        "points": [
          {
            "at": 1795607100000,
            "value": 3
          },
          {
            "at": 1795607130000,
            "value": 9.4
          },
          {
            "at": 1795607160000,
            "value": 6.7
          },
          {
            "at": 1795607190000,
            "value": 9.8
          },
          {
            "at": 1795607220000,
            "value": 16
          },
          {
            "at": 1795607250000,
            "value": 10.3
          },
          {
            "at": 1795607280000,
            "value": 17
          },
          {
            "at": 1795607310000,
            "value": 18.2
          },
          {
            "at": 1795607340000,
            "value": 14.6
          },
          {
            "at": 1795607370000,
            "value": 14.5
          },
          {
            "at": 1795607400000,
            "value": 16
          },
          {
            "at": 1795607430000,
            "value": 25.7
          },
          {
            "at": 1795607460000,
            "value": 18.5
          },
          {
            "at": 1795607490000,
            "value": 14.9
          },
          {
            "at": 1795607520000,
            "value": 21.7
          },
          {
            "at": 1795607550000,
            "value": 16.4
          },
          {
            "at": 1795607580000,
            "value": 16.6
          },
          {
            "at": 1795607610000,
            "value": 19.9
          },
          {
            "at": 1795607640000,
            "value": 22
          },
          {
            "at": 1795607670000,
            "value": 20
          },
          {
            "at": 1795607700000,
            "value": 15.7
          },
          {
            "at": 1795607730000,
            "value": 23.3
          },
          {
            "at": 1795607760000,
            "value": 24.7
          },
          {
            "at": 1795607790000,
            "value": 17.2
          },
          {
            "at": 1795607820000,
            "value": 17.3
          },
          {
            "at": 1795607850000,
            "value": 20.8
          },
          {
            "at": 1795607880000,
            "value": 28.4
          },
          {
            "at": 1795607910000,
            "value": 20.2
          },
          {
            "at": 1795607940000,
            "value": 16.3
          },
          {
            "at": 1795607970000,
            "value": 16.4
          },
          {
            "at": 1795608000000,
            "value": 14
          }
        ]
      },
      {
        "id": "mem_used_percent",
        "name": "메모리 사용률",
        "unit": "%",
        "labels": {},
        "latest": 34,
        "points": [
          {
            "at": 1795607100000,
            "value": 31.1
          },
          {
            "at": 1795607130000,
            "value": 32
          },
          {
            "at": 1795607160000,
            "value": 32.4
          },
          {
            "at": 1795607190000,
            "value": 33.5
          },
          {
            "at": 1795607220000,
            "value": 34.3
          },
          {
            "at": 1795607250000,
            "value": 33
          },
          {
            "at": 1795607280000,
            "value": 34
          },
          {
            "at": 1795607310000,
            "value": 35.5
          },
          {
            "at": 1795607340000,
            "value": 34.8
          },
          {
            "at": 1795607370000,
            "value": 33.9
          },
          {
            "at": 1795607400000,
            "value": 34.5
          },
          {
            "at": 1795607430000,
            "value": 36.3
          },
          {
            "at": 1795607460000,
            "value": 35.6
          },
          {
            "at": 1795607490000,
            "value": 34.8
          },
          {
            "at": 1795607520000,
            "value": 35.8
          },
          {
            "at": 1795607550000,
            "value": 34.6
          },
          {
            "at": 1795607580000,
            "value": 33.9
          },
          {
            "at": 1795607610000,
            "value": 36
          },
          {
            "at": 1795607640000,
            "value": 36.7
          },
          {
            "at": 1795607670000,
            "value": 35.4
          },
          {
            "at": 1795607700000,
            "value": 34.4
          },
          {
            "at": 1795607730000,
            "value": 35.7
          },
          {
            "at": 1795607760000,
            "value": 37.2
          },
          {
            "at": 1795607790000,
            "value": 35.4
          },
          {
            "at": 1795607820000,
            "value": 34.7
          },
          {
            "at": 1795607850000,
            "value": 35.8
          },
          {
            "at": 1795607880000,
            "value": 37
          },
          {
            "at": 1795607910000,
            "value": 36
          },
          {
            "at": 1795607940000,
            "value": 35.2
          },
          {
            "at": 1795607970000,
            "value": 34.4
          },
          {
            "at": 1795608000000,
            "value": 34
          }
        ]
      },
      {
        "id": "disk_used_percent",
        "name": "디스크 사용률",
        "unit": "%",
        "labels": {
          "path": "/"
        },
        "latest": 29,
        "points": [
          {
            "at": 1795607100000,
            "value": 27.9
          },
          {
            "at": 1795607130000,
            "value": 28.3
          },
          {
            "at": 1795607160000,
            "value": 28.2
          },
          {
            "at": 1795607190000,
            "value": 28.7
          },
          {
            "at": 1795607220000,
            "value": 29
          },
          {
            "at": 1795607250000,
            "value": 28.6
          },
          {
            "at": 1795607280000,
            "value": 29.1
          },
          {
            "at": 1795607310000,
            "value": 29.3
          },
          {
            "at": 1795607340000,
            "value": 29.1
          },
          {
            "at": 1795607370000,
            "value": 28.9
          },
          {
            "at": 1795607400000,
            "value": 29.2
          },
          {
            "at": 1795607430000,
            "value": 29.9
          },
          {
            "at": 1795607460000,
            "value": 29.4
          },
          {
            "at": 1795607490000,
            "value": 29.2
          },
          {
            "at": 1795607520000,
            "value": 29.6
          },
          {
            "at": 1795607550000,
            "value": 29.2
          },
          {
            "at": 1795607580000,
            "value": 29
          },
          {
            "at": 1795607610000,
            "value": 29.5
          },
          {
            "at": 1795607640000,
            "value": 29.9
          },
          {
            "at": 1795607670000,
            "value": 29.5
          },
          {
            "at": 1795607700000,
            "value": 29.2
          },
          {
            "at": 1795607730000,
            "value": 29.7
          },
          {
            "at": 1795607760000,
            "value": 30
          },
          {
            "at": 1795607790000,
            "value": 29.4
          },
          {
            "at": 1795607820000,
            "value": 29.2
          },
          {
            "at": 1795607850000,
            "value": 29.7
          },
          {
            "at": 1795607880000,
            "value": 30.2
          },
          {
            "at": 1795607910000,
            "value": 29.5
          },
          {
            "at": 1795607940000,
            "value": 29.3
          },
          {
            "at": 1795607970000,
            "value": 29.1
          },
          {
            "at": 1795608000000,
            "value": 29
          }
        ]
      },
      {
        "id": "net_receive_kilobytes",
        "name": "네트워크 수신",
        "unit": "KB/s",
        "labels": {
          "interface": "eth0"
        },
        "latest": 105,
        "points": [
          {
            "at": 1795607100000,
            "value": 57.6
          },
          {
            "at": 1795607130000,
            "value": 78.4
          },
          {
            "at": 1795607160000,
            "value": 76.4
          },
          {
            "at": 1795607190000,
            "value": 99.8
          },
          {
            "at": 1795607220000,
            "value": 103.7
          },
          {
            "at": 1795607250000,
            "value": 88.8
          },
          {
            "at": 1795607280000,
            "value": 111.5
          },
          {
            "at": 1795607310000,
            "value": 126.5
          },
          {
            "at": 1795607340000,
            "value": 120.6
          },
          {
            "at": 1795607370000,
            "value": 97.2
          },
          {
            "at": 1795607400000,
            "value": 113.5
          },
          {
            "at": 1795607430000,
            "value": 149.2
          },
          {
            "at": 1795607460000,
            "value": 127.8
          },
          {
            "at": 1795607490000,
            "value": 121.9
          },
          {
            "at": 1795607520000,
            "value": 128.4
          },
          {
            "at": 1795607550000,
            "value": 115.4
          },
          {
            "at": 1795607580000,
            "value": 109.6
          },
          {
            "at": 1795607610000,
            "value": 133.6
          },
          {
            "at": 1795607640000,
            "value": 152.5
          },
          {
            "at": 1795607670000,
            "value": 121.3
          },
          {
            "at": 1795607700000,
            "value": 112.2
          },
          {
            "at": 1795607730000,
            "value": 138.8
          },
          {
            "at": 1795607760000,
            "value": 154.4
          },
          {
            "at": 1795607790000,
            "value": 131.7
          },
          {
            "at": 1795607820000,
            "value": 109.6
          },
          {
            "at": 1795607850000,
            "value": 134.3
          },
          {
            "at": 1795607880000,
            "value": 160.9
          },
          {
            "at": 1795607910000,
            "value": 134.9
          },
          {
            "at": 1795607940000,
            "value": 127.8
          },
          {
            "at": 1795607970000,
            "value": 105.7
          },
          {
            "at": 1795608000000,
            "value": 105
          }
        ]
      },
      {
        "id": "http_requests_per_second",
        "name": "요청 처리량",
        "unit": "req/s",
        "labels": {},
        "latest": 43,
        "points": [
          {
            "at": 1795607100000,
            "value": 21.8
          },
          {
            "at": 1795607130000,
            "value": 32.6
          },
          {
            "at": 1795607160000,
            "value": 25.9
          },
          {
            "at": 1795607190000,
            "value": 37.8
          },
          {
            "at": 1795607220000,
            "value": 48.2
          },
          {
            "at": 1795607250000,
            "value": 35.8
          },
          {
            "at": 1795607280000,
            "value": 47.4
          },
          {
            "at": 1795607310000,
            "value": 48.2
          },
          {
            "at": 1795607340000,
            "value": 47.1
          },
          {
            "at": 1795607370000,
            "value": 45.3
          },
          {
            "at": 1795607400000,
            "value": 46.8
          },
          {
            "at": 1795607430000,
            "value": 64.2
          },
          {
            "at": 1795607460000,
            "value": 48.8
          },
          {
            "at": 1795607490000,
            "value": 47.6
          },
          {
            "at": 1795607520000,
            "value": 59.2
          },
          {
            "at": 1795607550000,
            "value": 47.6
          },
          {
            "at": 1795607580000,
            "value": 46.5
          },
          {
            "at": 1795607610000,
            "value": 51.4
          },
          {
            "at": 1795607640000,
            "value": 61.3
          },
          {
            "at": 1795607670000,
            "value": 56.1
          },
          {
            "at": 1795607700000,
            "value": 46.2
          },
          {
            "at": 1795607730000,
            "value": 59.5
          },
          {
            "at": 1795607760000,
            "value": 60.7
          },
          {
            "at": 1795607790000,
            "value": 52
          },
          {
            "at": 1795607820000,
            "value": 50.8
          },
          {
            "at": 1795607850000,
            "value": 56.1
          },
          {
            "at": 1795607880000,
            "value": 69.4
          },
          {
            "at": 1795607910000,
            "value": 52
          },
          {
            "at": 1795607940000,
            "value": 50.3
          },
          {
            "at": 1795607970000,
            "value": 49.1
          },
          {
            "at": 1795608000000,
            "value": 43
          }
        ]
      },
      {
        "id": "disk_write_megabytes",
        "name": "디스크 쓰기",
        "unit": "MB/s",
        "labels": {
          "device": "nvme0n1"
        },
        "latest": 3.7,
        "points": [
          {
            "at": 1795607100000,
            "value": 0.8
          },
          {
            "at": 1795607130000,
            "value": 2.5
          },
          {
            "at": 1795607160000,
            "value": 1.7
          },
          {
            "at": 1795607190000,
            "value": 2.6
          },
          {
            "at": 1795607220000,
            "value": 4.2
          },
          {
            "at": 1795607250000,
            "value": 2.7
          },
          {
            "at": 1795607280000,
            "value": 4.5
          },
          {
            "at": 1795607310000,
            "value": 4.8
          },
          {
            "at": 1795607340000,
            "value": 3.9
          },
          {
            "at": 1795607370000,
            "value": 3.8
          },
          {
            "at": 1795607400000,
            "value": 4.2
          },
          {
            "at": 1795607430000,
            "value": 6.8
          },
          {
            "at": 1795607460000,
            "value": 4.9
          },
          {
            "at": 1795607490000,
            "value": 3.9
          },
          {
            "at": 1795607520000,
            "value": 5.7
          },
          {
            "at": 1795607550000,
            "value": 4.3
          },
          {
            "at": 1795607580000,
            "value": 4.4
          },
          {
            "at": 1795607610000,
            "value": 5.3
          },
          {
            "at": 1795607640000,
            "value": 5.8
          },
          {
            "at": 1795607670000,
            "value": 5.3
          },
          {
            "at": 1795607700000,
            "value": 4.1
          },
          {
            "at": 1795607730000,
            "value": 6.2
          },
          {
            "at": 1795607760000,
            "value": 6.5
          },
          {
            "at": 1795607790000,
            "value": 4.5
          },
          {
            "at": 1795607820000,
            "value": 4.6
          },
          {
            "at": 1795607850000,
            "value": 5.5
          },
          {
            "at": 1795607880000,
            "value": 7.5
          },
          {
            "at": 1795607910000,
            "value": 5.3
          },
          {
            "at": 1795607940000,
            "value": 4.3
          },
          {
            "at": 1795607970000,
            "value": 4.3
          },
          {
            "at": 1795608000000,
            "value": 3.7
          }
        ]
      }
    ]
  }
}
$metrics$::jsonb)
ON CONFLICT (fixture_key) DO NOTHING;

COMMIT;
