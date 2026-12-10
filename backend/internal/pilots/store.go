package pilots

import (
	"context"
	"encoding/json"
	"errors"
	"slices"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
)

// MemStore keeps the pilots in memory (tests and the demo without Postgres).
type MemStore struct {
	mu     sync.Mutex
	pilots map[string]map[string]Pilot
	rem    map[string]time.Time
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore {
	return &MemStore{pilots: map[string]map[string]Pilot{}, rem: map[string]time.Time{}}
}

var _ Store = (*MemStore)(nil)

func clonePilot(p Pilot) Pilot {
	p.Offices = slices.Clone(p.Offices)
	p.Participants = slices.Clone(p.Participants)
	p.Criteria = slices.Clone(p.Criteria)
	p.Decisions = slices.Clone(p.Decisions)
	return p
}

func (m *MemStore) Get(_ context.Context, org, id string) (Pilot, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	p, ok := m.pilots[org][id]
	if !ok {
		return Pilot{}, ErrNotFound
	}
	return clonePilot(p), nil
}

func (m *MemStore) List(_ context.Context, org string) ([]Pilot, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Pilot{}
	for _, p := range m.pilots[org] {
		out = append(out, clonePilot(p))
	}
	return out, nil
}

func (m *MemStore) Put(_ context.Context, org string, p Pilot) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.pilots[org] == nil {
		m.pilots[org] = map[string]Pilot{}
	}
	m.pilots[org][p.ID] = clonePilot(p)
	return nil
}

func (m *MemStore) Reminded(_ context.Context, org, pilotID, tier string) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	_, ok := m.rem[org+"|"+pilotID+"|"+tier]
	return ok, nil
}

func (m *MemStore) MarkReminded(_ context.Context, org, pilotID, tier string, at time.Time) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "|" + pilotID + "|" + tier
	if _, ok := m.rem[k]; ok {
		return false, nil
	}
	m.rem[k] = at
	return true, nil
}

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore implements Store on Postgres (migration 1242).
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

const pilotCols = `id, name, sponsor_id, sponsor_name, status, to_char(start_date,'YYYY-MM-DD'), to_char(decision_date,'YYYY-MM-DD'), budget_usd, offices, participants,
	criteria, restrict_access, data_handling, keep_days, note, extensions, decisions, created_by, created_at, updated_at, closed_at`

func scanPilot(r pgx.Row) (Pilot, error) {
	var p Pilot
	var offs, parts, crit, dec []byte
	if err := r.Scan(&p.ID, &p.Name, &p.SponsorID, &p.SponsorName, &p.Status, &p.StartDate, &p.DecisionDate, &p.BudgetUSD, &offs, &parts, &crit,
		&p.RestrictAccess, &p.DataHandling, &p.KeepDays, &p.Note, &p.Extensions, &dec, &p.CreatedBy, &p.CreatedAt, &p.UpdatedAt, &p.ClosedAt); err != nil {
		return p, err
	}
	_ = json.Unmarshal(offs, &p.Offices)
	_ = json.Unmarshal(parts, &p.Participants)
	_ = json.Unmarshal(crit, &p.Criteria)
	_ = json.Unmarshal(dec, &p.Decisions)
	if p.Offices == nil {
		p.Offices = []string{}
	}
	if p.Participants == nil {
		p.Participants = []Person{}
	}
	if p.Criteria == nil {
		p.Criteria = []Criterion{}
	}
	if p.Decisions == nil {
		p.Decisions = []Decision{}
	}
	return p, nil
}

func (s *PgStore) Get(ctx context.Context, org, id string) (Pilot, error) {
	var p Pilot
	err := s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var err error
		p, err = scanPilot(tx.QueryRow(ctx, `SELECT `+pilotCols+` FROM pilots WHERE org_id=$1 AND id=$2`, org, id))
		return err
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Pilot{}, ErrNotFound
	}
	return p, err
}

func (s *PgStore) List(ctx context.Context, org string) ([]Pilot, error) {
	out := []Pilot{}
	err := s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+pilotCols+` FROM pilots WHERE org_id=$1 ORDER BY created_at DESC, id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			p, err := scanPilot(rows)
			if err != nil {
				return err
			}
			out = append(out, p)
		}
		return rows.Err()
	})
	return out, err
}

func jsonb(v any) []byte {
	b, err := json.Marshal(v)
	if err != nil {
		return []byte("null")
	}
	return b
}

func (s *PgStore) Put(ctx context.Context, org string, p Pilot) error {
	return s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO pilots (org_id, id, name, sponsor_id, sponsor_name, status, start_date, decision_date, budget_usd, offices, participants, criteria,
			restrict_access, data_handling, keep_days, note, extensions, decisions, created_by, created_at, updated_at, closed_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7::date,$8::date,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22)
			ON CONFLICT (org_id, id) DO UPDATE SET name=EXCLUDED.name, status=EXCLUDED.status, decision_date=EXCLUDED.decision_date, budget_usd=EXCLUDED.budget_usd,
				offices=EXCLUDED.offices, participants=EXCLUDED.participants, criteria=EXCLUDED.criteria, data_handling=EXCLUDED.data_handling,
				keep_days=EXCLUDED.keep_days, note=EXCLUDED.note, extensions=EXCLUDED.extensions, decisions=EXCLUDED.decisions, updated_at=EXCLUDED.updated_at,
				closed_at=EXCLUDED.closed_at`,
			org, p.ID, p.Name, p.SponsorID, p.SponsorName, p.Status, p.StartDate, p.DecisionDate, p.BudgetUSD, jsonb(p.Offices), jsonb(p.Participants), jsonb(p.Criteria),
			p.RestrictAccess, p.DataHandling, p.KeepDays, p.Note, p.Extensions, jsonb(p.Decisions), p.CreatedBy, p.CreatedAt, p.UpdatedAt, p.ClosedAt)
		return err
	})
}

func (s *PgStore) Reminded(ctx context.Context, org, pilotID, tier string) (bool, error) {
	var n int
	err := s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT count(*) FROM pilot_reminders WHERE org_id=$1 AND pilot_id=$2 AND tier=$3`, org, pilotID, tier).Scan(&n)
	})
	return n > 0, err
}

func (s *PgStore) MarkReminded(ctx context.Context, org, pilotID, tier string, at time.Time) (bool, error) {
	first := false
	err := s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `INSERT INTO pilot_reminders (org_id, pilot_id, tier, sent_at) VALUES ($1,$2,$3,$4) ON CONFLICT DO NOTHING`, org, pilotID, tier, at)
		first = err == nil && tag.RowsAffected() == 1
		return err
	})
	return first, err
}
