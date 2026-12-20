"""워커의 실제 우선순위와 같은 기준으로 아직 시작하지 않은 요청의 순서를 계산한다."""


def queue_positions(connection, ids):
    if not ids:
        return {}
    rows = connection.execute("""
        WITH waiting AS (
            SELECT id, requested_at, 0 AS priority FROM albatross_audit_fix WHERE state='queued'
            UNION ALL
            SELECT id, requested_at, CASE WHEN recheck_code IS NOT NULL THEN 1 ELSE 2 END
            FROM albatross_audit_run WHERE state='queued'
        ), ranked AS (
            SELECT id, row_number() OVER (ORDER BY priority, requested_at, id) AS position FROM waiting
        )
        SELECT * FROM ranked WHERE id = ANY(%s::uuid[])
    """, (ids,))
    return {row["id"]: row["position"] for row in rows}


def show_positions(connection, runs):
    positions = queue_positions(connection, [run.id for run in runs if run.state == "queued"])
    for run in runs:
        run.queue_position = positions.get(run.id)
    return runs
