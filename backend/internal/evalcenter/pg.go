package evalcenter

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migration 1260). Everything goes through WithOrgTx: Row-Level Security applies, and
// the runs are append-only for the application role.
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

const setCols = `id, office_id, agent_id, name, description, cases, revision, created_by, updated_by, created_at, updated_at`

func scanSet(row pgx.Row) (Set, error) {
	var s Set
	var cases []byte
	if err := row.Scan(&s.ID, &s.OfficeID, &s.AgentID, &s.Name, &s.Description, &cases, &s.Revision, &s.CreatedBy, &s.UpdatedBy, &s.CreatedAt, &s.UpdatedAt); err != nil {
		return s, err
	}
	_ = json.Unmarshal(cases, &s.Cases)
	if s.Cases == nil {
		s.Cases = []Case{}
	}
	return s, nil
}

func (p *PgStore) ListSets(ctx context.Context, org string) ([]Set, error) {
	out := []Set{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+setCols+` FROM eval_sets WHERE org_id=$1 ORDER BY created_at, id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			s, e := scanSet(rows)
			if e != nil {
				return e
			}
			out = append(out, s)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) GetSet(ctx context.Context, org, id string) (Set, error) {
	var s Set
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		s, e = scanSet(tx.QueryRow(ctx, `SELECT `+setCols+` FROM eval_sets WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Set{}, fmt.Errorf("%w: evaluation set", domain.ErrNotFound)
	}
	return s, err
}

func (p *PgStore) PutSet(ctx context.Context, org string, s Set, rev int) error {
	cases, _ := json.Marshal(s.Cases)
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if rev == 0 {
			_, err := tx.Exec(ctx, `INSERT INTO eval_sets (org_id, id, office_id, agent_id, name, description, cases, revision, created_by, updated_by, created_at, updated_at)
				VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)`, org, s.ID, s.OfficeID, s.AgentID, s.Name, s.Description, cases, s.Revision, s.CreatedBy, s.UpdatedBy, s.CreatedAt, s.UpdatedAt)
			return err
		}
		tag, err := tx.Exec(ctx, `UPDATE eval_sets SET name=$3, description=$4, cases=$5, revision=$6, updated_by=$7, updated_at=$8
			WHERE org_id=$1 AND id=$2 AND revision=$9`, org, s.ID, s.Name, s.Description, cases, s.Revision, s.UpdatedBy, s.UpdatedAt, rev)
		if err == nil && tag.RowsAffected() == 0 {
			return fmt.Errorf("%w: the set was edited by someone else: reload it", domain.ErrConflict)
		}
		return err
	})
}

func (p *PgStore) DeleteSet(ctx context.Context, org, id string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `DELETE FROM eval_sets WHERE org_id=$1 AND id=$2`, org, id)
		if err == nil && tag.RowsAffected() == 0 {
			return fmt.Errorf("%w: evaluation set", domain.ErrNotFound)
		}
		return err
	})
}

const runCols = `id, set_id, set_name, set_revision, set_office, agent_id, version, config_hash, status, total, passed, failed, unfinished, score,
	estimate_usd, cap_usd, cost_usd, results, created_by, created_at, finished_at`

func scanRun(row pgx.Row) (Run, error) {
	var r Run
	var results []byte
	if err := row.Scan(&r.ID, &r.SetID, &r.SetName, &r.SetRevision, &r.SetOffice, &r.AgentID, &r.Version, &r.ConfigHash, &r.Status, &r.Total, &r.Passed,
		&r.Failed, &r.Unfinished, &r.Score, &r.EstimateUSD, &r.CapUSD, &r.CostUSD, &results, &r.CreatedBy, &r.CreatedAt, &r.FinishedAt); err != nil {
		return r, err
	}
	_ = json.Unmarshal(results, &r.Results)
	if r.Results == nil {
		r.Results = []CaseResult{}
	}
	return r, nil
}

func (p *PgStore) AddRun(ctx context.Context, org string, r Run) error {
	results, _ := json.Marshal(r.Results)
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO eval_runs (org_id, id, set_id, set_name, set_revision, set_office, agent_id, version, config_hash, status, total, passed,
				failed, unfinished, score, estimate_usd, cap_usd, cost_usd, results, created_by, created_at, finished_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22)`,
			org, r.ID, r.SetID, r.SetName, r.SetRevision, r.SetOffice, r.AgentID, r.Version, r.ConfigHash, r.Status, r.Total, r.Passed, r.Failed, r.Unfinished,
			r.Score, r.EstimateUSD, r.CapUSD, r.CostUSD, results, r.CreatedBy, r.CreatedAt, r.FinishedAt)
		return err
	})
}

func (p *PgStore) GetRun(ctx context.Context, org, id string) (Run, error) {
	var r Run
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		r, e = scanRun(tx.QueryRow(ctx, `SELECT `+runCols+` FROM eval_runs WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Run{}, fmt.Errorf("%w: evaluation run", domain.ErrNotFound)
	}
	return r, err
}

func (p *PgStore) ListRuns(ctx context.Context, org, agentID, setID string, limit int) ([]Run, error) {
	if limit <= 0 {
		limit = 100
	}
	out := []Run{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+runCols+` FROM eval_runs WHERE org_id=$1 AND ($2='' OR agent_id=$2) AND ($3='' OR set_id=$3)
			ORDER BY finished_at DESC, id DESC LIMIT $4`, org, agentID, setID, limit)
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
