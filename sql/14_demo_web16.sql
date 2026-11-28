BEGIN;

-- Extend existing dev volumes. Pick the first enrolled Nginx node in the fixture.
WITH target AS (
    SELECT node->>'id' AS id
    FROM albatross_demo.fixture_document AS fixture
    CROSS JOIN LATERAL jsonb_array_elements(fixture.payload->'nodes') WITH ORDINALITY AS nodes(node, position)
    WHERE fixture.fixture_key = 'environment' AND node->>'scan' = 'true'
      AND node->'services' @> '[{"scope": "nginx"}]'::jsonb
    ORDER BY position
    LIMIT 1
)
UPDATE albatross_demo.fixture_document AS fixture
SET payload = jsonb_set(payload, '{audit,web16}', jsonb_build_object('nodeId', target.id) || $web16$
{
  "plan": {
    "file": "/etc/nginx/nginx.conf",
    "directive": "server_tokens off;",
    "edits": 1,
    "before": {"status": "fail", "evidence": "로컬 HTTP 응답의 Server 헤더에 Nginx 버전이 포함되어 있습니다."},
    "message": "Nginx 주 설정에서 server_tokens 변경 1건"
  },
  "afterEvidence": "로컬 HTTP 응답의 Server 헤더에서 Nginx 버전이 제거되었습니다.",
  "otherFindings": [
    {"code": "WEB-20", "label": "SSL/TLS 활성화", "status": "unknown", "assessment": "manual", "evidence": "ALB의 HTTPS 리스너와 TLS 정책을 운영자가 확인합니다."},
    {"code": "WEB-24", "label": "별도의 업로드 경로 사용 및 권한 설정", "status": "unknown", "assessment": "not_applicable", "evidence": "데모 웹 서비스에서 파일 업로드 기능을 사용하지 않습니다."},
    {"code": "WEB-19", "label": "웹 서비스 SSI 사용 제한", "status": "unknown", "assessment": "error", "evidence": "SSI 설정에 대한 점검 응답을 받지 못했습니다."}
  ]
}
$web16$::jsonb)
FROM target
WHERE fixture.fixture_key = 'environment' AND fixture.payload #> '{audit,web16}' IS NULL;

COMMIT;
