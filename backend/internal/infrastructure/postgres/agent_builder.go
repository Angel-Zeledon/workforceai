package postgres

import (
	"context"
	"time"

	"aiworkforce/backend/internal/agentbuilder"
	"aiworkforce/backend/internal/domain"
)

// AgentBuilderStore implements agentbuilder.Store on Postgres (migration 1610). Every call runs through WithOrgTx, so
// Row-Level Security applies.
type AgentBuilderStore struct{ S *Store }

var _ agentbuilder.Store = (*AgentBuilderStore)(nil)

const abCols = `id, office_id, origin, status, spec, knowledge, proposed_connections, unmapped, findings, created_by, created_at, updated_at,
	proposed_by, proposed_at, decided_by, decided_at, note, agent_id, previews, preview_cost_micro`

func scanABDraft(r scanner) (agentbuilder.Draft, error) {
	var d agentbuilder.Draft
	var spec, kn, pc, um, fi []byte
	var proposedAt, decidedAt *time.Time
	if err := r.Scan(&d.ID, &d.OfficeID, &d.Origin, &d.Status, &spec, &kn, &pc, &um, &fi, &d.CreatedBy, &d.CreatedAt, &d.UpdatedAt,
		&d.ProposedBy, &proposedAt, &d.DecidedBy, &decidedAt, &d.Note, &d.AgentID, &d.Previews, &d.PreviewCostMicro); err != nil {
		return d, err
	}
	d.ProposedAt, d.DecidedAt = proposedAt, decidedAt
	unmarshal(spec, &d.Spec)
	unmarshal(kn, &d.Knowledge)
	unmarshal(pc, &d.Proposed)
	unmarshal(um, &d.Unmapped)
	unmarshal(fi, &d.Findings)
	if d.Knowledge == nil {
		d.Knowledge = []agentbuilder.KnowledgeItem{}
	}
	if d.Proposed == nil {
		d.Proposed = []agentbuilder.ProposedConnection{}
	}
	if d.Unmapped == nil {
		d.Unmapped = []agentbuilder.Unmapped{}
	}
	if d.Findings == nil {
		d.Findings = []agentbuilder.Finding{}
	}
	return d, nil
}

func (a *AgentBuilderStore) List(ctx context.Context, org, officeID string) ([]agentbuilder.Draft, error) {
	if officeID == "" {
		return many(ctx, a.S, org, scanABDraft, `SELECT `+abCols+` FROM agent_builder_drafts WHERE org_id=$1 ORDER BY created_at DESC, id`, org)
	}
	return many(ctx, a.S, org, scanABDraft, `SELECT `+abCols+` FROM agent_builder_drafts WHERE org_id=$1 AND office_id=$2 ORDER BY created_at DESC, id`, org, officeID)
}

func (a *AgentBuilderStore) Get(ctx context.Context, org, id string) (agentbuilder.Draft, error) {
	d, err := one(ctx, a.S, org, scanABDraft, `SELECT `+abCols+` FROM agent_builder_drafts WHERE org_id=$1 AND id=$2`, org, id)
	return d, mapErr(err)
}

const abUpsert = `INSERT INTO agent_builder_drafts (org_id, id, office_id, origin, status, spec, knowledge, proposed_connections, unmapped, findings,
		created_by, created_at, updated_at, proposed_by, proposed_at, decided_by, decided_at, note, agent_id, previews, preview_cost_micro)
	VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21)
	ON CONFLICT (org_id, id) DO UPDATE SET status=EXCLUDED.status, spec=EXCLUDED.spec, knowledge=EXCLUDED.knowledge,
		proposed_connections=EXCLUDED.proposed_connections, unmapped=EXCLUDED.unmapped, findings=EXCLUDED.findings,
		updated_at=EXCLUDED.updated_at, proposed_by=EXCLUDED.proposed_by, proposed_at=EXCLUDED.proposed_at, decided_by=EXCLUDED.decided_by,
		decided_at=EXCLUDED.decided_at, note=EXCLUDED.note, agent_id=EXCLUDED.agent_id, previews=EXCLUDED.previews, preview_cost_micro=EXCLUDED.preview_cost_micro`

func abArgs(org string, d agentbuilder.Draft) []any {
	return []any{org, d.ID, d.OfficeID, d.Origin, d.Status, jb(d.Spec), jb(d.Knowledge), jb(d.Proposed), jb(d.Unmapped), jb(d.Findings),
		d.CreatedBy, d.CreatedAt, d.UpdatedAt, d.ProposedBy, d.ProposedAt, d.DecidedBy, d.DecidedAt, d.Note, d.AgentID, d.Previews, d.PreviewCostMicro}
}

func (a *AgentBuilderStore) Put(ctx context.Context, org string, d agentbuilder.Draft) error {
	_, err := a.S.execTag(ctx, org, abUpsert, abArgs(org, d)...)
	return err
}

// Transition replaces the draft only while its status is `from`: the update itself is the compare-and-swap.
func (a *AgentBuilderStore) Transition(ctx context.Context, org string, d agentbuilder.Draft, from string) error {
	tag, err := a.S.execTag(ctx, org, `UPDATE agent_builder_drafts SET status=$3, spec=$4, knowledge=$5, proposed_connections=$6, unmapped=$7,
			findings=$8, updated_at=$9, proposed_by=$10, proposed_at=$11, decided_by=$12, decided_at=$13, note=$14, agent_id=$15, previews=$16, preview_cost_micro=$17
		WHERE org_id=$1 AND id=$2 AND status=$18`,
		org, d.ID, d.Status, jb(d.Spec), jb(d.Knowledge), jb(d.Proposed), jb(d.Unmapped), jb(d.Findings), d.UpdatedAt, d.ProposedBy, d.ProposedAt,
		d.DecidedBy, d.DecidedAt, d.Note, d.AgentID, d.Previews, d.PreviewCostMicro, from)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		if _, gerr := a.Get(ctx, org, d.ID); gerr != nil {
			return gerr
		}
		return domain.ErrConflict
	}
	return nil
}
