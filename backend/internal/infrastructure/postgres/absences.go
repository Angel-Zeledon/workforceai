package postgres

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/absences"
)

// Approval absences: the substitute approver while someone is away (migration 837).

var _ absences.Store = (*Store)(nil)

func scanAbsence(r scanner) (absences.Absence, error) {
	var a absences.Absence
	err := r.Scan(&a.UserID, &a.SubstituteID, &a.From, &a.Until, &a.SetBy, &a.UpdatedAt)
	a.From, a.Until, a.UpdatedAt = a.From.UTC(), a.Until.UTC(), a.UpdatedAt.UTC()
	return a, err
}

const absenceCols = `user_id, substitute_id, from_at, until_at, set_by, updated_at`

// GetAbsence returns the delegation of one person (found=false when there is none).
func (s *Store) GetAbsence(ctx context.Context, orgID, userID string) (absences.Absence, bool, error) {
	a, err := one(ctx, s, orgID, scanAbsence, `SELECT `+absenceCols+` FROM approval_absences WHERE org_id=$1 AND user_id=$2`, orgID, userID)
	if errors.Is(err, pgx.ErrNoRows) {
		return absences.Absence{}, false, nil
	}
	return a, err == nil, err
}

// PutAbsence upserts the delegation of a.UserID.
func (s *Store) PutAbsence(ctx context.Context, orgID string, a absences.Absence) error {
	return s.exec(ctx, orgID, `INSERT INTO approval_absences (org_id, user_id, substitute_id, from_at, until_at, set_by, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,now())
		ON CONFLICT (org_id, user_id) DO UPDATE SET substitute_id=EXCLUDED.substitute_id, from_at=EXCLUDED.from_at,
			until_at=EXCLUDED.until_at, set_by=EXCLUDED.set_by, updated_at=now()`,
		orgID, a.UserID, a.SubstituteID, a.From, a.Until, a.SetBy)
}

// DeleteAbsence removes the delegation of one person (a missing one is not an error).
func (s *Store) DeleteAbsence(ctx context.Context, orgID, userID string) error {
	return s.exec(ctx, orgID, `DELETE FROM approval_absences WHERE org_id=$1 AND user_id=$2`, orgID, userID)
}

// ListAbsences returns every delegation of the organization.
func (s *Store) ListAbsences(ctx context.Context, orgID string) ([]absences.Absence, error) {
	return many(ctx, s, orgID, scanAbsence, `SELECT `+absenceCols+` FROM approval_absences WHERE org_id=$1 ORDER BY user_id`, orgID)
}
