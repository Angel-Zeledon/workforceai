package postgres

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/application"
)

// JobQueue is application.JobQueue over the durable_jobs table (migration 1371). Every method is one statement; the lease
// clock is the database's.
type JobQueue struct{ S *Store }

var _ application.JobQueue = (*JobQueue)(nil)

func (q *JobQueue) Acquire(ctx context.Context, k application.JobKey, owner string, ttl time.Duration) (bool, error) {
	var got string
	err := q.S.pool.QueryRow(ctx, `INSERT INTO durable_jobs (org_id, kind, ref, owner, lease_until)
		VALUES ($1,$2,$3,$4, now() + make_interval(secs => $5))
		ON CONFLICT (org_id, kind, ref) DO UPDATE SET owner = EXCLUDED.owner, lease_until = EXCLUDED.lease_until, heartbeat_at = now(),
		    attempts = CASE WHEN durable_jobs.owner = EXCLUDED.owner THEN durable_jobs.attempts ELSE durable_jobs.attempts + 1 END
		WHERE durable_jobs.owner = EXCLUDED.owner OR durable_jobs.lease_until <= now()
		RETURNING owner`, k.Org, k.Kind, k.Ref, owner, ttl.Seconds()).Scan(&got)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	return err == nil && got == owner, err
}

func (q *JobQueue) Heartbeat(ctx context.Context, owner string, ttl time.Duration) ([]application.JobKey, error) {
	rows, err := q.S.pool.Query(ctx, `UPDATE durable_jobs SET lease_until = now() + make_interval(secs => $2), heartbeat_at = now()
		WHERE owner = $1 RETURNING org_id, kind, ref`, owner, ttl.Seconds())
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []application.JobKey
	for rows.Next() {
		var k application.JobKey
		if err := rows.Scan(&k.Org, &k.Kind, &k.Ref); err != nil {
			return nil, err
		}
		out = append(out, k)
	}
	return out, rows.Err()
}

func (q *JobQueue) Claim(ctx context.Context, owner string, ttl time.Duration, limit int) ([]application.ClaimedJob, error) {
	rows, err := q.S.pool.Query(ctx, `WITH due AS (
		    SELECT org_id, kind, ref, owner AS prev FROM durable_jobs
		    WHERE lease_until <= now() AND owner <> $1
		    ORDER BY lease_until LIMIT $3 FOR UPDATE SKIP LOCKED)
		UPDATE durable_jobs j SET owner = $1, lease_until = now() + make_interval(secs => $2), heartbeat_at = now(), attempts = j.attempts + 1
		FROM due WHERE j.org_id = due.org_id AND j.kind = due.kind AND j.ref = due.ref
		RETURNING j.org_id, j.kind, j.ref, due.prev, j.attempts`, owner, ttl.Seconds(), limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []application.ClaimedJob
	for rows.Next() {
		var c application.ClaimedJob
		if err := rows.Scan(&c.Org, &c.Kind, &c.Ref, &c.PrevOwner, &c.Attempts); err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	return out, rows.Err()
}

func (q *JobQueue) Complete(ctx context.Context, k application.JobKey, owner string) error {
	_, err := q.S.pool.Exec(ctx, `DELETE FROM durable_jobs WHERE org_id=$1 AND kind=$2 AND ref=$3 AND owner=$4`, k.Org, k.Kind, k.Ref, owner)
	return err
}

func (q *JobQueue) Release(ctx context.Context, k application.JobKey, owner string) error {
	_, err := q.S.pool.Exec(ctx, `UPDATE durable_jobs SET lease_until = now() - interval '1 second', attempts = GREATEST(attempts - 1, 0)
		WHERE org_id=$1 AND kind=$2 AND ref=$3 AND owner=$4`, k.Org, k.Kind, k.Ref, owner)
	return err
}
