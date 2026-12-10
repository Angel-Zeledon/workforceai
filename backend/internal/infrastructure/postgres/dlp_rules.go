package postgres

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/dlp"
	"aiworkforce/backend/internal/domain"
)

// Data-protection rules (migration 1251).

type dlpRules struct{ s *Store }

// DLPRules adapts the Store to dlp.Store.
func (s *Store) DLPRules() dlp.Store { return dlpRules{s} }

const dlpCols = `id, scope, target_id, direction, detectors, keywords, action, note, created_by, created_at, updated_at`

func scanDLPRule(r scanner) (dlp.Rule, error) {
	var x dlp.Rule
	var dets, kws []byte
	if err := r.Scan(&x.ID, &x.Scope, &x.TargetID, &x.Direction, &dets, &kws, &x.Action, &x.Note, &x.CreatedBy, &x.CreatedAt, &x.UpdatedAt); err != nil {
		return x, err
	}
	unmarshal(dets, &x.Detectors)
	unmarshal(kws, &x.Keywords)
	x.Detectors = strs(x.Detectors)
	x.CreatedAt, x.UpdatedAt = x.CreatedAt.UTC(), x.UpdatedAt.UTC()
	return x, nil
}

func (p dlpRules) ListRules(ctx context.Context, org string) ([]dlp.Rule, error) {
	return many(ctx, p.s, org, scanDLPRule, `SELECT `+dlpCols+` FROM dlp_rules WHERE org_id=$1 ORDER BY created_at, id`, org)
}

func (p dlpRules) GetRule(ctx context.Context, org, id string) (dlp.Rule, bool, error) {
	r, err := one(ctx, p.s, org, scanDLPRule, `SELECT `+dlpCols+` FROM dlp_rules WHERE org_id=$1 AND id=$2`, org, id)
	if errors.Is(err, pgx.ErrNoRows) {
		return dlp.Rule{}, false, nil
	}
	return r, err == nil, err
}

func (p dlpRules) PutRule(ctx context.Context, org string, r dlp.Rule) error {
	return p.s.exec(ctx, org, `INSERT INTO dlp_rules (org_id, `+dlpCols+`) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
		ON CONFLICT (org_id, id) DO UPDATE SET scope=EXCLUDED.scope, target_id=EXCLUDED.target_id, direction=EXCLUDED.direction,
		detectors=EXCLUDED.detectors, keywords=EXCLUDED.keywords, action=EXCLUDED.action, note=EXCLUDED.note, updated_at=EXCLUDED.updated_at`,
		org, r.ID, r.Scope, r.TargetID, r.Direction, jb(strs(r.Detectors)), jb(strs(r.Keywords)), r.Action, r.Note, r.CreatedBy, r.CreatedAt, r.UpdatedAt)
}

func (p dlpRules) DeleteRule(ctx context.Context, org, id string) error {
	tag, err := p.s.execTag(ctx, org, `DELETE FROM dlp_rules WHERE org_id=$1 AND id=$2`, org, id)
	if err == nil && tag.RowsAffected() == 0 {
		return domain.ErrNotFound
	}
	return err
}
