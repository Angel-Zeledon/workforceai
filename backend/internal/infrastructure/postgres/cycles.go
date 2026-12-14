package postgres

import (
	"context"
	"time"

	"aiworkforce/backend/internal/cycles"
	"aiworkforce/backend/internal/domain"
)

// CycleStore implements cycles.Store on Postgres (migration 1450). Every call runs through WithOrgTx, so Row-Level
// Security applies.
type CycleStore struct{ S *Store }

var _ cycles.Store = (*CycleStore)(nil)

// Cycles adapts the Store to cycles.Store.
func (s *Store) Cycles() *CycleStore { return &CycleStore{S: s} }

const cycleSettingsCols = `office_id, country, region, timezone, profession, extra, updated_by, updated_at`

func scanCycleSettings(r scanner) (cycles.Settings, error) {
	var s cycles.Settings
	var extra []byte
	if err := r.Scan(&s.OfficeID, &s.Country, &s.Region, &s.Timezone, &s.Profession, &extra, &s.UpdatedBy, &s.UpdatedAt); err != nil {
		return s, err
	}
	unmarshal(extra, &s.Extra)
	s.UpdatedAt = s.UpdatedAt.UTC()
	return s, nil
}

func (p *CycleStore) GetSettings(ctx context.Context, org, office string) (cycles.Settings, bool, error) {
	s, err := one(ctx, p.S, org, scanCycleSettings, `SELECT `+cycleSettingsCols+` FROM cycle_settings WHERE org_id=$1 AND office_id=$2`, org, office)
	if mapErr(err) == domain.ErrNotFound {
		return cycles.Settings{}, false, nil
	}
	return s, err == nil, err
}

func (p *CycleStore) PutSettings(ctx context.Context, org string, s cycles.Settings) error {
	if s.Extra == nil {
		s.Extra = []cycles.Extra{}
	}
	if s.UpdatedAt.IsZero() {
		s.UpdatedAt = time.Now().UTC()
	}
	return p.S.exec(ctx, org, `INSERT INTO cycle_settings (org_id, `+cycleSettingsCols+`) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
		ON CONFLICT (org_id, office_id) DO UPDATE SET country=EXCLUDED.country, region=EXCLUDED.region, timezone=EXCLUDED.timezone,
		profession=EXCLUDED.profession, extra=EXCLUDED.extra, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
		org, s.OfficeID, s.Country, s.Region, s.Timezone, s.Profession, jb(s.Extra), s.UpdatedBy, s.UpdatedAt)
}

const cycleActCols = `id, office_id, event_id, trigger_id, agent_role, rule, profession, locale, created_by, created_at`

func scanCycleAct(r scanner) (cycles.Activation, error) {
	var a cycles.Activation
	var rule []byte
	if err := r.Scan(&a.ID, &a.OfficeID, &a.EventID, &a.TriggerID, &a.AgentRole, &rule, &a.Profession, &a.Locale, &a.CreatedBy, &a.CreatedAt); err != nil {
		return a, err
	}
	unmarshal(rule, &a.Rule)
	a.CreatedAt = a.CreatedAt.UTC()
	return a, nil
}

func (p *CycleStore) ListActivations(ctx context.Context, org, office string) ([]cycles.Activation, error) {
	return many(ctx, p.S, org, scanCycleAct, `SELECT `+cycleActCols+` FROM cycle_activations
		WHERE org_id=$1 AND ($2='' OR office_id=$2) ORDER BY created_at, event_id`, org, office)
}

func (p *CycleStore) GetActivation(ctx context.Context, org, office, eventID string) (cycles.Activation, bool, error) {
	a, err := one(ctx, p.S, org, scanCycleAct, `SELECT `+cycleActCols+` FROM cycle_activations WHERE org_id=$1 AND office_id=$2 AND event_id=$3`, org, office, eventID)
	if mapErr(err) == domain.ErrNotFound {
		return cycles.Activation{}, false, nil
	}
	return a, err == nil, err
}

func (p *CycleStore) ActivationByTrigger(ctx context.Context, org, triggerID string) (cycles.Activation, bool, error) {
	a, err := one(ctx, p.S, org, scanCycleAct, `SELECT `+cycleActCols+` FROM cycle_activations WHERE org_id=$1 AND trigger_id=$2`, org, triggerID)
	if mapErr(err) == domain.ErrNotFound {
		return cycles.Activation{}, false, nil
	}
	return a, err == nil, err
}

func (p *CycleStore) PutActivation(ctx context.Context, org string, a cycles.Activation) error {
	if a.Locale == "" {
		a.Locale = "es"
	}
	return p.S.exec(ctx, org, `INSERT INTO cycle_activations (org_id, `+cycleActCols+`) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
		ON CONFLICT (org_id, office_id, event_id) DO UPDATE SET id=EXCLUDED.id, trigger_id=EXCLUDED.trigger_id, agent_role=EXCLUDED.agent_role,
		rule=EXCLUDED.rule, profession=EXCLUDED.profession, locale=EXCLUDED.locale`,
		org, a.ID, a.OfficeID, a.EventID, a.TriggerID, a.AgentRole, jb(a.Rule), a.Profession, a.Locale, a.CreatedBy, a.CreatedAt)
}

func (p *CycleStore) DeleteActivation(ctx context.Context, org, office, eventID string) error {
	return p.S.exec(ctx, org, `DELETE FROM cycle_activations WHERE org_id=$1 AND office_id=$2 AND event_id=$3`, org, office, eventID)
}
