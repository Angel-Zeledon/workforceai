package postgres

import (
	"context"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
)

// EmployeeTestStore implements employeetest.Store on Postgres (migration 838). Every call runs through WithOrgTx, so
// Row-Level Security applies; the runs are append-only.
type EmployeeTestStore struct{ S *Store }

var _ employeetest.Store = (*EmployeeTestStore)(nil)

const etCaseCols = `id, agent_id, title, prompt, must, must_not, created_by, created_at, updated_at, source, origin_ref`

func scanETCase(r scanner) (employeetest.Case, error) {
	var c employeetest.Case
	err := r.Scan(&c.ID, &c.AgentID, &c.Title, &c.Prompt, &c.Must, &c.MustNot, &c.CreatedBy, &c.CreatedAt, &c.UpdatedAt, &c.Source, &c.OriginRef)
	return c, err
}

const etRunCols = `id, agent_id, status, total, passed, failed, unfinished, score, estimate_usd, cap_usd, cost_usd, results, created_by, created_at, finished_at`

func scanETRun(r scanner) (employeetest.Run, error) {
	var t employeetest.Run
	var results []byte
	if err := r.Scan(&t.ID, &t.AgentID, &t.Status, &t.Total, &t.Passed, &t.Failed, &t.Unfinished, &t.Score, &t.EstimateUSD, &t.CapUSD,
		&t.CostUSD, &results, &t.CreatedBy, &t.CreatedAt, &t.FinishedAt); err != nil {
		return t, err
	}
	unmarshal(results, &t.Results)
	if t.Results == nil {
		t.Results = []employeetest.CaseResult{}
	}
	return t, nil
}

func orDefault(s, d string) string {
	if s == "" {
		return d
	}
	return s
}

func (d *EmployeeTestStore) ListCases(ctx context.Context, org, agentID string) ([]employeetest.Case, error) {
	return many(ctx, d.S, org, scanETCase, `SELECT `+etCaseCols+` FROM employee_test_cases WHERE org_id=$1 AND agent_id=$2 ORDER BY created_at, id`, org, agentID)
}

func (d *EmployeeTestStore) GetCase(ctx context.Context, org, agentID, id string) (employeetest.Case, error) {
	c, err := one(ctx, d.S, org, scanETCase, `SELECT `+etCaseCols+` FROM employee_test_cases WHERE org_id=$1 AND agent_id=$2 AND id=$3`, org, agentID, id)
	return c, mapErr(err)
}

func (d *EmployeeTestStore) PutCase(ctx context.Context, org string, c employeetest.Case) error {
	_, err := d.S.execTag(ctx, org, `INSERT INTO employee_test_cases (org_id, id, agent_id, title, prompt, must, must_not, created_by, created_at, updated_at, source, origin_ref)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
		ON CONFLICT (org_id, id) DO UPDATE SET title=EXCLUDED.title, prompt=EXCLUDED.prompt, must=EXCLUDED.must, must_not=EXCLUDED.must_not, updated_at=EXCLUDED.updated_at`,
		org, c.ID, c.AgentID, c.Title, c.Prompt, c.Must, c.MustNot, c.CreatedBy, c.CreatedAt, c.UpdatedAt, orDefault(c.Source, "written"), c.OriginRef)
	return err
}

func (d *EmployeeTestStore) DeleteCase(ctx context.Context, org, agentID, id string) error {
	tag, err := d.S.execTag(ctx, org, `DELETE FROM employee_test_cases WHERE org_id=$1 AND agent_id=$2 AND id=$3`, org, agentID, id)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return domain.ErrNotFound
	}
	return nil
}

func (d *EmployeeTestStore) AddRun(ctx context.Context, org string, r employeetest.Run) error {
	_, err := d.S.execTag(ctx, org, `INSERT INTO employee_test_runs (org_id, id, agent_id, status, total, passed, failed, unfinished, score,
			estimate_usd, cap_usd, cost_usd, results, created_by, created_at, finished_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16)`,
		org, r.ID, r.AgentID, r.Status, r.Total, r.Passed, r.Failed, r.Unfinished, r.Score, r.EstimateUSD, r.CapUSD, r.CostUSD,
		jb(r.Results), r.CreatedBy, r.CreatedAt, r.FinishedAt)
	return err
}

func (d *EmployeeTestStore) ListRuns(ctx context.Context, org, agentID string, limit int) ([]employeetest.Run, error) {
	if limit <= 0 {
		limit = 100
	}
	return many(ctx, d.S, org, scanETRun, `SELECT `+etRunCols+` FROM employee_test_runs WHERE org_id=$1 AND agent_id=$2
		ORDER BY finished_at DESC, id DESC LIMIT $3`, org, agentID, limit)
}
