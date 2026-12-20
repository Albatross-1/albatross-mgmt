# Albatross 문서

## 설치와 운영

- [팀 설치 · AWS 연결 · 기존 VM 전환](operations/team-install.md)
- [운영 설정](operations/management.md) · [배포와 롤백](operations/team-deploy.md) · [실습 스택 등록](operations/lifecycle.md)
- [Terraform 스택](../terraform/README.md) · [Ansible 플레이북](../ansible/README.md)

- [CCE 점검 준비](operations/cce-audit.md) · [CCE 일괄 조치](operations/cce-remediation.md)

- [예시 서비스 배포와 DB 복원](../ansible/deployment/README.md) · [서비스 복구](operations/service-recovery.md) · [장애 시연](operations/failover-demo.md)
- [릴리스 게시와 적용](../deploy/releases/README.md) · [관리 VM의 컨테이너와 자동 배포](../deploy/README.md)

## 개발과 설계

- [웹 개발](../web/README.md) · [화면 설계](development/frontend-design.md) · [화면 요구사항](development/web-requirements.md)
- [API 개발](../api/README.md) · [API 동작과 설정](operations/api.md) · [API 요구사항](development/api-requirements.md)
- [관리 DB 사용](../db/README.md) · [DB 스키마](development/db-schema.md) · [DB 요구사항](development/db-requirements.md)

## 이전 구성의 검증 기록

[2026년 12월 장애조치 시험](operations/terraform-failover-2026-12.md)은 모니터링 서버를 두 대 쓰던 시점의 기록입니다. 현재 구성은 [Terraform 안내](../terraform/README.md)에서 확인하세요.
