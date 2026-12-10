package postgres

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/extagents"
)

// ExtAgentStore implements extagents.Store on Postgres (migrations 1120 and 1121). Every call runs through WithOrgTx, so
// Row-Level Security applies.
type ExtAgentStore struct{ S *Store }

var _ extagents.Store = (*ExtAgentStore)(nil)

const extAgentCols = `id, office_id, name, platform, purpose, owner_id, owner_name, endpoint_type, endpoint_url, card_url, tool, auth_kind, auth_header, secret,
	data, actions, skills, status, level, route, registered, self_approved, fingerprint, review_reason, cost_per_call_usd, monthly_cap_usd, cap_mode,
	paused, paused_by, killed, killed_by, killed_at, created_by, submitted_by, submitted_at, decided_by, decided_at, decision_note, created_at, updated_at`

func scanExtAgent(r scanner) (extagents.Agent, error) {
	var a extagents.Agent
	var data, actions, skills []byte
	var killed, sub, dec *time.Time
	if err := r.Scan(&a.ID, &a.OfficeID, &a.Name, &a.Platform, &a.Purpose, &a.OwnerID, &a.OwnerName, &a.EndpointType, &a.EndpointURL, &a.CardURL, &a.Tool, &a.AuthKind,
		&a.AuthHeader, &a.Secret, &data, &actions, &skills, &a.Status, &a.Level, &a.Route, &a.Registered, &a.SelfApproved, &a.Fingerprint, &a.ReviewReason,
		&a.CostPerCallUSD, &a.MonthlyCapUSD, &a.CapMode, &a.Paused, &a.PausedBy, &a.Killed, &a.KilledBy, &killed, &a.CreatedBy, &a.SubmittedBy, &sub,
		&a.DecidedBy, &dec, &a.DecisionNote, &a.CreatedAt, &a.UpdatedAt); err != nil {
		return a, err
	}
	unmarshal(data, &a.Data)
	unmarshal(actions, &a.Actions)
	unmarshal(skills, &a.Skills)
	if a.Data == nil {
		a.Data = []string{}
	}
	if a.Actions == nil {
		a.Actions = []string{}
	}
	if a.Skills == nil {
		a.Skills = []extagents.Skill{}
	}
	if killed != nil {
		a.KilledAt = *killed
	}
	if sub != nil {
		a.SubmittedAt = *sub
	}
	if dec != nil {
		a.DecidedAt = *dec
	}
	return a, nil
}

func (d *ExtAgentStore) GetAgent(ctx context.Context, org, id string) (extagents.Agent, error) {
	a, err := one(ctx, d.S, org, scanExtAgent, `SELECT `+extAgentCols+` FROM external_agents WHERE org_id=$1 AND id=$2`, org, id)
	if err = mapErr(err); errors.Is(err, domain.ErrNotFound) {
		return a, extagents.ErrNotFound
	}
	return a, err
}

func (d *ExtAgentStore) ListAgents(ctx context.Context, org string) ([]extagents.Agent, error) {
	return many(ctx, d.S, org, scanExtAgent, `SELECT `+extAgentCols+` FROM external_agents WHERE org_id=$1 ORDER BY lower(name), id`, org)
}

