package postgres

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/drive"
)

// FileOCRStore implements drive.OCRStore (migration 1410_file_ocr_pages.sql): the structured reading of the pages of a
// scan, one row per page, kept so that a page is never read (and paid) twice. Every call runs in an org-scoped
// transaction (RLS).
type FileOCRStore struct{ S *Store }

var _ drive.OCRStore = (*FileOCRStore)(nil)

func (f *FileOCRStore) PutPage(ctx context.Context, org, fileID string, version int, p application.OCRPage) error {
	lines, err := json.Marshal(nonNilLines(p.Lines))
	if err != nil {
		return err
	}
	tables, err := json.Marshal(nonNilTables(p.Tables))
	if err != nil {
		return err
	}
	return f.S.exec(ctx, org, `INSERT INTO file_ocr_pages (org_id, file_id, version, page, lines, tables, blank, chars)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
		ON CONFLICT (org_id, file_id, version, page) DO UPDATE SET lines=EXCLUDED.lines, tables=EXCLUDED.tables, blank=EXCLUDED.blank, chars=EXCLUDED.chars`,
		org, fileID, version, p.Page, lines, tables, p.Blank, len(p.Text()))
}

func nonNilLines(l []application.OCRLine) []application.OCRLine {
	if l == nil {
		return []application.OCRLine{}
	}
	return l
}

func nonNilTables(t []application.OCRTable) []application.OCRTable {
	if t == nil {
		return []application.OCRTable{}
	}
	return t
}

func scanOCRPage(r interface{ Scan(...any) error }) (application.OCRPage, error) {
	var p application.OCRPage
	var lines, tables []byte
	if err := r.Scan(&p.Page, &lines, &tables, &p.Blank); err != nil {
		return p, err
	}
	if err := json.Unmarshal(lines, &p.Lines); err != nil {
		return p, err
	}
	if err := json.Unmarshal(tables, &p.Tables); err != nil {
		return p, err
	}
	return p, nil
}

func (f *FileOCRStore) Pages(ctx context.Context, org, fileID string, version int) (map[int]application.OCRPage, error) {
	out := map[int]application.OCRPage{}
	err := f.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT page, lines, tables, blank FROM file_ocr_pages WHERE org_id=$1 AND file_id=$2 AND version=$3 ORDER BY page`, org, fileID, version)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			p, err := scanOCRPage(rows)
			if err != nil {
				return err
			}
			out[p.Page] = p
		}
		return rows.Err()
	})
	return out, err
}

func (f *FileOCRStore) Page(ctx context.Context, org, fileID string, version, page int) (application.OCRPage, bool, error) {
	var p application.OCRPage
	err := f.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		p, e = scanOCRPage(tx.QueryRow(ctx, `SELECT page, lines, tables, blank FROM file_ocr_pages WHERE org_id=$1 AND file_id=$2 AND version=$3 AND page=$4`, org, fileID, version, page))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return application.OCRPage{}, false, nil
	}
	return p, err == nil, err
}
