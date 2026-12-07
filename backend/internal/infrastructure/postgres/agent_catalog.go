package postgres

import (
	"context"
	"time"

	"aiworkforce/backend/internal/agentcatalog"
)

// AgentCatalogStore implements agentcatalog.Store on Postgres (migration 900). Every call runs through WithOrgTx, so
// Row-Level Security applies.
type AgentCatalogStore struct{ S *Store }

var _ agentcatalog.Store = (*AgentCatalogStore)(nil)

const acCols = `id, source_agent_id, source_role, name, title, summary, office_id, status, fingerprint, test_run_id, test_score,
	test_passed, test_total, test_at, proposed_by, proposed_at, decided_by, decided_at, note, uses, updated_at`

func scanACEntry(r scanner) (agentcatalog.Entry, error) {
	var e agentcatalog.Entry
	var testAt, decidedAt *time.Time
	var uses []byte
	if err := r.Scan(&e.ID, &e.SourceAgentID, &e.SourceRole, &e.Name, &e.Title, &e.Summary, &e.OfficeID, &e.Status, &e.Fingerprint,
		&e.TestRunID, &e.TestScore, &e.TestPassed, &e.TestTotal, &testAt, &e.ProposedBy, &e.ProposedAt, &e.DecidedBy, &decidedAt,
		&e.Note, &uses, &e.UpdatedAt); err != nil {
		return e, err
	}
	if testAt != nil {
		e.TestAt = *testAt
	}
	if decidedAt != nil {
		e.DecidedAt = *decidedAt
	}
	unmarshal(uses, &e.Uses)
	if e.Uses == nil {
		e.Uses = []agentcatalog.Usage{}
	}
	return e, nil
}

func nilTime(t time.Time) *time.Time {
	if t.IsZero() {
		return nil
	}
	return &t
}

func (d *AgentCatalogStore) List(ctx context.Context, org string) ([]agentcatalog.Entry, error) {
	return many(ctx, d.S, org, scanACEntry, `SELECT `+acCols+` FROM agent_catalog_entries WHERE org_id=$1 ORDER BY updated_at DESC, id`, org)
}

func (d *AgentCatalogStore) Get(ctx context.Context, org, id string) (agentcatalog.Entry, error) {
	e, err := one(ctx, d.S, org, scanACEntry, `SELECT `+acCols+` FROM agent_catalog_entries WHERE org_id=$1 AND id=$2`, org, id)
	return e, mapErr(err)
}

func (d *AgentCatalogStore) Put(ctx context.Context, org string, e agentcatalog.Entry) error {
	_, err := d.S.execTag(ctx, org, `INSERT INTO agent_catalog_entries (org_id, id, source_agent_id, source_role, name, title, summary, office_id,
			status, fingerprint, test_run_id, test_score, test_passed, test_total, test_at, proposed_by, proposed_at, decided_by, decided_at,
			note, uses, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22)
		ON CONFLICT (org_id, id) DO UPDATE SET source_role=EXCLUDED.source_role, name=EXCLUDED.name, title=EXCLUDED.title,
			summary=EXCLUDED.summary, status=EXCLUDED.status, fingerprint=EXCLUDED.fingerprint, test_run_id=EXCLUDED.test_run_id,
			test_score=EXCLUDED.test_score, test_passed=EXCLUDED.test_passed, test_total=EXCLUDED.test_total, test_at=EXCLUDED.test_at,
			proposed_by=EXCLUDED.proposed_by, proposed_at=EXCLUDED.proposed_at, decided_by=EXCLUDED.decided_by,
			decided_at=EXCLUDED.decided_at, note=EXCLUDED.note, uses=EXCLUDED.uses, updated_at=EXCLUDED.updated_at`,
		org, e.ID, e.SourceAgentID, e.SourceRole, e.Name, e.Title, e.Summary, e.OfficeID, e.Status, e.Fingerprint, e.TestRunID,
		e.TestScore, e.TestPassed, e.TestTotal, nilTime(e.TestAt), e.ProposedBy, e.ProposedAt, e.DecidedBy, nilTime(e.DecidedAt),
		e.Note, jb(e.Uses), e.UpdatedAt)
	return err
}
