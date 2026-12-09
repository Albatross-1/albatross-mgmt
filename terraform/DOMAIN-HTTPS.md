# 도메인과 HTTPS 자동화 (Route 53 + ACM)

`dns_zone_id`와 `public_hostname`을 함께 적으면 Terraform이 아래를 처리합니다. 대상은 `target-v2-amazon`과 `target-v2-ubuntu`입니다.

1. ACM 공개 인증서를 요청하고, DNS 검증 레코드를 만들고, 발급이 끝날 때까지 기다립니다.
2. ALB의 443 리스너가 그 인증서를 쓰도록 연결합니다.
3. `public_hostname` → ALB 별칭(A) 레코드를 만듭니다. 인프라를 삭제 후 다시 만들어도 새 ALB를 자동으로 가리킵니다.

두 값을 적지 않으면 지금까지와 똑같이 동작합니다(자체 서명 인증서 또는 `alb_certificate_arn`).

## 한눈에 보는 구조

팀원마다 자기 도메인(가비아 등 어디서 샀든 상관없음)을 쓰고, 그 도메인의 DNS를 **자기 AWS 계정의 Route 53**이 맡게 합니다.

| 항목 | 누가 | 몇 번 |
|---|---|---|
| 도메인 구입 | 각자 | 처음 1회 |
| 자기 계정에 Route 53 호스팅 영역 만들기 | 각자 | 처음 1회 |
| 도메인 구입처(가비아)에서 네임서버를 Route 53 값 4개로 변경 | 각자 | 처음 1회 |
| 인증서, 검증 레코드, ALB 연결 레코드 | Terraform(인프라 구성 때마다 자동) | 자동 |

호스팅 영역은 **스택 밖에서 만들고 ID만 넘깁니다.** 스택 안에서 만들면 인프라를 삭제할 때 영역이 사라지고, 다시 만들 때 네임서버 4개가 바뀌어 가비아 설정을 또 해야 합니다. 영역을 지우지 않는 한 네임서버 4개는 바뀌지 않으므로, 인프라를 몇 번 다시 만들어도 가비아에 다시 들어갈 일이 없습니다.

## 설정 방법

개인 값이라 Git에 올라가지 않는 `*.auto.tfvars` 파일에 적습니다. 예: `terraform/target-v2-amazon/public-dns.auto.tfvars`

```hcl
dns_zone_id     = "Z0123456789ABCDEFGHIJ"        # 자기 계정 Route 53 호스팅 영역 ID
public_hostname = "amazon.<이름>.example.com"    # 위 영역에 속한 이름
```

- 두 값은 함께 적거나 함께 비워야 합니다. 하나만 적으면 계획 단계에서 오류가 납니다.
- `public_hostname`은 소문자 도메인 이름이어야 하고, 와일드카드(`*`)와 마지막 점은 쓰지 않습니다.
- `alb_certificate_arn`을 함께 적으면 인증서는 그 값을 쓰고, 이 기능은 ALB 연결 레코드만 만듭니다.
- 접속은 `edge_ipv4_cidrs`에 적은 IP에서만 됩니다. 비어 있으면 ALB 접속이 모두 닫힙니다.
- 이 파일은 커밋하지 않습니다. `terraform/.gitignore`의 `*.tfvars` 규칙으로 제외되는지 `git check-ignore -v`로 확인하세요.

## 처음 1회 설정 (각자 도메인)

예시 도메인은 `example.com`입니다. 자기 도메인으로 바꿔서 실행합니다.

### 1. 지금 네임서버 확인

```
curl -s "https://dns.google/resolve?name=example.com&type=NS"
```

- `awsdns`가 보이고 자기 계정에 그 도메인의 영역이 이미 있으면 2·3번을 건너뜁니다.
- `gabia`가 보이면 아래 순서대로 진행합니다.

### 2. 자기 계정에 호스팅 영역 만들기 (한 번만 실행)

```
aws route53 create-hosted-zone --name example.com --caller-reference "zone-$(date +%s)" --query "{ZoneId:HostedZone.Id,NameServers:DelegationSet.NameServers}" --output json
```

