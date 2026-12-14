package postgres

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/docassets"
)

// DocAssetsStore keeps the clause playbooks (migration 1400) and the PowerPoint templates (migration 1401).
type DocAssetsStore struct{ S *Store }

var _ docassets.Store = (*DocAssetsStore)(nil)

func scanPlaybook(r scanner) (docassets.Playbook, error) {
	var p docassets.Playbook
	var raw []byte
	if err := r.Scan(&p.DepartmentID, &p.Version, &p.Name, &raw, &p.Note, &p.CreatedBy, &p.CreatedAt); err != nil {
		return p, err
	}
	_ = json.Unmarshal(raw, &p.Clauses)
	return p, nil
}

const pbCols = `department_id, version, name, clauses, note, created_by, created_at`

func (d *DocAssetsStore) LatestPlaybook(ctx context.Context, org, dept string) (docassets.Playbook, bool, error) {
	p, err := one(ctx, d.S, org, scanPlaybook, `SELECT `+pbCols+` FROM playbook_versions WHERE org_id=$1 AND department_id=$2 ORDER BY version DESC LIMIT 1`, org, dept)
	if errors.Is(err, pgx.ErrNoRows) {
		return docassets.Playbook{}, false, nil
	}
	return p, err == nil, err
}

func (d *DocAssetsStore) PlaybookVersion(ctx context.Context, org, dept string, v int) (docassets.Playbook, bool, error) {
	p, err := one(ctx, d.S, org, scanPlaybook, `SELECT `+pbCols+` FROM playbook_versions WHERE org_id=$1 AND department_id=$2 AND version=$3`, org, dept, v)
	if errors.Is(err, pgx.ErrNoRows) {
		return docassets.Playbook{}, false, nil
	}
	return p, err == nil, err
}

func (d *DocAssetsStore) PlaybookVersions(ctx context.Context, org, dept string) ([]docassets.Playbook, error) {
	return many(ctx, d.S, org, scanPlaybook, `SELECT `+pbCols+` FROM playbook_versions WHERE org_id=$1 AND department_id=$2 ORDER BY version`, org, dept)
}

// AddPlaybook writes the next version; two saves at once get consecutive numbers (the primary key refuses a repeat,
// the loser retries).
func (d *DocAssetsStore) AddPlaybook(ctx context.Context, org string, p docassets.Playbook) (docassets.Playbook, error) {
	raw, _ := json.Marshal(p.Clauses)
	var last error
	for i := 0; i < 5; i++ {
		v, err := one(ctx, d.S, org, func(r scanner) (int, error) {
			var n int
			return n, r.Scan(&n)
		}, `INSERT INTO playbook_versions (org_id, department_id, version, name, clauses, note, created_by, created_at)
			SELECT $1, $2, COALESCE(MAX(version),0)+1, $3, $4::jsonb, $5, $6, $7 FROM playbook_versions WHERE org_id=$1 AND department_id=$2
			RETURNING version`, org, p.DepartmentID, p.Name, string(raw), p.Note, p.CreatedBy, p.CreatedAt)
		if err == nil {
			p.Version = v
			return p, nil
		}
		last = err
	}
	return p, last
}

func (d *DocAssetsStore) GetTemplate(ctx context.Context, org, dept string) (docassets.Template, []byte, bool, error) {
	type row struct {
		t docassets.Template
		b []byte
	}
	r, err := one(ctx, d.S, org, func(r scanner) (row, error) {
		var x row
		var raw []byte
		err := r.Scan(&x.t.DepartmentID, &x.t.FileName, &raw, &x.b, &x.t.UploadedBy, &x.t.UploadedAt)
		_ = json.Unmarshal(raw, &x.t.Layouts)
		x.t.Size = len(x.b)
		return x, err
	}, `SELECT department_id, file_name, layouts, data, uploaded_by, uploaded_at FROM deck_templates WHERE org_id=$1 AND department_id=$2`, org, dept)
	if errors.Is(err, pgx.ErrNoRows) {
		return docassets.Template{}, nil, false, nil
	}
	return r.t, r.b, err == nil, err
}

func (d *DocAssetsStore) PutTemplate(ctx context.Context, org string, t docassets.Template, data []byte) error {
	raw, _ := json.Marshal(t.Layouts)
	return d.S.exec(ctx, org, `INSERT INTO deck_templates (org_id, department_id, file_name, layouts, data, uploaded_by, uploaded_at) VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)
		ON CONFLICT (org_id, department_id) DO UPDATE SET file_name=EXCLUDED.file_name, layouts=EXCLUDED.layouts, data=EXCLUDED.data, uploaded_by=EXCLUDED.uploaded_by, uploaded_at=EXCLUDED.uploaded_at`,
		org, t.DepartmentID, t.FileName, string(raw), data, t.UploadedBy, t.UploadedAt)
}

func (d *DocAssetsStore) DeleteTemplate(ctx context.Context, org, dept string) error {
	return d.S.exec(ctx, org, `DELETE FROM deck_templates WHERE org_id=$1 AND department_id=$2`, org, dept)
}
