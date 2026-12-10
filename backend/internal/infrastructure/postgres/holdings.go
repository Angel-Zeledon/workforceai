package postgres

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/holding"
)

// Holdings (migration 1281). These tables are not tenant tables (no row-level security): they link companies, and hold no
// company data. Every query is by holding, company or person id.

type holdings struct{ s *Store }

// Holdings adapts the Store to holding.Store.
func (s *Store) Holdings() holding.Store { return holdings{s} }

func (h holdings) notFound(err error, what string) error {
	if errors.Is(err, pgx.ErrNoRows) {
		return fmt.Errorf("%w: %s", domain.ErrNotFound, what)
	}
	return err
}

func (h holdings) CreateHolding(ctx context.Context, x holding.Holding, director string) error {
	tx, err := h.s.Pool().Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
	if _, err := tx.Exec(ctx, `INSERT INTO holdings (id, name, created_by, created_at) VALUES ($1,$2,$3,$4)`, x.ID, x.Name, x.CreatedBy, x.CreatedAt); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO holding_directors (holding_id, user_id, added_by, added_at) VALUES ($1,$2,$3,$4)`, x.ID, director, director, x.CreatedAt); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func (h holdings) GetHolding(ctx context.Context, id string) (holding.Holding, error) {
	var x holding.Holding
	err := h.s.Pool().QueryRow(ctx, `SELECT id, name, created_by, created_at FROM holdings WHERE id=$1`, id).Scan(&x.ID, &x.Name, &x.CreatedBy, &x.CreatedAt)
	x.CreatedAt = x.CreatedAt.UTC()
	return x, h.notFound(err, "holding")
}

func (h holdings) HoldingOfOrg(ctx context.Context, org string) (string, bool, error) {
	var id string
	err := h.s.Pool().QueryRow(ctx, `SELECT holding_id FROM holding_companies WHERE org_id=$1`, org).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", false, nil
	}
	return id, err == nil, err
}

func (h holdings) HoldingsOfDirector(ctx context.Context, user string) ([]holding.Holding, error) {
	rows, err := h.s.Pool().Query(ctx, `SELECT h.id, h.name, h.created_by, h.created_at FROM holdings h
		JOIN holding_directors d ON d.holding_id=h.id WHERE d.user_id=$1 ORDER BY h.created_at, h.id`, user)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []holding.Holding{}
	for rows.Next() {
		var x holding.Holding
		if err := rows.Scan(&x.ID, &x.Name, &x.CreatedBy, &x.CreatedAt); err != nil {
			return nil, err
		}
		x.CreatedAt = x.CreatedAt.UTC()
		out = append(out, x)
	}
	return out, rows.Err()
}

func (h holdings) IsDirector(ctx context.Context, id, user string) (bool, error) {
	var n int
	err := h.s.Pool().QueryRow(ctx, `SELECT count(*) FROM holding_directors WHERE holding_id=$1 AND user_id=$2`, id, user).Scan(&n)
	return n > 0, err
}

func (h holdings) Directors(ctx context.Context, id string) ([]string, error) {
	rows, err := h.s.Pool().Query(ctx, `SELECT user_id FROM holding_directors WHERE holding_id=$1 ORDER BY user_id`, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []string{}
	for rows.Next() {
		var u string
		if err := rows.Scan(&u); err != nil {
			return nil, err
		}
		out = append(out, u)
	}
	return out, rows.Err()
}

func (h holdings) AddDirector(ctx context.Context, id, user, by string, at time.Time) error {
	_, err := h.s.Pool().Exec(ctx, `INSERT INTO holding_directors (holding_id, user_id, added_by, added_at) VALUES ($1,$2,$3,$4)
		ON CONFLICT DO NOTHING`, id, user, by, at)
	var pe *pgconn.PgError
	if errors.As(err, &pe) && pe.Code == "23503" {
		return fmt.Errorf("%w: holding or person", domain.ErrNotFound)
	}
	return err
}

func (h holdings) RemoveDirector(ctx context.Context, id, user string) error {
	tx, err := h.s.Pool().Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
	// lock the rows of the holding so two removals cannot both pass the "at least one" check
	rows, err := tx.Query(ctx, `SELECT user_id FROM holding_directors WHERE holding_id=$1 FOR UPDATE`, id)
	if err != nil {
		return err
	}
	var all []string
	for rows.Next() {
		var u string
		if err := rows.Scan(&u); err != nil {
			rows.Close()
			return err
		}
		all = append(all, u)
	}
	rows.Close()
	found := false
	for _, u := range all {
		found = found || u == user
	}
	if !found {
		return fmt.Errorf("%w: director", domain.ErrNotFound)
	}
	if len(all) <= 1 {
		return fmt.Errorf("%w: a holding keeps at least one director", domain.ErrConflict)
	}
	if _, err := tx.Exec(ctx, `DELETE FROM holding_directors WHERE holding_id=$1 AND user_id=$2`, id, user); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func (h holdings) Companies(ctx context.Context, id string) ([]holding.Company, error) {
	rows, err := h.s.Pool().Query(ctx, `SELECT org_id, joined_by, joined_at FROM holding_companies WHERE holding_id=$1 ORDER BY org_id`, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []holding.Company{}
	for rows.Next() {
		var c holding.Company
		if err := rows.Scan(&c.OrgID, &c.JoinedBy, &c.JoinedAt); err != nil {
			return nil, err
		}
		c.JoinedAt = c.JoinedAt.UTC()
		out = append(out, c)
	}
	return out, rows.Err()
}

func (h holdings) AddCompany(ctx context.Context, id, org, by string, at time.Time) error {
	_, err := h.s.Pool().Exec(ctx, `INSERT INTO holding_companies (holding_id, org_id, joined_by, joined_at) VALUES ($1,$2,$3,$4)`, id, org, by, at)
	var pe *pgconn.PgError
	if errors.As(err, &pe) {
		switch pe.Code {
		case "23505":
			return holding.ErrAlreadyInHolding
		case "23503":
			return fmt.Errorf("%w: holding or company", domain.ErrNotFound)
		}
	}
	return err
}

func (h holdings) RemoveCompany(ctx context.Context, id, org string) error {
	tag, err := h.s.Pool().Exec(ctx, `DELETE FROM holding_companies WHERE holding_id=$1 AND org_id=$2`, id, org)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return fmt.Errorf("%w: company", domain.ErrNotFound)
	}
	return nil
}

func (h holdings) PutCode(ctx context.Context, hash, id, by string, expires, at time.Time) error {
	_, err := h.s.Pool().Exec(ctx, `INSERT INTO holding_join_codes (code_hash, holding_id, created_by, created_at, expires_at) VALUES ($1,$2,$3,$4,$5)`,
		hash, id, by, at, expires)
	return err
}

// RedeemCode is one atomic UPDATE: two companies racing for the same code cannot both win.
func (h holdings) RedeemCode(ctx context.Context, hash, org string, now time.Time) (string, error) {
	var id string
	err := h.s.Pool().QueryRow(ctx, `UPDATE holding_join_codes SET used_at=$3, used_by_org=$2
		WHERE code_hash=$1 AND used_at IS NULL AND expires_at > $3 RETURNING holding_id`, hash, org, now).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", holding.ErrBadCode
	}
	return id, err
}

func (h holdings) PutTemplate(ctx context.Context, t holding.Template) error {
	_, err := h.s.Pool().Exec(ctx, `INSERT INTO holding_templates (id, holding_id, name, body, created_by, created_at) VALUES ($1,$2,$3,$4,$5,$6)`,
		t.ID, t.HoldingID, t.Name, []byte(t.Body), t.CreatedBy, t.CreatedAt)
	return err
}

func scanHoldingTemplate(r pgx.Row, withBody bool) (holding.Template, error) {
	var t holding.Template
	var body []byte
	err := r.Scan(&t.ID, &t.HoldingID, &t.Name, &body, &t.CreatedBy, &t.CreatedAt, &t.RetiredAt)
	t.CreatedAt = t.CreatedAt.UTC()
	if t.RetiredAt != nil {
		u := t.RetiredAt.UTC()
		t.RetiredAt = &u
	}
	if withBody {
		t.Body = json.RawMessage(body)
	}
	return t, err
}

func (h holdings) ListTemplates(ctx context.Context, id string, withBody bool) ([]holding.Template, error) {
	rows, err := h.s.Pool().Query(ctx, `SELECT id, holding_id, name, body, created_by, created_at, retired_at FROM holding_templates
		WHERE holding_id=$1 ORDER BY created_at DESC, id`, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []holding.Template{}
	for rows.Next() {
		t, err := scanHoldingTemplate(rows, withBody)
		if err != nil {
			return nil, err
		}
		out = append(out, t)
	}
	return out, rows.Err()
}

func (h holdings) GetTemplate(ctx context.Context, id string) (holding.Template, error) {
	t, err := scanHoldingTemplate(h.s.Pool().QueryRow(ctx, `SELECT id, holding_id, name, body, created_by, created_at, retired_at FROM holding_templates WHERE id=$1`, id), true)
	return t, h.notFound(err, "template")
}

func (h holdings) RetireTemplate(ctx context.Context, id, tid string, at time.Time) error {
	tag, err := h.s.Pool().Exec(ctx, `UPDATE holding_templates SET retired_at=COALESCE(retired_at,$3) WHERE holding_id=$1 AND id=$2`, id, tid, at)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return fmt.Errorf("%w: template", domain.ErrNotFound)
	}
	return nil
}

func (h holdings) GetPolicy(ctx context.Context, id string) (holding.Policy, error) {
	var p holding.Policy
	var regions []byte
	err := h.s.Pool().QueryRow(ctx, `SELECT zero_retention, data_regions, updated_by, updated_at FROM holding_policy WHERE holding_id=$1`, id).
		Scan(&p.ZeroRetention, &regions, &p.UpdatedBy, &p.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return holding.Policy{DataRegions: []string{}}, nil
	}
	if err != nil {
		return holding.Policy{}, err
	}
	_ = json.Unmarshal(regions, &p.DataRegions)
	if p.DataRegions == nil {
		p.DataRegions = []string{}
	}
	if p.UpdatedAt != nil {
		u := p.UpdatedAt.UTC()
		p.UpdatedAt = &u
	}
	return p, nil
}

func (h holdings) PutPolicy(ctx context.Context, id string, p holding.Policy) error {
	at := time.Now().UTC()
	if p.UpdatedAt != nil {
		at = *p.UpdatedAt
	}
	_, err := h.s.Pool().Exec(ctx, `INSERT INTO holding_policy (holding_id, zero_retention, data_regions, updated_by, updated_at) VALUES ($1,$2,$3,$4,$5)
		ON CONFLICT (holding_id) DO UPDATE SET zero_retention=EXCLUDED.zero_retention, data_regions=EXCLUDED.data_regions,
			updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`, id, p.ZeroRetention, jb(p.DataRegions), p.UpdatedBy, at)
	return err
}
