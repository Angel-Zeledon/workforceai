package m365

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
)

// DB is what the Postgres store needs from *postgres.Store: organization-scoped transactions (Row-Level Security) and the
// pool for the one lookup that has no organization yet (a tenant that announced itself).
type DB interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
	Pool() *pgxpool.Pool
}

// PG implements Store on Postgres (migration 1430).
type PG struct{ DB DB }

var _ Store = (*PG)(nil)

const recCols = `org_id, tenant_id, enabled, offices, locale, high_risk_in_app, updated_by, updated_at, verified, verified_at, verified_by`

func scanRec(r pgx.Row) (Record, error) {
	var rec Record
	var offices []byte
	var vat *time.Time
	if err := r.Scan(&rec.OrgID, &rec.TenantID, &rec.Enabled, &offices, &rec.Locale, &rec.HighRiskInApp, &rec.UpdatedBy, &rec.UpdatedAt,
		&rec.Verified, &vat, &rec.VerifiedBy); err != nil {
		return rec, err
	}
	rec.UpdatedAt = rec.UpdatedAt.UTC()
	if vat != nil {
		rec.VerifiedAt = vat.UTC()
	}
	_ = json.Unmarshal(offices, &rec.Offices)
	if rec.Offices == nil {
		rec.Offices = []string{}
	}
	return rec, nil
}

func (p *PG) GetByOrg(ctx context.Context, org string) (Record, bool, error) {
	var rec Record
	found := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		r, err := scanRec(tx.QueryRow(ctx, `SELECT `+recCols+` FROM m365_tenants WHERE org_id=$1`, org))
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		rec, found = r, err == nil
		return err
	})
	return rec, found, err
}

// ByTenant runs in a transaction with no organization that only announces the tenant: the lookup policy then shows that
// single row.
func (p *PG) ByTenant(ctx context.Context, tenant string) (Record, bool, error) {
	tenant = strings.ToLower(strings.TrimSpace(tenant))
	tx, err := p.DB.Pool().Begin(ctx)
	if err != nil {
		return Record{}, false, err
	}
	defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
	if _, err := tx.Exec(ctx, `SELECT set_config('app.m365_tenant', $1, true)`, tenant); err != nil {
		return Record{}, false, err
	}
	rec, err := scanRec(tx.QueryRow(ctx, `SELECT `+recCols+` FROM m365_tenants WHERE tenant_id=$1 AND verified`, tenant))
	if errors.Is(err, pgx.ErrNoRows) {
		return Record{}, false, nil
	}
	return rec, err == nil, err
}

func (p *PG) Put(ctx context.Context, r Record) error {
	r.TenantID = strings.ToLower(strings.TrimSpace(r.TenantID))
	offices, _ := json.Marshal(r.Offices)
	if r.Offices == nil {
		offices = []byte("[]")
	}
	err := p.DB.WithOrgTx(ctx, r.OrgID, func(tx pgx.Tx) error {
		// Is the tenant already PROVEN for another organization? The lookup policy lets this transaction see exactly that row.
		if _, err := tx.Exec(ctx, `SELECT set_config('app.m365_tenant', $1, true)`, r.TenantID); err != nil {
			return err
		}
		var other string
		if err := tx.QueryRow(ctx, `SELECT org_id FROM m365_tenants WHERE tenant_id=$1 AND verified AND org_id<>$2 LIMIT 1`, r.TenantID, r.OrgID).Scan(&other); err == nil {
			return ErrTenantTaken
		} else if !errors.Is(err, pgx.ErrNoRows) {
			return err
		}
		var old string
		if err := tx.QueryRow(ctx, `SELECT tenant_id FROM m365_tenants WHERE org_id=$1`, r.OrgID).Scan(&old); err == nil && old != r.TenantID {
			if _, err := tx.Exec(ctx, `DELETE FROM m365_user_links WHERE org_id=$1`, r.OrgID); err != nil {
				return err
			}
		}
		_, err := tx.Exec(ctx, `INSERT INTO m365_tenants (org_id, tenant_id, enabled, offices, locale, high_risk_in_app, updated_by, updated_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
			ON CONFLICT (org_id) DO UPDATE SET
				verified    = CASE WHEN m365_tenants.tenant_id = EXCLUDED.tenant_id THEN m365_tenants.verified ELSE false END,
				verified_at = CASE WHEN m365_tenants.tenant_id = EXCLUDED.tenant_id THEN m365_tenants.verified_at ELSE NULL END,
				verified_by = CASE WHEN m365_tenants.tenant_id = EXCLUDED.tenant_id THEN m365_tenants.verified_by ELSE '' END,
				tenant_id=EXCLUDED.tenant_id, enabled=EXCLUDED.enabled, offices=EXCLUDED.offices,
				locale=EXCLUDED.locale, high_risk_in_app=EXCLUDED.high_risk_in_app, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
			r.OrgID, r.TenantID, r.Enabled, offices, r.Locale, r.HighRiskInApp, r.UpdatedBy, r.UpdatedAt.UTC())
		return err
	})
	var pe *pgconn.PgError
	if errors.As(err, &pe) && pe.Code == "23505" {
		return ErrTenantTaken
	}
	return err
}

// Verify records the proof. The partial unique index is the last word: two organizations racing to prove the same tenant cannot
// both win.
func (p *PG) Verify(ctx context.Context, org, tenant, by string) error {
	tenant = strings.ToLower(strings.TrimSpace(tenant))
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE m365_tenants SET verified=true, verified_at=now(), verified_by=$3, updated_at=now()
			WHERE org_id=$1 AND tenant_id=$2`, org, tenant, by)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			return ErrNotFound
		}
		return nil
	})
	var pe *pgconn.PgError
	if errors.As(err, &pe) && pe.Code == "23505" {
		return ErrTenantTaken
	}
	return err
}

