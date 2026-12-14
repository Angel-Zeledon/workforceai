package postgres

import (
	"context"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/extractions"
)

// ExtractionStore implements extractions.Store on Postgres (migration 1422). Every call runs through WithOrgTx, so
// Row-Level Security applies.
type ExtractionStore struct{ S *Store }

var _ extractions.Store = (*ExtractionStore)(nil)

// Extractions adapts the Store to extractions.Store.
func (s *Store) Extractions() *ExtractionStore { return &ExtractionStore{S: s} }

const exCols = `id, office_id, name, folder_path, fields, xlsx_path, min_confidence, enabled, version, created_by, created_at, updated_at`

func scanExtraction(r scanner) (extractions.Extraction, error) {
	var e extractions.Extraction
	var fs []byte
	if err := r.Scan(&e.ID, &e.OfficeID, &e.Name, &e.FolderPath, &fs, &e.Target.XLSXPath, &e.MinConfidence, &e.Enabled, &e.Version,
		&e.CreatedBy, &e.CreatedAt, &e.UpdatedAt); err != nil {
		return e, err
	}
	unmarshal(fs, &e.Fields)
	if e.Fields == nil {
		e.Fields = []extractions.FieldDef{}
	}
	e.CreatedAt, e.UpdatedAt = e.CreatedAt.UTC(), e.UpdatedAt.UTC()
	return e, nil
}

func (p *ExtractionStore) PutExtraction(ctx context.Context, org string, e extractions.Extraction) error {
	return p.S.exec(ctx, org, `INSERT INTO extractions (org_id, `+exCols+`) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
		ON CONFLICT (org_id, id) DO UPDATE SET name=EXCLUDED.name, fields=EXCLUDED.fields, xlsx_path=EXCLUDED.xlsx_path,
			min_confidence=EXCLUDED.min_confidence, enabled=EXCLUDED.enabled, version=EXCLUDED.version, updated_at=EXCLUDED.updated_at`,
		org, e.ID, e.OfficeID, e.Name, e.FolderPath, jb(e.Fields), e.Target.XLSXPath, e.MinConfidence, e.Enabled, e.Version, e.CreatedBy, e.CreatedAt, e.UpdatedAt)
}

func (p *ExtractionStore) GetExtraction(ctx context.Context, org, id string) (extractions.Extraction, error) {
	e, err := one(ctx, p.S, org, scanExtraction, `SELECT `+exCols+` FROM extractions WHERE org_id=$1 AND id=$2`, org, id)
	return e, mapErr(err)
}

func (p *ExtractionStore) ListExtractions(ctx context.Context, org, office string) ([]extractions.Extraction, error) {
	return many(ctx, p.S, org, scanExtraction, `SELECT `+exCols+` FROM extractions WHERE org_id=$1 AND ($2='' OR office_id=$2) ORDER BY created_at, id`, org, office)
}

func (p *ExtractionStore) DeleteExtraction(ctx context.Context, org, id string) error {
	tag, err := p.S.execTag(ctx, org, `DELETE FROM extractions WHERE org_id=$1 AND id=$2`, org, id)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return domain.ErrNotFound
	}
	if err := p.S.exec(ctx, org, `DELETE FROM extraction_runs WHERE org_id=$1 AND extraction_id=$2`, org, id); err != nil {
		return err
	}
	return p.S.exec(ctx, org, `DELETE FROM extraction_rows WHERE org_id=$1 AND extraction_id=$2`, org, id)
}

const runCols = `id, extraction_id, office_id, file_id, path, file_version, status, reason, "values", reviewed_by, created_at, done_at`

func scanExRun(r scanner) (extractions.Run, error) {
	var x extractions.Run
	var vs []byte
	if err := r.Scan(&x.ID, &x.ExtractionID, &x.OfficeID, &x.FileID, &x.Path, &x.Version, &x.Status, &x.Reason, &vs, &x.ReviewedBy, &x.CreatedAt, &x.DoneAt); err != nil {
		return x, err
	}
	unmarshal(vs, &x.Values)
	if x.Values == nil {
		x.Values = []extractions.Value{}
	}
	x.CreatedAt = x.CreatedAt.UTC()
	return x, nil
}

func (p *ExtractionStore) AddRun(ctx context.Context, org string, r extractions.Run) (bool, error) {
	tag, err := p.S.execTag(ctx, org, `INSERT INTO extraction_runs (org_id, id, extraction_id, office_id, file_id, path, file_version, status, reason, "values", created_at, done_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12) ON CONFLICT ON CONSTRAINT extraction_runs_file_once DO NOTHING`,
		org, r.ID, r.ExtractionID, r.OfficeID, r.FileID, r.Path, r.Version, r.Status, r.Reason, jb(r.Values), r.CreatedAt, r.DoneAt)
	return err == nil && tag.RowsAffected() == 1, err
}

