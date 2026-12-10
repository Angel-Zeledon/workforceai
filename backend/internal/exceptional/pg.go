package exceptional

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore implements Store on Postgres (migration 1051).
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

const cols = `id, office_id, office_name, requested_by, reason, hours, status, requested_at, decided_by, decided_at, decision_note, expires_at, kind, mode, confidential, legal_basis, approvals`

func scan(row pgx.Row) (Case, error) {
	var c Case
	var ap []byte
	err := row.Scan(&c.ID, &c.OfficeID, &c.OfficeName, &c.RequestedBy, &c.Reason, &c.Hours, &c.Status, &c.RequestedAt, &c.DecidedBy, &c.DecidedAt, &c.Note, &c.ExpiresAt,
		&c.Kind, &c.Mode, &c.Confidential, &c.LegalBasis, &ap)
	c.Approvals = []Approval{}
	if len(ap) > 0 {
		_ = json.Unmarshal(ap, &c.Approvals)
	}
	return c, err
}

func (p *PgStore) Insert(ctx context.Context, org string, c Case) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO exceptional_access (org_id, id, office_id, office_name, requested_by, reason, hours, status, requested_at, kind, mode, confidential, legal_basis, approvals)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)`, org, c.ID, c.OfficeID, c.OfficeName, c.RequestedBy, c.Reason, c.Hours, c.Status, c.RequestedAt,
			c.Kind, c.Mode, c.Confidential, c.LegalBasis, approvalsJSON(c.Approvals))
		return err
	})
}

func (p *PgStore) Get(ctx context.Context, org, id string) (Case, error) {
	var c Case
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var err error
		c, err = scan(tx.QueryRow(ctx, `SELECT `+cols+` FROM exceptional_access WHERE org_id=$1 AND id=$2`, org, id))
		if errors.Is(err, pgx.ErrNoRows) {
			return fmt.Errorf("%w: case %s", domain.ErrNotFound, id)
		}
		return err
	})
	return c, err
}

func approvalsJSON(a []Approval) []byte {
	if a == nil {
		a = []Approval{}
	}
	b, _ := json.Marshal(a)
	return b
}

// update changes a case that is still in status from; prev >= 0 also demands that it still holds prev approvals (two
// people approving at the same time cannot overwrite each other).
func (p *PgStore) update(ctx context.Context, org string, c Case, from string, prev int) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE exceptional_access SET status=$3, decided_by=$4, decided_at=$5, decision_note=$6, expires_at=$7, approvals=$9
			WHERE org_id=$1 AND id=$2 AND status=$8 AND ($10 < 0 OR jsonb_array_length(approvals) = $10)`, org, c.ID, c.Status, c.DecidedBy, c.DecidedAt, c.Note, c.ExpiresAt, from, approvalsJSON(c.Approvals), prev)
		if err == nil && tag.RowsAffected() == 0 {
			return ErrDecided
		}
		return err
	})
}

func (p *PgStore) Decide(ctx context.Context, org string, c Case, prev int) error {
	return p.update(ctx, org, c, StatusPending, prev)
}
func (p *PgStore) Revoke(ctx context.Context, org string, c Case) error {
	return p.update(ctx, org, c, StatusApproved, -1)
}

func (p *PgStore) List(ctx context.Context, org, office string) ([]Case, error) {
	out := []Case{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+cols+` FROM exceptional_access WHERE org_id=$1 AND ($2='' OR office_id=$2)
			ORDER BY requested_at DESC, id DESC LIMIT 500`, org, office)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			c, err := scan(rows)
			if err != nil {
				return err
			}
			out = append(out, c)
		}
		return rows.Err()
	})
	return out, err
}
