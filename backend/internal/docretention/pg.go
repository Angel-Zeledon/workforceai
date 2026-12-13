package docretention

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/governance"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore implements Store and Files on Postgres (migration 1241 and the drive of migration 480).
type PgStore struct{ DB OrgTx }

var (
	_ Store = (*PgStore)(nil)
	_ Files = (*PgStore)(nil)
)

func jsonb(v any) []byte {
	b, err := json.Marshal(v)
	if err != nil {
		return []byte("null")
	}
	return b
}

func (p *PgStore) ListTypes(ctx context.Context, org string) ([]DocType, error) {
	out := []DocType{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT id, name, description, start_event, keywords, archived, created_by, created_at FROM doc_types WHERE org_id=$1 ORDER BY lower(name)`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var t DocType
			var kw []byte
			if err := rows.Scan(&t.ID, &t.Name, &t.Description, &t.StartEvent, &kw, &t.Archived, &t.CreatedBy, &t.CreatedAt); err != nil {
				return err
			}
			_ = json.Unmarshal(kw, &t.Keywords)
			if t.Keywords == nil {
				t.Keywords = []string{}
			}
			out = append(out, t)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) PutType(ctx context.Context, org string, t DocType) error {
	if t.Keywords == nil {
		t.Keywords = []string{}
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO doc_types (org_id, id, name, description, start_event, keywords, archived, created_by, created_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
			ON CONFLICT (org_id, id) DO UPDATE SET name=EXCLUDED.name, description=EXCLUDED.description, keywords=EXCLUDED.keywords, archived=EXCLUDED.archived`,
			org, t.ID, t.Name, t.Description, t.StartEvent, jsonb(t.Keywords), t.Archived, t.CreatedBy, t.CreatedAt)
		return err
	})
}

func (p *PgStore) ListPolicies(ctx context.Context, org string) ([]Policy, error) {
	out := []Policy{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT office_id, type_id, retain_days, max_days, note, set_by, set_at FROM doc_retention_policies WHERE org_id=$1`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var x Policy
			if err := rows.Scan(&x.OfficeID, &x.TypeID, &x.RetainDays, &x.MaxDays, &x.Note, &x.SetBy, &x.SetAt); err != nil {
				return err
			}
			out = append(out, x)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) PutPolicy(ctx context.Context, org string, x Policy) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO doc_retention_policies (org_id, office_id, type_id, retain_days, max_days, note, set_by, set_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
			ON CONFLICT (org_id, office_id, type_id) DO UPDATE SET retain_days=EXCLUDED.retain_days, max_days=EXCLUDED.max_days, note=EXCLUDED.note,
				set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`, org, x.OfficeID, x.TypeID, x.RetainDays, x.MaxDays, x.Note, x.SetBy, x.SetAt)
		return err
	})
}

func (p *PgStore) DeletePolicy(ctx context.Context, org, office, typeID string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM doc_retention_policies WHERE org_id=$1 AND office_id=$2 AND type_id=$3`, org, office, typeID)
		return err
	})
}

func (p *PgStore) ListFolderRules(ctx context.Context, org string) ([]FolderRule, error) {
	out := []FolderRule{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT folder_id, type_id, set_by, set_at FROM doc_folder_rules WHERE org_id=$1 ORDER BY folder_id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var r FolderRule
			if err := rows.Scan(&r.FolderID, &r.TypeID, &r.SetBy, &r.SetAt); err != nil {
				return err
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) PutFolderRule(ctx context.Context, org string, r FolderRule) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO doc_folder_rules (org_id, folder_id, type_id, set_by, set_at) VALUES ($1,$2,$3,$4,$5)
			ON CONFLICT (org_id, folder_id) DO UPDATE SET type_id=EXCLUDED.type_id, set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`, org, r.FolderID, r.TypeID, r.SetBy, r.SetAt)
		return err
	})
}