- 출력의 `ZoneId`(`/hostedzone/` 뒤의 `Z...` 부분)와 `NameServers` 4개를 메모합니다. 비밀 값이 아닙니다.
- 두 번 실행하면 같은 이름의 영역이 2개 생깁니다. 이미 만들었는지는 `aws route53 list-hosted-zones-by-name --dns-name example.com`으로 확인합니다.
- 영역 1개당 월 약 0.5달러가 나옵니다. 인프라를 삭제해도 이 영역은 지우지 않습니다.

### 3. 가비아에서 네임서버 변경

- 가비아 → My가비아 → 도메인 관리 → 해당 도메인 → 네임서버 설정에서, 기존 가비아 네임서버를 2번에서 나온 4개로 바꿉니다(마지막 점은 빼고 입력).
- 가비아 DNS에 메일 등 다른 레코드를 써 왔다면, 바꾸기 전에 그 레코드를 Route 53 영역에도 만들어 둡니다. 새로 산 도메인이면 신경 쓸 필요 없습니다.
- 반영까지 보통 몇 시간, 길면 하루 이상 걸릴 수 있습니다. 1번 명령에서 `awsdns`가 보이면 반영된 것입니다.

### 4. 개인 입력 파일 작성 후 인프라 구성

`terraform/target-v2-amazon/public-dns.auto.tfvars`:

```hcl
dns_zone_id     = "<2번의 ZoneId>"
public_hostname = "amazon.example.com"
```

`terraform/target-v2-amazon/edge-cidr.auto.tfvars`:

```hcl
edge_ipv4_cidrs = ["<접속할 공인 IP>/32"]
```

- ubuntu 스택은 `terraform/target-v2-ubuntu/`에 같은 파일을 만들고 `public_hostname`만 `ubuntu.example.com`처럼 바꿉니다. 영역 ID는 같은 값을 씁니다.
- 공인 IP는 `curl -s https://checkip.amazonaws.com`으로 확인합니다.
- 웹 콘솔에서 "계획 확인"을 누르면 인증서, 검증 레코드, ALB 레코드, 입력 검사가 **생성**으로 보입니다. 삭제나 교체가 1개라도 있으면 적용하지 않습니다.
- 적용이 끝나면 `curl -sSI https://amazon.example.com`으로 확인합니다.

## 이미 손으로 만든 레코드가 있을 때

`public_edge` 레코드는 `allow_overwrite = true`라서, 같은 이름의 레코드를 손으로 먼저 만들었어도 Terraform이 이어받습니다. 검증 레코드도 같습니다.

## 주의할 점

- 인증서는 ALB에서만 쓰는 무료 공개 인증서(내보내기 불가)이고, ACM이 자동 갱신합니다.
- 인프라를 삭제하면 인증서, 검증 레코드, ALB 연결 레코드도 함께 삭제됩니다. 호스팅 영역은 스택 밖에 있으니 그대로 남습니다.
- 인증서 발급은 보통 1~5분 걸립니다. 네임서버 변경이 아직 반영되지 않았으면 `aws_acm_certificate_validation`이 오래 기다리다 실패합니다. 위 1번을 먼저 확인하세요.
- 다른 계정의 영역 ID를 넣으면 레코드 생성이 권한 오류로 실패합니다. 영역은 인프라를 만드는 같은 AWS 계정의 것이어야 합니다.
- 웹 콘솔의 Terraform 실행기는 `data` 조회를 제한합니다. 그래서 영역을 이름으로 찾지 않고 ID를 변수로 받습니다.

## 문제 해결

| 증상 | 확인 |
|---|---|
| 계획에서 "함께 적거나 둘 다 비워야 합니다" | `public_hostname`과 `dns_zone_id` 중 하나만 적었는지 |
| 인증서 검증이 끝나지 않음 | 도메인 네임서버가 Route 53으로 바뀌었는지(위 1번) |
| `curl`이 `Connection refused` 또는 시간 초과 | `edge_ipv4_cidrs`에 접속하는 IP가 있는지 |
| `Could not resolve host` | 레코드 반영 대기(1~2분) 또는 `public_hostname` 철자 |
| 브라우저가 인증서 경고 | 인증서가 아직 이전 자체 서명인지, 새로 발급된 인증서인지 리스너 확인 |