func (p *ExtractionStore) GetRun(ctx context.Context, org, id string) (extractions.Run, error) {
	r, err := one(ctx, p.S, org, scanExRun, `SELECT `+runCols+` FROM extraction_runs WHERE org_id=$1 AND id=$2`, org, id)
	return r, mapErr(err)
}

func (p *ExtractionStore) UpdateRun(ctx context.Context, org string, r extractions.Run) error {
	tag, err := p.S.execTag(ctx, org, `UPDATE extraction_runs SET status=$3, reason=$4, "values"=$5, reviewed_by=$6, done_at=$7,
		claimed_at = CASE WHEN $3 = 'running' THEN claimed_at ELSE NULL END WHERE org_id=$1 AND id=$2`,
		org, r.ID, r.Status, r.Reason, jb(r.Values), r.ReviewedBy, r.DoneAt)
	if err == nil && tag.RowsAffected() == 0 {
		return domain.ErrNotFound
	}
	return err
}

func (p *ExtractionStore) Runs(ctx context.Context, org, ext, status string, limit int) ([]extractions.Run, error) {
	return many(ctx, p.S, org, scanExRun, `SELECT `+runCols+` FROM extraction_runs WHERE org_id=$1 AND extraction_id=$2 AND ($3='' OR status=$3)
		ORDER BY created_at DESC, id LIMIT $4`, org, ext, status, limit)
}

func (p *ExtractionStore) Counts(ctx context.Context, org, ext string) (map[string]int, error) {
	type kv struct {
		k string
		n int
	}
	rows, err := many(ctx, p.S, org, func(r scanner) (kv, error) {
		var x kv
		return x, r.Scan(&x.k, &x.n)
	}, `SELECT status, count(*)::int FROM extraction_runs WHERE org_id=$1 AND extraction_id=$2 GROUP BY status`, org, ext)
	out := map[string]int{}
	for _, x := range rows {
		out[x.k] = x.n
	}
	return out, err
}

// Claim takes the oldest queued runs with FOR UPDATE SKIP LOCKED: two servers never get the same file.
func (p *ExtractionStore) Claim(ctx context.Context, org string, limit int) ([]extractions.Run, error) {
	return many(ctx, p.S, org, scanExRun, `UPDATE extraction_runs SET status='running', claimed_at=now() WHERE org_id=$1 AND id IN (
		SELECT id FROM extraction_runs WHERE org_id=$1 AND status='queued' ORDER BY created_at, id LIMIT $2 FOR UPDATE SKIP LOCKED)
		RETURNING `+runCols, org, limit)
}

func (p *ExtractionStore) Recover(ctx context.Context, org string, before time.Time) (int, error) {
	tag, err := p.S.execTag(ctx, org, `UPDATE extraction_runs SET status='queued', claimed_at=NULL WHERE org_id=$1 AND status='running' AND claimed_at < $2`, org, before)
	if err != nil {
		return 0, err
	}
	return int(tag.RowsAffected()), nil
}

func (p *ExtractionStore) AddRow(ctx context.Context, org string, r extractions.Row) (bool, error) {
	tag, err := p.S.execTag(ctx, org, `INSERT INTO extraction_rows (org_id, extraction_id, run_id, n, cells, at) VALUES ($1,$2,$3,$4,$5,$6)
		ON CONFLICT (org_id, run_id) DO NOTHING`, org, r.ExtractionID, r.RunID, r.N, jb(r.Cells), r.At)
	return err == nil && tag.RowsAffected() == 1, err
}

func (p *ExtractionStore) Rows(ctx context.Context, org, ext string, limit int) ([]extractions.Row, error) {
	rows, err := many(ctx, p.S, org, func(r scanner) (extractions.Row, error) {
		var x extractions.Row
		var c []byte
		err := r.Scan(&x.ExtractionID, &x.RunID, &x.N, &c, &x.At)
		unmarshal(c, &x.Cells)
		return x, err
	}, `SELECT extraction_id, run_id, n, cells, at FROM (SELECT * FROM extraction_rows WHERE org_id=$1 AND extraction_id=$2 ORDER BY n DESC LIMIT $3) t ORDER BY n`, org, ext, limit)
	return rows, err
}

func (p *ExtractionStore) NextRowN(ctx context.Context, org, ext string) (int, error) {
	n, err := one(ctx, p.S, org, func(r scanner) (int, error) { var n int; return n, r.Scan(&n) },
		`SELECT COALESCE(max(n), 0) + 1 FROM extraction_rows WHERE org_id=$1 AND extraction_id=$2`, org, ext)
	return n, err
}
