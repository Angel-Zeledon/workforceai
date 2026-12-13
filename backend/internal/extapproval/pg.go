package extapproval

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG is the Ledger and the SigningStore on Postgres (migration 1323).
type PG struct{ DB OrgTx }

var (
	_ Ledger       = (*PG)(nil)
	_ SigningStore = (*PG)(nil)
)

func (p *PG) Claim(ctx context.Context, org, approvalID, key, decision, person string) (Entry, bool, error) {
	var prev Entry
	claimed := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `INSERT INTO ext_approval_decisions (org_id, approval_id, idem_key, decision, person_id) VALUES ($1,$2,$3,$4,$5)
			ON CONFLICT DO NOTHING`, org, approvalID, key, decision, person)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 1 {
			claimed = true
			return nil
		}
		return tx.QueryRow(ctx, `SELECT decision, person_id, decided_at FROM ext_approval_decisions WHERE org_id=$1 AND approval_id=$2 AND idem_key=$3`,
			org, approvalID, key).Scan(&prev.Decision, &prev.Person, &prev.At)
	})
	return prev, claimed, err
}

func (p *PG) Release(ctx context.Context, org, approvalID, key string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM ext_approval_decisions WHERE org_id=$1 AND approval_id=$2 AND idem_key=$3`, org, approvalID, key)
		return err
	})
}

func (p *PG) Get(ctx context.Context, org string) ([]byte, bool, error) {
	var sealed []byte
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT secret_enc FROM ext_approval_signing WHERE org_id=$1`, org).Scan(&sealed)
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, false, nil
	}
	return sealed, err == nil, err
}

func (p *PG) Put(ctx context.Context, org string, sealed []byte, hint, by string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO ext_approval_signing (org_id, secret_enc, hint, created_by) VALUES ($1,$2,$3,$4)
			ON CONFLICT (org_id) DO UPDATE SET secret_enc=EXCLUDED.secret_enc, hint=EXCLUDED.hint, created_by=EXCLUDED.created_by, created_at=now()`,
			org, sealed, hint, by)
		return err
	})
}

func (p *PG) Delete(ctx context.Context, org string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM ext_approval_signing WHERE org_id=$1`, org)
		return err
	})
}
