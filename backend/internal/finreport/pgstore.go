package finreport

import (
	"context"
	"encoding/json"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/bankstmt"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgMappings remembers the column mapping per bank account (migration 1470). It implements drive.FinMappings.
type PgMappings struct{ DB OrgTx }

func (p *PgMappings) Get(ctx context.Context, org, account, role string) (bankstmt.Mapping, bool) {
	var raw []byte
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT mapping FROM bank_statement_mappings WHERE org_id=$1 AND account_key=$2 AND role=$3`, org, account, role).Scan(&raw)
	})
	var m bankstmt.Mapping
	if err != nil || json.Unmarshal(raw, &m) != nil || len(m.Cols) == 0 {
		return bankstmt.Mapping{}, false
	}
	return m, true
}

func (p *PgMappings) Put(ctx context.Context, org, account, role string, m bankstmt.Mapping) error {
	b, err := json.Marshal(m)
	if err != nil {
		return err
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO bank_statement_mappings (org_id, account_key, role, mapping) VALUES ($1,$2,$3,$4)
			ON CONFLICT (org_id, account_key, role) DO UPDATE SET mapping=EXCLUDED.mapping, updated_at=now()`, org, account, role, b)
		return err
	})
}
