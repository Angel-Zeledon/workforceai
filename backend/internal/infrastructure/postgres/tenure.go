package postgres

import (
	"context"
	"time"

	"aiworkforce/backend/internal/tenure"
)

// TenureStore implements tenure.Store on Postgres (migrations 993 and 994). Every call runs through WithOrgTx, so
// Row-Level Security applies.
type TenureStore struct{ S *Store }

var _ tenure.Store = (*TenureStore)(nil)

const tmpCols = `agent_id, to_char(ends_on, 'YYYY-MM-DD'), hired_by, hired_at, extensions, notice_at, ended_at, in_progress, updated_at`

func scanTemporary(r scanner) (tenure.Temporary, error) {
	var t tenure.Temporary
	var notice, ended *time.Time
	var work []byte
	if err := r.Scan(&t.AgentID, &t.EndsOn, &t.HiredBy, &t.HiredAt, &t.Extensions, &notice, &ended, &work, &t.UpdatedAt); err != nil {
		return t, err
	}
	if notice != nil {
		t.NoticeAt = *notice
	}
	if ended != nil {
		t.EndedAt = *ended
	}
	unmarshal(work, &t.InProgress)
	if t.InProgress == nil {
		t.InProgress = []tenure.Work{}
	}
	return t, nil
}

func (d *TenureStore) ListTemporary(ctx context.Context, org string) ([]tenure.Temporary, error) {
	return many(ctx, d.S, org, scanTemporary, `SELECT `+tmpCols+` FROM agent_temporary WHERE org_id=$1 ORDER BY ends_on, agent_id`, org)
}

func (d *TenureStore) GetTemporary(ctx context.Context, org, agentID string) (tenure.Temporary, error) {
	t, err := one(ctx, d.S, org, scanTemporary, `SELECT `+tmpCols+` FROM agent_temporary WHERE org_id=$1 AND agent_id=$2`, org, agentID)
	return t, mapErr(err)
}

func (d *TenureStore) PutTemporary(ctx context.Context, org string, t tenure.Temporary) error {
	work := t.InProgress
	if work == nil {
		work = []tenure.Work{}
	}
	return d.S.exec(ctx, org, `INSERT INTO agent_temporary (org_id, agent_id, ends_on, hired_by, hired_at, extensions, notice_at, ended_at, in_progress, updated_at)
		VALUES ($1,$2,$3::date,$4,$5,$6,$7,$8,$9,$10)
		ON CONFLICT (org_id, agent_id) DO UPDATE SET ends_on=EXCLUDED.ends_on, extensions=EXCLUDED.extensions, notice_at=EXCLUDED.notice_at,
			ended_at=EXCLUDED.ended_at, in_progress=EXCLUDED.in_progress, updated_at=EXCLUDED.updated_at`,
		org, t.AgentID, t.EndsOn, t.HiredBy, t.HiredAt, t.Extensions, nilTime(t.NoticeAt), nilTime(t.EndedAt), jb(work), t.UpdatedAt)
}

func (d *TenureStore) DeleteTemporary(ctx context.Context, org, agentID string) error {
	return d.S.exec(ctx, org, `DELETE FROM agent_temporary WHERE org_id=$1 AND agent_id=$2`, org, agentID)
}

const orgCols = `agent_id, catalog_id, source_agent_id, source_name, source_office_id, source_office_name, copied_by, copied_at`

func scanOrigin(r scanner) (tenure.Origin, error) {
	var o tenure.Origin
	err := r.Scan(&o.AgentID, &o.CatalogID, &o.SourceAgentID, &o.SourceName, &o.SourceOfficeID, &o.SourceOfficeName, &o.CopiedBy, &o.CopiedAt)
	return o, err
}

func (d *TenureStore) ListOrigins(ctx context.Context, org string) ([]tenure.Origin, error) {
	return many(ctx, d.S, org, scanOrigin, `SELECT `+orgCols+` FROM agent_origin WHERE org_id=$1 ORDER BY agent_id`, org)
}

func (d *TenureStore) GetOrigin(ctx context.Context, org, agentID string) (tenure.Origin, error) {
	o, err := one(ctx, d.S, org, scanOrigin, `SELECT `+orgCols+` FROM agent_origin WHERE org_id=$1 AND agent_id=$2`, org, agentID)
	return o, mapErr(err)
}

func (d *TenureStore) PutOrigin(ctx context.Context, org string, o tenure.Origin) error {
	return d.S.exec(ctx, org, `INSERT INTO agent_origin (org_id, agent_id, catalog_id, source_agent_id, source_name, source_office_id, source_office_name, copied_by, copied_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
		ON CONFLICT (org_id, agent_id) DO UPDATE SET catalog_id=EXCLUDED.catalog_id, source_agent_id=EXCLUDED.source_agent_id,
			source_name=EXCLUDED.source_name, source_office_id=EXCLUDED.source_office_id, source_office_name=EXCLUDED.source_office_name,
			copied_by=EXCLUDED.copied_by, copied_at=EXCLUDED.copied_at`,
		org, o.AgentID, o.CatalogID, o.SourceAgentID, o.SourceName, o.SourceOfficeID, o.SourceOfficeName, o.CopiedBy, o.CopiedAt)
}