func (d *ExtAgentStore) PutAgent(ctx context.Context, org string, a extagents.Agent) error {
	return d.S.exec(ctx, org, `INSERT INTO external_agents (org_id, `+extAgentCols+`)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22,$23,$24,$25,$26,$27,$28,$29,$30,$31,$32,$33,$34,$35,$36,$37,$38,$39,$40,$41)
		ON CONFLICT (org_id, id) DO UPDATE SET office_id=EXCLUDED.office_id, name=EXCLUDED.name, platform=EXCLUDED.platform, purpose=EXCLUDED.purpose,
			owner_id=EXCLUDED.owner_id, owner_name=EXCLUDED.owner_name, endpoint_type=EXCLUDED.endpoint_type, endpoint_url=EXCLUDED.endpoint_url,
			card_url=EXCLUDED.card_url, tool=EXCLUDED.tool, auth_kind=EXCLUDED.auth_kind, auth_header=EXCLUDED.auth_header, secret=EXCLUDED.secret,
			data=EXCLUDED.data, actions=EXCLUDED.actions, skills=EXCLUDED.skills, status=EXCLUDED.status, level=EXCLUDED.level, route=EXCLUDED.route,
			registered=EXCLUDED.registered, self_approved=EXCLUDED.self_approved, fingerprint=EXCLUDED.fingerprint, review_reason=EXCLUDED.review_reason,
			cost_per_call_usd=EXCLUDED.cost_per_call_usd, monthly_cap_usd=EXCLUDED.monthly_cap_usd, cap_mode=EXCLUDED.cap_mode,
			paused=EXCLUDED.paused, paused_by=EXCLUDED.paused_by, killed=EXCLUDED.killed, killed_by=EXCLUDED.killed_by, killed_at=EXCLUDED.killed_at,
			submitted_by=EXCLUDED.submitted_by, submitted_at=EXCLUDED.submitted_at, decided_by=EXCLUDED.decided_by, decided_at=EXCLUDED.decided_at,
			decision_note=EXCLUDED.decision_note, updated_at=EXCLUDED.updated_at`,
		org, a.ID, a.OfficeID, a.Name, a.Platform, a.Purpose, a.OwnerID, a.OwnerName, a.EndpointType, a.EndpointURL, a.CardURL, a.Tool, a.AuthKind, a.AuthHeader, a.Secret,
		jb(strs(a.Data)), jb(strs(a.Actions)), jb(skillsOrEmpty(a.Skills)), a.Status, a.Level, a.Route, a.Registered, a.SelfApproved, a.Fingerprint, a.ReviewReason,
		a.CostPerCallUSD, a.MonthlyCapUSD, a.CapMode, a.Paused, a.PausedBy, a.Killed, a.KilledBy, nilTime(a.KilledAt), a.CreatedBy, a.SubmittedBy,
		nilTime(a.SubmittedAt), a.DecidedBy, nilTime(a.DecidedAt), a.DecisionNote, a.CreatedAt, a.UpdatedAt)
}

var _ extagents.NetPolicyStore = (*ExtAgentStore)(nil)

// GetNetPolicy reads the permission to reach the private network (migration 1240); an organization that never set it is off.
func (d *ExtAgentStore) GetNetPolicy(ctx context.Context, org string) (extagents.NetPolicy, error) {
	var p extagents.NetPolicy
	err := d.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var allow, ports []byte
		err := tx.QueryRow(ctx, `SELECT enabled, allow, ports, updated_by, updated_at FROM external_net_policy WHERE org_id=$1`, org).
			Scan(&p.Enabled, &allow, &ports, &p.UpdatedBy, &p.UpdatedAt)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		if err != nil {
			return err
		}
		unmarshal(allow, &p.Allow)
		unmarshal(ports, &p.Ports)
		return nil
	})
	return p, err
}

func (d *ExtAgentStore) PutNetPolicy(ctx context.Context, org string, p extagents.NetPolicy) error {
	if p.Allow == nil {
		p.Allow = []string{}
	}
	if p.Ports == nil {
		p.Ports = []int{}
	}
	return d.S.exec(ctx, org, `INSERT INTO external_net_policy (org_id, enabled, allow, ports, updated_by, updated_at) VALUES ($1,$2,$3,$4,$5,$6)
		ON CONFLICT (org_id) DO UPDATE SET enabled=EXCLUDED.enabled, allow=EXCLUDED.allow, ports=EXCLUDED.ports, updated_by=EXCLUDED.updated_by,
			updated_at=EXCLUDED.updated_at`, org, p.Enabled, jb(p.Allow), jb(p.Ports), p.UpdatedBy, p.UpdatedAt)
}

