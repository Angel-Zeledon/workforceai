package rollout

import (
	"context"
	"encoding/json"
	"time"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG is the Store on Postgres (migration 1320).
type PG struct{ DB OrgTx }

var _ Store = (*PG)(nil)

const waveCols = `id, seq, name, status, planned_start, criteria, created_by, created_at, started_at, started_by, completed_at`

func (p *PG) Load(ctx context.Context, org string) (State, error) {
	st := State{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+waveCols+` FROM rollout_waves WHERE org_id=$1 ORDER BY seq`, org)
		if err != nil {
			return err
		}
		for rows.Next() {
			var w Wave
			var crit []byte
			if err := rows.Scan(&w.ID, &w.Seq, &w.Name, &w.Status, &w.PlannedStart, &crit, &w.CreatedBy, &w.CreatedAt, &w.StartedAt, &w.StartedBy, &w.CompletedAt); err != nil {
				rows.Close()
				return err
			}
			_ = json.Unmarshal(crit, &w.Criteria)
			st.Waves = append(st.Waves, w)
		}
		rows.Close()
		if err := rows.Err(); err != nil {
			return err
		}
		rows, err = tx.Query(ctx, `SELECT department_id, wave_id, assigned_by, assigned_at FROM rollout_depts WHERE org_id=$1`, org)
		if err != nil {
			return err
		}
		for rows.Next() {
			var a Assignment
			if err := rows.Scan(&a.DeptID, &a.WaveID, &a.By, &a.At); err != nil {
				rows.Close()
				return err
			}
			st.Assignments = append(st.Assignments, a)
		}
		rows.Close()
		if err := rows.Err(); err != nil {
			return err
		}
		rows, err = tx.Query(ctx, `SELECT department_id, item, done, note, set_by, set_at FROM rollout_readiness WHERE org_id=$1`, org)
		if err != nil {
			return err
		}
		for rows.Next() {
			var r Readiness
			if err := rows.Scan(&r.DeptID, &r.Item, &r.Done, &r.Note, &r.By, &r.At); err != nil {
				rows.Close()
				return err
			}
			st.Readiness = append(st.Readiness, r)
		}
		rows.Close()
		if err := rows.Err(); err != nil {
			return err
		}
		rows, err = tx.Query(ctx, `SELECT id, wave_id, kind, reason, override, results, actor, ts FROM rollout_decisions WHERE org_id=$1 ORDER BY ts, id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var d Decision
			var res []byte
			if err := rows.Scan(&d.ID, &d.WaveID, &d.Kind, &d.Reason, &d.Override, &res, &d.Actor, &d.At); err != nil {
				return err
			}
			_ = json.Unmarshal(res, &d.Results)
			st.Decisions = append(st.Decisions, d)
		}
		return rows.Err()
	})
	return st, err
}

func (p *PG) PutWave(ctx context.Context, org string, w Wave) error {
	crit, _ := json.Marshal(w.Criteria)
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO rollout_waves (org_id, id, seq, name, status, planned_start, criteria, created_by, created_at, started_at, started_by, completed_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
			ON CONFLICT (org_id, id) DO UPDATE SET name=EXCLUDED.name, planned_start=EXCLUDED.planned_start, criteria=EXCLUDED.criteria`,
			org, w.ID, w.Seq, w.Name, w.Status, w.PlannedStart, crit, w.CreatedBy, w.CreatedAt, w.StartedAt, w.StartedBy, w.CompletedAt)
		return err
	})
}

func (p *PG) Transition(ctx context.Context, org, from string, w Wave) (bool, error) {
	moved := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE rollout_waves SET status=$4, started_at=$5, started_by=$6, completed_at=$7
			WHERE org_id=$1 AND id=$2 AND status=$3`, org, w.ID, from, w.Status, w.StartedAt, w.StartedBy, w.CompletedAt)
		moved = err == nil && tag.RowsAffected() == 1
		return err
	})
	return moved, err
}

func (p *PG) PutAssignment(ctx context.Context, org string, a Assignment) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO rollout_depts (org_id, department_id, wave_id, assigned_by, assigned_at) VALUES ($1,$2,$3,$4,$5)
			ON CONFLICT (org_id, department_id) DO UPDATE SET wave_id=EXCLUDED.wave_id, assigned_by=EXCLUDED.assigned_by, assigned_at=EXCLUDED.assigned_at`,
			org, a.DeptID, a.WaveID, a.By, a.At)
		return err
	})
}

func (p *PG) DeleteAssignment(ctx context.Context, org, dept string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM rollout_depts WHERE org_id=$1 AND department_id=$2`, org, dept)
		return err
	})
}

func (p *PG) PutReadiness(ctx context.Context, org string, r Readiness) error {
	at := r.At
	if at.IsZero() {
		at = time.Now().UTC()
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO rollout_readiness (org_id, department_id, item, done, note, set_by, set_at) VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, department_id, item) DO UPDATE SET done=EXCLUDED.done, note=EXCLUDED.note, set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`,
			org, r.DeptID, r.Item, r.Done, r.Note, r.By, at)
		return err
	})
}

func (p *PG) AddDecision(ctx context.Context, org string, d Decision) error {
	res, _ := json.Marshal(d.Results)
	if d.Results == nil {
		res = []byte("[]")
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO rollout_decisions (org_id, id, wave_id, kind, reason, override, results, actor, ts) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)`,
			org, d.ID, d.WaveID, d.Kind, d.Reason, d.Override, res, d.Actor, d.At)
		return err
	})
}
