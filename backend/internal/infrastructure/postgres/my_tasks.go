package postgres

import (
	"context"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/mytasks"
)

// MyTaskStore implements mytasks.Store on Postgres (migration 1420). Every call runs through WithOrgTx, so Row-Level
// Security applies.
type MyTaskStore struct{ S *Store }

var _ mytasks.Store = (*MyTaskStore)(nil)

// MyTasks adapts the Store to mytasks.Store.
func (s *Store) MyTasks() *MyTaskStore { return &MyTaskStore{S: s} }

const myTaskCols = `id, office_id, owner, title, instruction, agent_id, cron, timezone, dest_kind, dest_folder, enabled, paused_reason,
	shared_with, last_run_at, created_at, updated_at`

func scanMyTask(r scanner) (mytasks.Task, error) {
	var t mytasks.Task
	var shared []byte
	if err := r.Scan(&t.ID, &t.OfficeID, &t.Owner, &t.Title, &t.Instruction, &t.AgentID, &t.Cron, &t.Timezone, &t.Destination.Kind,
		&t.Destination.Folder, &t.Enabled, &t.PausedReason, &shared, &t.LastRunAt, &t.CreatedAt, &t.UpdatedAt); err != nil {
		return t, err
	}
	unmarshal(shared, &t.SharedWith)
	t.SharedWith = strs(t.SharedWith)
	t.CreatedAt, t.UpdatedAt = t.CreatedAt.UTC(), t.UpdatedAt.UTC()
	return t, nil
}

// Put inserts or updates. last_run_at is not in the update list: only Touch writes it.
func (p *MyTaskStore) Put(ctx context.Context, org string, t mytasks.Task) error {
	kind := t.Destination.Kind
	if kind == "" {
		kind = mytasks.DestinationChat
	}
	return p.S.exec(ctx, org, `INSERT INTO my_tasks (org_id, `+myTaskCols+`)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17)
		ON CONFLICT (org_id, id) DO UPDATE SET title=EXCLUDED.title, instruction=EXCLUDED.instruction, agent_id=EXCLUDED.agent_id,
			cron=EXCLUDED.cron, timezone=EXCLUDED.timezone, dest_kind=EXCLUDED.dest_kind, dest_folder=EXCLUDED.dest_folder,
			enabled=EXCLUDED.enabled, paused_reason=EXCLUDED.paused_reason, shared_with=EXCLUDED.shared_with, updated_at=EXCLUDED.updated_at`,
		org, t.ID, t.OfficeID, t.Owner, t.Title, t.Instruction, t.AgentID, t.Cron, t.Timezone, kind, t.Destination.Folder, t.Enabled,
		t.PausedReason, jb(strs(t.SharedWith)), t.LastRunAt, t.CreatedAt, t.UpdatedAt)
}

func (p *MyTaskStore) Get(ctx context.Context, org, id string) (mytasks.Task, error) {
	t, err := one(ctx, p.S, org, scanMyTask, `SELECT `+myTaskCols+` FROM my_tasks WHERE org_id=$1 AND id=$2`, org, id)
	return t, mapErr(err)
}

func (p *MyTaskStore) List(ctx context.Context, org string) ([]mytasks.Task, error) {
	return many(ctx, p.S, org, scanMyTask, `SELECT `+myTaskCols+` FROM my_tasks WHERE org_id=$1 ORDER BY created_at, id`, org)
}

func (p *MyTaskStore) Delete(ctx context.Context, org, id string) error {
	tag, err := p.S.execTag(ctx, org, `DELETE FROM my_tasks WHERE org_id=$1 AND id=$2`, org, id)
	if err == nil && tag.RowsAffected() == 0 {
		return domain.ErrNotFound
	}
	return err
}

func (p *MyTaskStore) Touch(ctx context.Context, org, id string, at time.Time) error {
	return p.S.exec(ctx, org, `UPDATE my_tasks SET last_run_at=$3 WHERE org_id=$1 AND id=$2`, org, id, at)
}