func (p *PG) Delete(ctx context.Context, org string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		for _, q := range []string{
			`DELETE FROM m365_user_links WHERE org_id=$1`, `DELETE FROM m365_refs WHERE org_id=$1`,
			`DELETE FROM m365_dedupe WHERE org_id=$1`, `DELETE FROM m365_tenants WHERE org_id=$1`,
		} {
			if _, err := tx.Exec(ctx, q, org); err != nil {
				return err
			}
		}
		return nil
	})
}

func (p *PG) GetLink(ctx context.Context, org, tenant, oid string) (string, bool, error) {
	var u string
	found := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		err := tx.QueryRow(ctx, `SELECT user_id FROM m365_user_links WHERE org_id=$1 AND tenant_id=$2 AND aad_oid=$3`,
			org, strings.ToLower(tenant), strings.ToLower(oid)).Scan(&u)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		found = err == nil
		return err
	})
	return u, found, err
}

func (p *PG) PutLink(ctx context.Context, org, tenant, oid, userID string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO m365_user_links (org_id, tenant_id, aad_oid, user_id) VALUES ($1,$2,$3,$4)
			ON CONFLICT (org_id, tenant_id, aad_oid) DO UPDATE SET user_id=EXCLUDED.user_id`,
			org, strings.ToLower(tenant), strings.ToLower(oid), userID)
		return err
	})
}

func (p *PG) DeleteLinksOf(ctx context.Context, org, userID string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM m365_user_links WHERE org_id=$1 AND user_id=$2`, org, userID)
		return err
	})
}

func (p *PG) PutRef(ctx context.Context, r Ref) error {
	return p.DB.WithOrgTx(ctx, r.OrgID, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO m365_refs (org_id, user_id, conversation, service_url, updated_at) VALUES ($1,$2,$3,$4,now())
			ON CONFLICT (org_id, user_id) DO UPDATE SET conversation=EXCLUDED.conversation, service_url=EXCLUDED.service_url, updated_at=now()`,
			r.OrgID, r.UserID, r.Conversation, r.ServiceURL)
		return err
	})
}

func (p *PG) GetRef(ctx context.Context, org, userID string) (Ref, bool, error) {
	r := Ref{OrgID: org, UserID: userID}
	found := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		err := tx.QueryRow(ctx, `SELECT conversation, service_url, updated_at FROM m365_refs WHERE org_id=$1 AND user_id=$2`, org, userID).
			Scan(&r.Conversation, &r.ServiceURL, &r.UpdatedAt)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		found = err == nil
		return err
	})
	return r, found, err
}

func (p *PG) Claim(ctx context.Context, org, k string) (bool, error) {
	claimed := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `INSERT INTO m365_dedupe (org_id, dedupe_key) VALUES ($1,$2) ON CONFLICT DO NOTHING`, org, k)
		claimed = err == nil && tag.RowsAffected() == 1
		return err
	})
	return claimed, err
}