func (p *PgStore) DeleteFolderRule(ctx context.Context, org, folderID string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM doc_folder_rules WHERE org_id=$1 AND folder_id=$2`, org, folderID)
		return err
	})
}

func (p *PgStore) PutClass(ctx context.Context, org string, c Class) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO doc_file_class (org_id, file_id, type_id, event_date, set_by, set_at) VALUES ($1,$2,$3,$4,$5,$6)
			ON CONFLICT (org_id, file_id) DO UPDATE SET type_id=EXCLUDED.type_id, event_date=EXCLUDED.event_date, set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`,
			org, c.FileID, c.TypeID, c.EventDate, c.SetBy, c.SetAt)
		return err
	})
}

func (p *PgStore) DeleteClass(ctx context.Context, org, fileID string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM doc_file_class WHERE org_id=$1 AND file_id=$2`, org, fileID)
		return err
	})
}

func (p *PgStore) GetSettings(ctx context.Context, org string) (Settings, error) {
	var s Settings
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var res []byte
		err := tx.QueryRow(ctx, `SELECT enabled, updated_by, updated_at, last_run_at, last_result FROM doc_retention_settings WHERE org_id=$1`, org).
			Scan(&s.Enabled, &s.UpdatedBy, &s.UpdatedAt, &s.LastRunAt, &res)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		if err != nil {
			return err
		}
		if len(res) > 0 {
			var r RunResult
			if json.Unmarshal(res, &r) == nil {
				s.LastResult = &r
			}
		}
		return nil
	})
	return s, err
}

func (p *PgStore) PutSettings(ctx context.Context, org string, s Settings) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO doc_retention_settings (org_id, enabled, updated_by, updated_at) VALUES ($1,$2,$3,$4)
			ON CONFLICT (org_id) DO UPDATE SET enabled=EXCLUDED.enabled, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
			org, s.Enabled, s.UpdatedBy, s.UpdatedAt)
		return err
	})
}

func (p *PgStore) ClaimRun(ctx context.Context, org string, now time.Time, every time.Duration) (bool, error) {
	ok := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE doc_retention_settings SET claimed_at=$2 WHERE org_id=$1 AND enabled AND (claimed_at IS NULL OR claimed_at < $3)`,
			org, now, now.Add(-every))
		ok = err == nil && tag.RowsAffected() == 1
		return err
	})
	return ok, err
}

func (p *PgStore) SaveResult(ctx context.Context, org string, at time.Time, r RunResult) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO doc_retention_settings (org_id, last_run_at, last_result) VALUES ($1,$2,$3)
			ON CONFLICT (org_id) DO UPDATE SET last_run_at=EXCLUDED.last_run_at, last_result=EXCLUDED.last_result`, org, at, jsonb(r))
		return err
	})
}

func (p *PgStore) AppendLog(ctx context.Context, org string, entries []LogEntry) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		for _, e := range entries {
			var start *time.Time
			if !e.Start.IsZero() {
				start = &e.Start
			}
			if _, err := tx.Exec(ctx, `INSERT INTO doc_retention_log (org_id, id, run_id, file_id, file_name, folder_path, type_id, type_name, office_id, source, rule, start_at, age_days, done_at, done_by)
				VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)`, org, e.ID, e.RunID, e.FileID, e.FileName, e.FolderPath, e.TypeID, e.TypeName, e.OfficeID,
				e.Source, jsonb(e.Rule), start, e.AgeDays, e.At, e.By); err != nil {
				return err
			}
		}
		return nil
	})
}

func (p *PgStore) ListLog(ctx context.Context, org string, limit int) ([]LogEntry, error) {
	out := []LogEntry{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT id, run_id, file_id, file_name, folder_path, type_id, type_name, office_id, source, rule, start_at, age_days, done_at, done_by
			FROM doc_retention_log WHERE org_id=$1 ORDER BY done_at DESC, id DESC LIMIT $2`, org, limit)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var e LogEntry
			var rule []byte
			var start *time.Time
			if err := rows.Scan(&e.ID, &e.RunID, &e.FileID, &e.FileName, &e.FolderPath, &e.TypeID, &e.TypeName, &e.OfficeID, &e.Source, &rule, &start, &e.AgeDays, &e.At, &e.By); err != nil {
				return err
			}
			_ = json.Unmarshal(rule, &e.Rule)
			if start != nil {
				e.Start = *start
			}
			out = append(out, e)
		}
		return rows.Err()
	})
	return out, err
}

