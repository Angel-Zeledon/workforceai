package postgres

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/houserules"
)

// "Cómo trabajamos": the versions of the instructions of the company and of each department (migration 890).

// HouseRules adapts the Store to houserules.Store (the method names are too generic to live on Store itself).
type houseRules struct{ s *Store }

func (s *Store) HouseRules() houserules.Store { return houseRules{s} }

const houseRuleCols = `id, scope, ref, version, body, author_id, author_name, restored_from, created_at`

func scanHouseRule(r scanner) (houserules.Version, error) {
	var v houserules.Version
	err := r.Scan(&v.ID, &v.Scope, &v.Ref, &v.Version, &v.Body, &v.AuthorID, &v.AuthorName, &v.RestoredFrom, &v.CreatedAt)
	v.CreatedAt = v.CreatedAt.UTC()
	return v, err
}

// Append stores v as the next version of its layer. The number is taken inside the insert; two writers racing for the
// same number hit the primary key and the loser retries once with the next one.
func (h houseRules) Append(ctx context.Context, orgID string, v houserules.Version) (houserules.Version, error) {
	var last error
	for i := 0; i < 3; i++ {
		out, err := one(ctx, h.s, orgID, scanHouseRule, `INSERT INTO house_rules_versions
			(org_id, scope, ref, version, id, body, author_id, author_name, restored_from, created_at)
			SELECT $1::text, $2::text, $3::text, COALESCE(MAX(version), 0) + 1, $4::text, $5::text, $6::text, $7::text, $8::int, $9::timestamptz
			FROM house_rules_versions WHERE org_id=$1 AND scope=$2 AND ref=$3
			RETURNING `+houseRuleCols, orgID, v.Scope, v.Ref, v.ID, v.Body, v.AuthorID, v.AuthorName, v.RestoredFrom, v.CreatedAt)
		if err == nil {
			return out, nil
		}
		last = err
	}
	return houserules.Version{}, last
}

// Latest is the current text of a layer (found=false when nothing was written).
func (h houseRules) Latest(ctx context.Context, orgID, scope, ref string) (houserules.Version, bool, error) {
	v, err := one(ctx, h.s, orgID, scanHouseRule, `SELECT `+houseRuleCols+` FROM house_rules_versions
		WHERE org_id=$1 AND scope=$2 AND ref=$3 ORDER BY version DESC LIMIT 1`, orgID, scope, ref)
	if errors.Is(err, pgx.ErrNoRows) {
		return houserules.Version{}, false, nil
	}
	return v, err == nil, err
}

// Get is one version of a layer.
func (h houseRules) Get(ctx context.Context, orgID, scope, ref string, version int) (houserules.Version, bool, error) {
	v, err := one(ctx, h.s, orgID, scanHouseRule, `SELECT `+houseRuleCols+` FROM house_rules_versions
		WHERE org_id=$1 AND scope=$2 AND ref=$3 AND version=$4`, orgID, scope, ref, version)
	if errors.Is(err, pgx.ErrNoRows) {
		return houserules.Version{}, false, nil
	}
	return v, err == nil, err
}

// History lists the versions of a layer, newest first.
func (h houseRules) History(ctx context.Context, orgID, scope, ref string, limit int) ([]houserules.Version, error) {
	return many(ctx, h.s, orgID, scanHouseRule, `SELECT `+houseRuleCols+` FROM house_rules_versions
		WHERE org_id=$1 AND scope=$2 AND ref=$3 ORDER BY version DESC LIMIT $4`, orgID, scope, ref, limit)
}
