package membership

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migrations 1310 and 1311). Everything goes through WithOrgTx: RLS applies.
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

const profCols = `user_id, kind, sponsor_id, company, ends_at, notice_at, cleaned_at, updated_by, updated_at`

func scanProfile(row pgx.Row) (Profile, error) {
	var p Profile
	err := row.Scan(&p.UserID, &p.Kind, &p.SponsorID, &p.Company, &p.EndsAt, &p.NoticeAt, &p.CleanedAt, &p.UpdatedBy, &p.UpdatedAt)
	return p, err
}

func (s *PgStore) PutProfile(ctx context.Context, org string, p Profile) error {
	return s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO member_kinds (org_id, user_id, kind, sponsor_id, company, ends_at, updated_by, updated_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
			ON CONFLICT (org_id, user_id) DO UPDATE SET kind=$3, sponsor_id=$4, company=$5, ends_at=$6, updated_by=$7, updated_at=$8,
				notice_at=NULL, cleaned_at=NULL`,
			org, p.UserID, p.Kind, p.SponsorID, p.Company, p.EndsAt, p.UpdatedBy, p.UpdatedAt)
		return err
	})
}

func (s *PgStore) GetProfile(ctx context.Context, org, user string) (Profile, bool, error) {
	var p Profile
	err := s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		p, e = scanProfile(tx.QueryRow(ctx, `SELECT `+profCols+` FROM member_kinds WHERE org_id=$1 AND user_id=$2`, org, user))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Profile{}, false, nil
	}
	return p, err == nil, err
}

func (s *PgStore) ListProfiles(ctx context.Context, org string) ([]Profile, error) {
	out := []Profile{}
	err := s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+profCols+` FROM member_kinds WHERE org_id=$1 ORDER BY user_id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			p, err := scanProfile(rows)
			if err != nil {
				return err
			}
			out = append(out, p)
		}
		return rows.Err()
	})
	return out, err
}

func (s *PgStore) DeleteProfile(ctx context.Context, org, user string) error {
	return s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM member_kinds WHERE org_id=$1 AND user_id=$2`, org, user)
		return err
	})
}

func (s *PgStore) MarkNotice(ctx context.Context, org, user string, at time.Time) error {
	return s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE member_kinds SET notice_at=$3 WHERE org_id=$1 AND user_id=$2`, org, user, at)
		return err
	})
}

func (s *PgStore) MarkCleaned(ctx context.Context, org, user string, at time.Time) error {
	return s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE member_kinds SET cleaned_at=$3 WHERE org_id=$1 AND user_id=$2`, org, user, at)
		return err
	})
}

func (s *PgStore) PutAffiliation(ctx context.Context, org string, a Affiliation) error {
	return s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO secondary_affiliations (org_id, user_id, office_id, role, title, ends_at, created_by, created_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
			ON CONFLICT (org_id, user_id, office_id) DO UPDATE SET role=$4, title=$5, ends_at=$6`,
			org, a.UserID, a.OfficeID, a.Role, a.Title, a.EndsAt, a.CreatedBy, a.CreatedAt)
		return err
	})
}

func (s *PgStore) DeleteAffiliation(ctx context.Context, org, user, office string) error {
	return s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM secondary_affiliations WHERE org_id=$1 AND user_id=$2 AND office_id=$3`, org, user, office)
		return err
	})
}

func (s *PgStore) ListAffiliations(ctx context.Context, org string) ([]Affiliation, error) {
	out := []Affiliation{}
	err := s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT user_id, office_id, role, title, ends_at, created_by, created_at FROM secondary_affiliations
			WHERE org_id=$1 ORDER BY user_id, office_id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var a Affiliation
			if err := rows.Scan(&a.UserID, &a.OfficeID, &a.Role, &a.Title, &a.EndsAt, &a.CreatedBy, &a.CreatedAt); err != nil {
				return err
			}
			out = append(out, a)
		}
		return rows.Err()
	})
	return out, err
}
