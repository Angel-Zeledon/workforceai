package postgres

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/directory"
)

// Directory from the identity provider (migration 1230).

type directoryStore struct{ s *Store }

// Directory adapts the Store to directory.Store.
func (s *Store) Directory() directory.Store { return directoryStore{s} }

func (d directoryStore) GetSettings(ctx context.Context, org string) (directory.Settings, error) {
	v, err := one(ctx, d.s, org, func(r scanner) (directory.Settings, error) {
		var x directory.Settings
		err := r.Scan(&x.DepartmentClaim, &x.ManagerClaim, &x.UpdatedBy, &x.UpdatedAt)
		x.UpdatedAt = x.UpdatedAt.UTC()
		return x, err
	}, `SELECT department_claim, manager_claim, updated_by, updated_at FROM directory_settings WHERE org_id=$1`, org)
	if errors.Is(err, pgx.ErrNoRows) {
		return directory.Settings{}, nil
	}
	return v, err
}

func (d directoryStore) PutSettings(ctx context.Context, org string, v directory.Settings) error {
	return d.s.exec(ctx, org, `INSERT INTO directory_settings (org_id, department_claim, manager_claim, updated_by, updated_at)
		VALUES ($1,$2,$3,$4,$5) ON CONFLICT (org_id) DO UPDATE SET department_claim=EXCLUDED.department_claim,
		manager_claim=EXCLUDED.manager_claim, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
		org, v.DepartmentClaim, v.ManagerClaim, v.UpdatedBy, v.UpdatedAt)
}

func scanDirMapping(r scanner) (directory.Mapping, error) {
	var m directory.Mapping
	err := r.Scan(&m.Key, &m.Label, &m.OfficeID, &m.Ignored, &m.UpdatedBy, &m.UpdatedAt)
	m.UpdatedAt = m.UpdatedAt.UTC()
	return m, err
}

const dirMappingCols = `key, label, office_id, ignored, updated_by, updated_at`

func (d directoryStore) ListMappings(ctx context.Context, org string) ([]directory.Mapping, error) {
	return many(ctx, d.s, org, scanDirMapping, `SELECT `+dirMappingCols+` FROM directory_mappings WHERE org_id=$1 ORDER BY key`, org)
}

func (d directoryStore) GetMapping(ctx context.Context, org, key string) (directory.Mapping, bool, error) {
	v, err := one(ctx, d.s, org, scanDirMapping, `SELECT `+dirMappingCols+` FROM directory_mappings WHERE org_id=$1 AND key=$2`, org, key)
	if errors.Is(err, pgx.ErrNoRows) {
		return directory.Mapping{}, false, nil
	}
	return v, err == nil, err
}

func (d directoryStore) PutMapping(ctx context.Context, org string, m directory.Mapping) error {
	return d.s.exec(ctx, org, `INSERT INTO directory_mappings (org_id, key, label, office_id, ignored, updated_by, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT (org_id, key) DO UPDATE SET label=EXCLUDED.label, office_id=EXCLUDED.office_id,
		ignored=EXCLUDED.ignored, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
		org, m.Key, m.Label, m.OfficeID, m.Ignored, m.UpdatedBy, m.UpdatedAt)
}

func (d directoryStore) DeleteMapping(ctx context.Context, org, key string) error {
	return d.s.exec(ctx, org, `DELETE FROM directory_mappings WHERE org_id=$1 AND key=$2`, org, key)
}

const dirPersonCols = `user_id, source, department, dept_key, office_id, review, manager_ref, manager_user_id, updated_at`

func scanDirPerson(r scanner) (directory.Person, error) {
	var p directory.Person
	err := r.Scan(&p.UserID, &p.Source, &p.Department, &p.DeptKey, &p.OfficeID, &p.Review, &p.ManagerRef, &p.ManagerUserID, &p.UpdatedAt)
	p.UpdatedAt = p.UpdatedAt.UTC()
	return p, err
}

func (d directoryStore) GetPerson(ctx context.Context, org, user string) (directory.Person, bool, error) {
	v, err := one(ctx, d.s, org, scanDirPerson, `SELECT `+dirPersonCols+` FROM directory_people WHERE org_id=$1 AND user_id=$2`, org, user)
	if errors.Is(err, pgx.ErrNoRows) {
		return directory.Person{}, false, nil
	}
	return v, err == nil, err
}

func (d directoryStore) PutPerson(ctx context.Context, org string, p directory.Person) error {
	return d.s.exec(ctx, org, `INSERT INTO directory_people (org_id, user_id, source, department, dept_key, office_id, review, manager_ref, manager_user_id, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) ON CONFLICT (org_id, user_id) DO UPDATE SET source=EXCLUDED.source, department=EXCLUDED.department,
		dept_key=EXCLUDED.dept_key, office_id=EXCLUDED.office_id, review=EXCLUDED.review, manager_ref=EXCLUDED.manager_ref,
		manager_user_id=EXCLUDED.manager_user_id, updated_at=EXCLUDED.updated_at`,
		org, p.UserID, p.Source, p.Department, p.DeptKey, p.OfficeID, p.Review, p.ManagerRef, p.ManagerUserID, p.UpdatedAt)
}

func (d directoryStore) DeletePerson(ctx context.Context, org, user string) error {
	return d.s.exec(ctx, org, `DELETE FROM directory_people WHERE org_id=$1 AND user_id=$2`, org, user)
}

func (d directoryStore) ListPeople(ctx context.Context, org string) ([]directory.Person, error) {
	return many(ctx, d.s, org, scanDirPerson, `SELECT `+dirPersonCols+` FROM directory_people WHERE org_id=$1 ORDER BY user_id`, org)
}

func (d directoryStore) Waiting(ctx context.Context, org string) ([]directory.Person, error) {
	return many(ctx, d.s, org, scanDirPerson, `SELECT `+dirPersonCols+` FROM directory_people
		WHERE org_id=$1 AND manager_ref <> '' AND manager_user_id = '' ORDER BY user_id`, org)
}
