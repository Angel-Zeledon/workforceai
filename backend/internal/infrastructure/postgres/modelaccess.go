package postgres

import (
	"context"
	"encoding/json"

	"aiworkforce/backend/internal/application"
)

var _ application.DeptModelAccessStore = (*Store)(nil)

// ListDeptModelAccess returns the model rule of each department that has one (migration 1670, RLS by organization). A rule
// that cannot be decoded is an error, never an absent rule: the caller fails closed.
func (s *Store) ListDeptModelAccess(ctx context.Context, orgID string) (map[string]application.ModelAccessRule, error) {
	type row struct {
		office string
		rule   application.ModelAccessRule
	}
	rows, err := many(ctx, s, orgID, func(r scanner) (row, error) {
		var x row
		var models []byte
		if err := r.Scan(&x.office, &x.rule.Mode, &models); err != nil {
			return x, err
		}
		if err := json.Unmarshal(models, &x.rule.Models); err != nil {
			return x, err
		}
		if len(x.rule.Models) == 0 {
			x.rule.Models = nil
		}
		return x, nil
	}, `SELECT office_id, mode, models FROM dept_model_access WHERE org_id=$1`, orgID)
	if err != nil {
		return nil, err
	}
	out := make(map[string]application.ModelAccessRule, len(rows))
	for _, x := range rows {
		out[x.office] = x.rule
	}
	return out, nil
}

// PutDeptModelAccess sets the rule of a department.
func (s *Store) PutDeptModelAccess(ctx context.Context, orgID, officeID string, r application.ModelAccessRule, by string) error {
	models := r.Models
	if models == nil {
		models = []string{}
	}
	raw, err := json.Marshal(models)
	if err != nil {
		return err
	}
	return s.exec(ctx, orgID, `INSERT INTO dept_model_access (org_id, office_id, mode, models, updated_by) VALUES ($1,$2,$3,$4::jsonb,$5)
		ON CONFLICT (org_id, office_id) DO UPDATE SET mode=EXCLUDED.mode, models=EXCLUDED.models, updated_by=EXCLUDED.updated_by, updated_at=now()`,
		orgID, officeID, r.Mode, string(raw), by)
}

// DeleteDeptModelAccess removes the rule of a department (only its branch's rules apply again).
func (s *Store) DeleteDeptModelAccess(ctx context.Context, orgID, officeID string) error {
	return s.exec(ctx, orgID, `DELETE FROM dept_model_access WHERE org_id=$1 AND office_id=$2`, orgID, officeID)
}
