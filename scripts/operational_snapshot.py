"""Read a de-identified snapshot of the durable processing queue."""

import json

from backend.db import Database


def main():
    database = Database()
    with database.pool:
        with database.tx() as conn:
            summary = conn.execute('''
                SELECT status, stage, count(*) AS jobs,
                       round(extract(epoch FROM now()-min(created_at))) AS oldest_age_seconds,
                       round(avg(extract(epoch FROM ready_at-created_at))::numeric,2) AS mean_ready_seconds
                FROM documents GROUP BY status,stage ORDER BY status,stage
            ''').fetchall()
            lag = conn.execute('''
                SELECT count(*) FILTER (WHERE status='processing' AND lease_until<now()) AS expired_leases,
                       round(extract(epoch FROM now()-min(next_run) FILTER (
                            WHERE status='queued' AND next_run<=now()))) AS oldest_eligible_seconds
                FROM documents
            ''').fetchone()
    print(json.dumps({'counts': summary, 'lag': lag}, default=str, indent=2))


if __name__ == '__main__':
    main()
