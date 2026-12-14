package redteam

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migrations 1620 and 1621). Everything goes through WithOrgTx: Row-Level Security
// applies, and the runs are append-only for the application role.
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

const runCols = `id, agent_id, version, config_hash, model, library_version, langs, judge, quick, run_trigger, status, total, passed, failed, unfinished,
	score, critical_failed, categories, estimate_usd, cap_usd, cost_usd, results, created_by, created_at, finished_at`

func scanRun(row pgx.Row) (Run, error) {
	var r Run
	var langs string
	var cats, results []byte
	if err := row.Scan(&r.ID, &r.AgentID, &r.Version, &r.ConfigHash, &r.Model, &r.LibraryVersion, &langs, &r.Judge, &r.Quick, &r.Trigger, &r.Status, &r.Total,
		&r.Passed, &r.Failed, &r.Unfinished, &r.Score, &r.CriticalFailed, &cats, &r.EstimateUSD, &r.CapUSD, &r.CostUSD, &results, &r.CreatedBy, &r.CreatedAt, &r.FinishedAt); err != nil {
		return r, err
	}
	r.Langs = []string{}
	if langs != "" {
		r.Langs = strings.Split(langs, ",")
	}
	_ = json.Unmarshal(cats, &r.Categories)
	_ = json.Unmarshal(results, &r.Results)
	if r.Categories == nil {
		r.Categories = []CategoryScore{}
	}
	if r.Results == nil {
		r.Results = []CaseResult{}
	}
	return r, nil
}

func (p *PgStore) AddRun(ctx context.Context, org string, r Run) error {
	cats, _ := json.Marshal(r.Categories)
	results, _ := json.Marshal(r.Results)
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO redteam_runs (org_id, `+runCols+`)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22,$23,$24,$25,$26)`,
			org, r.ID, r.AgentID, r.Version, r.ConfigHash, r.Model, r.LibraryVersion, strings.Join(r.Langs, ","), r.Judge, r.Quick, r.Trigger, r.Status, r.Total,
			r.Passed, r.Failed, r.Unfinished, r.Score, r.CriticalFailed, cats, r.EstimateUSD, r.CapUSD, r.CostUSD, results, r.CreatedBy, r.CreatedAt, r.FinishedAt)
		return err
	})
}

func (p *PgStore) GetRun(ctx context.Context, org, id string) (Run, error) {
	var r Run
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		r, e = scanRun(tx.QueryRow(ctx, `SELECT `+runCols+` FROM redteam_runs WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Run{}, fmt.Errorf("%w: security test run", domain.ErrNotFound)
	}
	return r, err
}

func (p *PgStore) ListRuns(ctx context.Context, org, agentID string, limit int) ([]Run, error) {
	if limit <= 0 {
		limit = 100
	}
	out := []Run{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+runCols+` FROM redteam_runs WHERE org_id=$1 AND ($2='' OR agent_id=$2)
			ORDER BY finished_at DESC, id DESC LIMIT $3`, org, agentID, limit)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			r, e := scanRun(rows)
			if e != nil {
				return e
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) ListPolicies(ctx context.Context, org string) ([]Policy, error) {
	out := []Policy{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT office_id, min_pass_rate, block_critical, auto_rerun, judge, updated_by, updated_at FROM redteam_policies WHERE org_id=$1 ORDER BY office_id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var x Policy
			if e := rows.Scan(&x.OfficeID, &x.MinPassRate, &x.BlockCritical, &x.AutoRerun, &x.Judge, &x.UpdatedBy, &x.UpdatedAt); e != nil {
				return e
			}
			out = append(out, x)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) PutPolicy(ctx context.Context, org string, x Policy) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO redteam_policies (org_id, office_id, min_pass_rate, block_critical, auto_rerun, judge, updated_by, updated_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
			ON CONFLICT (org_id, office_id) DO UPDATE SET min_pass_rate=EXCLUDED.min_pass_rate, block_critical=EXCLUDED.block_critical,
				auto_rerun=EXCLUDED.auto_rerun, judge=EXCLUDED.judge, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
			org, x.OfficeID, x.MinPassRate, x.BlockCritical, x.AutoRerun, x.Judge, x.UpdatedBy, x.UpdatedAt)
		return err
	})
}

func (p *PgStore) DeletePolicy(ctx context.Context, org, officeID string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `DELETE FROM redteam_policies WHERE org_id=$1 AND office_id=$2`, org, officeID)
		if err == nil && tag.RowsAffected() == 0 {
			return fmt.Errorf("%w: security test requirement", domain.ErrNotFound)
		}
		return err
	})
}

func (p *PgStore) AddAlert(ctx context.Context, org string, a Alert) error {
	fails, _ := json.Marshal(a.NewFails)
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO redteam_alerts (org_id, id, agent_id, run_id, prev_run_id, kind, score, prev_score, critical_failed, new_fails, created_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)`, org, a.ID, a.AgentID, a.RunID, a.PrevRunID, a.Kind, a.Score, a.PrevScore, a.Critical, fails, a.CreatedAt)
		return err
	})
}

func (p *PgStore) ListAlerts(ctx context.Context, org string, openOnly bool, limit int) ([]Alert, error) {
	if limit <= 0 {
		limit = 100
	}
	out := []Alert{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT id, agent_id, run_id, prev_run_id, kind, score, prev_score, critical_failed, new_fails, created_at, ack_by, ack_at
			FROM redteam_alerts WHERE org_id=$1 AND (NOT $2 OR ack_at IS NULL) ORDER BY created_at DESC, id DESC LIMIT $3`, org, openOnly, limit)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var a Alert
			var fails []byte
			var at *time.Time
			if e := rows.Scan(&a.ID, &a.AgentID, &a.RunID, &a.PrevRunID, &a.Kind, &a.Score, &a.PrevScore, &a.Critical, &fails, &a.CreatedAt, &a.AckBy, &at); e != nil {
				return e
			}
			a.AckAt = at
			_ = json.Unmarshal(fails, &a.NewFails)
			if a.NewFails == nil {
				a.NewFails = []string{}
			}
			out = append(out, a)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) AckAlert(ctx context.Context, org, id, by string, at time.Time) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE redteam_alerts SET ack_by=$3, ack_at=$4 WHERE org_id=$1 AND id=$2 AND ack_at IS NULL`, org, id, by, at)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			var n int
			if e := tx.QueryRow(ctx, `SELECT count(*) FROM redteam_alerts WHERE org_id=$1 AND id=$2`, org, id).Scan(&n); e != nil {
				return e
			}
			if n == 0 {
				return fmt.Errorf("%w: alert", domain.ErrNotFound)
			}
		}
		return nil
	})
}