func skillsOrEmpty(s []extagents.Skill) []extagents.Skill {
	if s == nil {
		return []extagents.Skill{}
	}
	return s
}

const extCallCols = `id, ext_id, office_id, caller, caller_kind, on_behalf_of, caller_office, skill, input, output, status, reason, cost_usd, effect, latency_ms,
	payload, decided_by, decision_note, created_at, finished_at`

func scanExtCall(r scanner) (extagents.Call, error) {
	var c extagents.Call
	var fin *time.Time
	if err := r.Scan(&c.ID, &c.ExtID, &c.OfficeID, &c.Caller, &c.CallerKind, &c.OnBehalfOf, &c.CallerOffice, &c.Skill, &c.Input, &c.Output, &c.Status, &c.Reason,
		&c.CostUSD, &c.Effect, &c.LatencyMS, &c.Payload, &c.DecidedBy, &c.DecisionNote, &c.CreatedAt, &fin); err != nil {
		return c, err
	}
	if fin != nil {
		c.FinishedAt = *fin
	}
	return c, nil
}

func (d *ExtAgentStore) GetCall(ctx context.Context, org, id string) (extagents.Call, error) {
	c, err := one(ctx, d.S, org, scanExtCall, `SELECT `+extCallCols+` FROM external_agent_calls WHERE org_id=$1 AND id=$2`, org, id)
	if err = mapErr(err); errors.Is(err, domain.ErrNotFound) {
		return c, extagents.ErrNotFound
	}
	return c, err
}

func (d *ExtAgentStore) PutCall(ctx context.Context, org string, c extagents.Call) error {
	return d.S.exec(ctx, org, `INSERT INTO external_agent_calls (org_id, `+extCallCols+`)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21)
		ON CONFLICT (org_id, id) DO UPDATE SET output=EXCLUDED.output, status=EXCLUDED.status, reason=EXCLUDED.reason, cost_usd=EXCLUDED.cost_usd,
			latency_ms=EXCLUDED.latency_ms, payload=EXCLUDED.payload, decided_by=EXCLUDED.decided_by, decision_note=EXCLUDED.decision_note,
			finished_at=EXCLUDED.finished_at`,
		org, c.ID, c.ExtID, c.OfficeID, c.Caller, c.CallerKind, c.OnBehalfOf, c.CallerOffice, c.Skill, c.Input, c.Output, c.Status, c.Reason, c.CostUSD, c.Effect,
		c.LatencyMS, c.Payload, c.DecidedBy, c.DecisionNote, c.CreatedAt, nilTime(c.FinishedAt))
}

func (d *ExtAgentStore) ListCalls(ctx context.Context, org, extID string, limit int) ([]extagents.Call, error) {
	if limit <= 0 {
		limit = 100
	}
	return many(ctx, d.S, org, scanExtCall, `SELECT `+extCallCols+` FROM external_agent_calls
		WHERE org_id=$1 AND ($2 = '' OR ext_id=$2) ORDER BY created_at DESC, id DESC LIMIT $3`, org, extID, limit)
}

func (d *ExtAgentStore) ListPending(ctx context.Context, org string) ([]extagents.Call, error) {
	return many(ctx, d.S, org, scanExtCall, `SELECT `+extCallCols+` FROM external_agent_calls WHERE org_id=$1 AND status='pending' ORDER BY created_at DESC, id DESC`, org)
}

func (d *ExtAgentStore) Spend(ctx context.Context, org, extID, officeID string, since time.Time) (float64, error) {
	var sum float64
	err := d.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT COALESCE(SUM(cost_usd), 0) FROM external_agent_calls
			WHERE org_id=$1 AND status='ok' AND created_at >= $2 AND ($3 = '' OR ext_id=$3) AND ($4 = '' OR office_id=$4)`, org, since, extID, officeID).Scan(&sum)
	})
	return sum, err
}