// ---- the drive ----

// Files reads live files with their department, the type of their folder, their explicit class and whether a hold covers them.
func (p *PgStore) Files(ctx context.Context, org, afterID string, limit int, keep []string) ([]File, error) {
	out := []File{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT f.id, f.name, d.path, f.tags, f.created_at, f.updated_at,
			COALESCE((SELECT r.ref_id FROM drive_folders r WHERE r.org_id=f.org_id AND r.root_kind='offices' AND r.ref_id <> '' AND r.deleted_at IS NULL
				AND (d.id=r.id OR left(d.path, length(r.path)+1) = r.path || '/') ORDER BY length(r.path) DESC LIMIT 1), '') AS office,
			COALESCE((SELECT fr.type_id FROM doc_folder_rules fr JOIN drive_folders a ON a.org_id=fr.org_id AND a.id=fr.folder_id
				WHERE fr.org_id=f.org_id AND (d.id=a.id OR left(d.path, length(a.path)+1) = a.path || '/') ORDER BY length(a.path) DESC LIMIT 1), '') AS ftype,
			c.type_id, c.event_date, c.set_by, c.set_at,
			`+governance.HeldFileSQL("f", "$4")+` AS held
			FROM drive_files f JOIN drive_folders d ON d.org_id=f.org_id AND d.id=f.folder_id
			LEFT JOIN doc_file_class c ON c.org_id=f.org_id AND c.file_id=f.id
			WHERE f.org_id=$1 AND f.deleted_at IS NULL AND f.id > $2 ORDER BY f.id LIMIT $3`, org, afterID, limit, governance.KeepArg(keep))
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var f File
			var tags []byte
			var ctype *string
			var cev *time.Time
			var cby *string
			var cat *time.Time
			if err := rows.Scan(&f.ID, &f.Name, &f.FolderPath, &tags, &f.CreatedAt, &f.UpdatedAt, &f.OfficeID, &f.FolderType, &ctype, &cev, &cby, &cat, &f.Held); err != nil {
				return err
			}
			_ = json.Unmarshal(tags, &f.Tags)
			if ctype != nil {
				c := Class{FileID: f.ID, TypeID: *ctype, EventDate: cev}
				if cby != nil {
					c.SetBy = *cby
				}
				if cat != nil {
					c.SetAt = *cat
				}
				f.Class = &c
			}
			out = append(out, f)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) FolderExists(ctx context.Context, org, folderID string) (bool, error) {
	var n int
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT count(*) FROM drive_folders WHERE org_id=$1 AND id=$2 AND deleted_at IS NULL`, org, folderID).Scan(&n)
	})
	return n > 0, err
}

func (p *PgStore) FileExists(ctx context.Context, org, fileID string) (bool, error) {
	var n int
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT count(*) FROM drive_files WHERE org_id=$1 AND id=$2 AND deleted_at IS NULL`, org, fileID).Scan(&n)
	})
	return n > 0, err
}

// Trash moves to the trash the files that are still live, unchanged since the plan and NOT under a legal hold (judged again
// here, in the same statement that deletes).
func (p *PgStore) Trash(ctx context.Context, org string, items []TrashItem, keep []string) ([]string, error) {
	done := []string{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		for _, it := range items {
			var id string
			err := tx.QueryRow(ctx, `UPDATE drive_files f SET deleted_at=now(), deleted_by='{"kind":"system","id":"retention"}'::jsonb
				WHERE f.org_id=$1 AND f.id=$2 AND f.deleted_at IS NULL AND f.updated_at=$3 AND NOT `+governance.HeldFileSQL("f", "$4")+` RETURNING f.id`,
				org, it.FileID, it.UpdatedAt, governance.KeepArg(keep)).Scan(&id)
			if errors.Is(err, pgx.ErrNoRows) {
				continue
			}
			if err != nil {
				return err
			}
			done = append(done, id)
		}
		return nil
	})
	return done, err
}
