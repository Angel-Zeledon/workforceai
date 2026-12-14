package gmailaddon

import (
	"context"
	"errors"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
)

// ErrNotFound: no add-on is configured for the organization.
var ErrNotFound = errors.New("gmailaddon: not found")

// Record is the Gmail add-on of one organization: the Google Workspace domain whose people may use it, the OAuth client
// id the add-on's identity tokens are issued for, and the departments whose agents answer in Gmail.
type Record struct {
	OrgID           string
	Enabled         bool
	WorkspaceDomain string   // hd claim: a token of any other Google domain is refused
	ClientID        string   // aud claim: the OAuth client of the add-on's Google Cloud project
	OfficeIDs       []string // departments enabled in Gmail; none listed = nobody is answered
	Locale          string   // es | en | pt
	// Inbound maps a department to its inbound e-mail address (the entry channel of kind e-mail): the panel offers
	// «reenviar a tu agente» with it. Only departments enabled for Gmail are offered.
	Inbound   map[string]string
	UpdatedBy string
	UpdatedAt time.Time
}

// Store persists the add-on settings and the dedupe of actions that create something.
type Store interface {
	Get(ctx context.Context, org string) (Record, bool, error)
	Put(ctx context.Context, r Record) error
	Delete(ctx context.Context, org string) error
	// Claim reserves an action key: it returns the request already created for it ("" when claimed now).
	Claim(ctx context.Context, org, key string) (existing string, claimed bool, err error)
	Done(ctx context.Context, org, key, requestID string) error
}

// MemStore is the in-memory Store.
type MemStore struct {
	mu      sync.Mutex
	recs    map[string]Record
	actions map[string]string
}

func NewMemStore() *MemStore {
	return &MemStore{recs: map[string]Record{}, actions: map[string]string{}}
}

func (m *MemStore) Get(_ context.Context, org string) (Record, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.recs[org]
	return r, ok, nil
}

func (m *MemStore) Put(_ context.Context, r Record) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.recs[r.OrgID] = r
	return nil
}

func (m *MemStore) Delete(_ context.Context, org string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.recs, org)
	for k := range m.actions {
		if len(k) > len(org) && k[:len(org)+1] == org+"\x00" {
			delete(m.actions, k)
		}
	}
	return nil
}

func (m *MemStore) Claim(_ context.Context, org, key string) (string, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "\x00" + key
	if v, ok := m.actions[k]; ok {
		return v, false, nil
	}
	m.actions[k] = ""
	return "", true, nil
}

func (m *MemStore) Done(_ context.Context, org, key, requestID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.actions[org+"\x00"+key] = requestID
	return nil
}

// TxRunner runs fn in a transaction scoped to one organization (Row-Level Security). *postgres.Store implements it.
type TxRunner interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG implements Store on Postgres (migration 1531).
type PG struct{ DB TxRunner }

var _ Store = (*PG)(nil)

func (p *PG) Get(ctx context.Context, org string) (Record, bool, error) {
	r := Record{OrgID: org}
	found := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		err := tx.QueryRow(ctx, `SELECT enabled, workspace_domain, client_id, office_ids, locale, updated_by, updated_at, inbound
			FROM gmail_addon_settings WHERE org_id = $1`, org).
			Scan(&r.Enabled, &r.WorkspaceDomain, &r.ClientID, &r.OfficeIDs, &r.Locale, &r.UpdatedBy, &r.UpdatedAt, &r.Inbound)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		found = err == nil
		return err
	})
	return r, found, err
}

func (p *PG) Put(ctx context.Context, r Record) error {
	ids := r.OfficeIDs
	if ids == nil {
		ids = []string{}
	}
	inb := r.Inbound
	if inb == nil {
		inb = map[string]string{}
	}
	return p.DB.WithOrgTx(ctx, r.OrgID, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO gmail_addon_settings (org_id, enabled, workspace_domain, client_id, office_ids, locale, updated_by, updated_at, inbound)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
			ON CONFLICT (org_id) DO UPDATE SET enabled=EXCLUDED.enabled, workspace_domain=EXCLUDED.workspace_domain, client_id=EXCLUDED.client_id,
				office_ids=EXCLUDED.office_ids, locale=EXCLUDED.locale, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at, inbound=EXCLUDED.inbound`,
			r.OrgID, r.Enabled, r.WorkspaceDomain, r.ClientID, ids, r.Locale, r.UpdatedBy, r.UpdatedAt.UTC(), inb)
		return err
	})
}

func (p *PG) Delete(ctx context.Context, org string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `DELETE FROM gmail_addon_actions WHERE org_id = $1`, org); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, `DELETE FROM gmail_addon_settings WHERE org_id = $1`, org)
		return err
	})
}

func (p *PG) Claim(ctx context.Context, org, key string) (string, bool, error) {
	var existing string
	claimed := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `INSERT INTO gmail_addon_actions (org_id, action_key) VALUES ($1,$2) ON CONFLICT DO NOTHING`, org, key)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 1 {
			claimed = true
			return nil
		}
		return tx.QueryRow(ctx, `SELECT request_id FROM gmail_addon_actions WHERE org_id = $1 AND action_key = $2`, org, key).Scan(&existing)
	})
	return existing, claimed, err
}

func (p *PG) Done(ctx context.Context, org, key, requestID string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE gmail_addon_actions SET request_id = $3 WHERE org_id = $1 AND action_key = $2`, org, key, requestID)
		return err
	})
}
