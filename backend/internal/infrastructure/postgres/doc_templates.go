package postgres

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/doctemplate"
	"aiworkforce/backend/internal/glossary"
)

// «Mi plantilla» (migration 1520) and the glossaries (migration 1521).

type docTemplates struct{ s *Store }

// DocTemplates adapts the Store to doctemplate.Store.
func (s *Store) DocTemplates() doctemplate.Store { return docTemplates{s} }

const docTemplateCols = `t.id, t.scope, t.owner_ref, t.name, t.description, t.format, t.uses, t.status, t.created_by, t.created_at, t.updated_at,
	v.version, v.file_name, v.size, v.hash, v.analysis, v.mapping, v.confirmed`

const docTemplateFrom = ` FROM doc_templates t JOIN doc_template_versions v ON v.org_id = t.org_id AND v.template_id = t.id AND v.version = t.version`

func scanDocTemplate(r scanner) (doctemplate.Template, error) {
	var t doctemplate.Template
	var an, mp []byte
	err := r.Scan(&t.ID, &t.Scope, &t.Ref, &t.Name, &t.Description, &t.Format, &t.Uses, &t.Status, &t.CreatedBy, &t.CreatedAt, &t.UpdatedAt,
		&t.Version, &t.FileName, &t.Size, &t.Hash, &an, &mp, &t.Confirmed)
	if err != nil {
		return t, err
	}
	_ = json.Unmarshal(an, &t.Analysis)
	_ = json.Unmarshal(mp, &t.Mapping)
	t.CreatedAt, t.UpdatedAt = t.CreatedAt.UTC(), t.UpdatedAt.UTC()
	if t.Uses == nil {
		t.Uses = []string{}
	}
	return t, nil
}

func (d docTemplates) Create(ctx context.Context, org string, t doctemplate.Template, v doctemplate.Version, content []byte) error {
	return d.s.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO doc_templates (org_id, id, scope, owner_ref, name, description, format, uses, status, version, created_by, created_at, updated_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,1,$10,$11,$11)`, org, t.ID, t.Scope, t.Ref, t.Name, t.Description, t.Format, t.Uses, t.Status, t.CreatedBy, t.CreatedAt); err != nil {
			return err
		}
		return insertDocVersion(ctx, tx, org, t.ID, 1, v, content)
	})
}

func insertDocVersion(ctx context.Context, tx pgx.Tx, org, id string, n int, v doctemplate.Version, content []byte) error {
	var c any
	if len(content) > 0 {
		c = content
	}
	_, err := tx.Exec(ctx, `INSERT INTO doc_template_versions (org_id, template_id, version, file_name, size, hash, analysis, mapping, confirmed, note, content_from, content, created_by, created_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)`, org, id, n, v.FileName, v.Size, v.Hash, jb(v.Analysis), jb(v.Mapping), v.Confirmed, v.Note, v.ContentFrom, c, v.CreatedBy, v.CreatedAt)
	return err
}

func (d docTemplates) AddVersion(ctx context.Context, org, id string, v doctemplate.Version, content []byte) (doctemplate.Version, error) {
	err := d.s.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var cur int
		if err := tx.QueryRow(ctx, `SELECT version FROM doc_templates WHERE org_id=$1 AND id=$2 FOR UPDATE`, org, id).Scan(&cur); err != nil {
			return err
		}
		v.Version = cur + 1
		if err := insertDocVersion(ctx, tx, org, id, v.Version, v, content); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, `UPDATE doc_templates SET version=$3, updated_at=$4 WHERE org_id=$1 AND id=$2`, org, id, v.Version, v.CreatedAt)
		return err
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return v, fmt.Errorf("plantilla no encontrada")
	}
	return v, err
}

func (d docTemplates) SetMeta(ctx context.Context, org, id, name, desc string, uses []string, status string, at time.Time) error {
	if uses == nil {
		uses = []string{}
	}
	return d.s.exec(ctx, org, `UPDATE doc_templates SET name=$3, description=$4, uses=$5, status=$6, updated_at=$7 WHERE org_id=$1 AND id=$2`, org, id, name, desc, uses, status, at)
}

func (d docTemplates) Get(ctx context.Context, org, id string) (doctemplate.Template, bool, error) {
	t, err := one(ctx, d.s, org, scanDocTemplate, `SELECT `+docTemplateCols+docTemplateFrom+` WHERE t.org_id=$1 AND t.id=$2`, org, id)
	if errors.Is(err, pgx.ErrNoRows) {
		return doctemplate.Template{}, false, nil
	}
	return t, err == nil, err
}

func (d docTemplates) List(ctx context.Context, org, scope, ref string) ([]doctemplate.Template, error) {
	return many(ctx, d.s, org, scanDocTemplate, `SELECT `+docTemplateCols+docTemplateFrom+` WHERE t.org_id=$1 AND t.scope=$2 AND t.owner_ref=$3 ORDER BY t.created_at DESC`, org, scope, ref)
}

func (d docTemplates) ListUsable(ctx context.Context, org string) ([]doctemplate.Template, error) {
	return many(ctx, d.s, org, scanDocTemplate, `SELECT `+docTemplateCols+docTemplateFrom+` WHERE t.org_id=$1 AND t.status <> 'retired'`, org)
}

func (d docTemplates) Versions(ctx context.Context, org, id string) ([]doctemplate.Version, error) {
	return many(ctx, d.s, org, func(r scanner) (doctemplate.Version, error) {
		var v doctemplate.Version
		var an, mp []byte
		err := r.Scan(&v.TemplateID, &v.Version, &v.FileName, &v.Size, &v.Hash, &an, &mp, &v.Confirmed, &v.Note, &v.ContentFrom, &v.CreatedBy, &v.CreatedAt)
		_ = json.Unmarshal(an, &v.Analysis)
		_ = json.Unmarshal(mp, &v.Mapping)
		v.CreatedAt = v.CreatedAt.UTC()
		return v, err
	}, `SELECT template_id, version, file_name, size, hash, analysis, mapping, confirmed, note, content_from, created_by, created_at
		FROM doc_template_versions WHERE org_id=$1 AND template_id=$2 ORDER BY version DESC`, org, id)
}

// Content is the file of a version: the newest version at or below it that carries bytes (a version that only
// confirmed the mapping carries none).
func (d docTemplates) Content(ctx context.Context, org, id string, version int) ([]byte, bool, error) {
	b, err := one(ctx, d.s, org, func(r scanner) ([]byte, error) {
		var c []byte
		return c, r.Scan(&c)
	}, `SELECT content FROM doc_template_versions WHERE org_id=$1 AND template_id=$2 AND version<=$3 AND content IS NOT NULL ORDER BY version DESC LIMIT 1`, org, id, version)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, false, nil
	}
	return b, err == nil, err
}

// ---- glossary ----

type glossaries struct{ s *Store }

// Glossary adapts the Store to glossary.Store.
func (s *Store) Glossary() glossary.Store { return glossaries{s} }

const glossaryCols = `id, scope, ref, country, term, definition, aliases, forbidden, source, pack, updated_by, updated_at`

func scanTerm(r scanner) (glossary.Term, error) {
	var t glossary.Term
	err := r.Scan(&t.ID, &t.Scope, &t.Ref, &t.Country, &t.Term, &t.Definition, &t.Aliases, &t.Forbidden, &t.Source, &t.Pack, &t.UpdatedBy, &t.UpdatedAt)
	t.UpdatedAt = t.UpdatedAt.UTC()
	if t.Aliases == nil {
		t.Aliases = []string{}
	}
	if t.Forbidden == nil {
		t.Forbidden = []string{}
	}
	return t, err
}

func (g glossaries) List(ctx context.Context, org, scope, ref string) ([]glossary.Term, error) {
	return many(ctx, g.s, org, scanTerm, `SELECT `+glossaryCols+` FROM glossary_terms WHERE org_id=$1 AND scope=$2 AND ref=$3 ORDER BY lower(term)`, org, scope, ref)
}

func (g glossaries) Get(ctx context.Context, org, id string) (glossary.Term, bool, error) {
	t, err := one(ctx, g.s, org, scanTerm, `SELECT `+glossaryCols+` FROM glossary_terms WHERE org_id=$1 AND id=$2`, org, id)
	if errors.Is(err, pgx.ErrNoRows) {
		return glossary.Term{}, false, nil
	}
	return t, err == nil, err
}

func (g glossaries) Put(ctx context.Context, org string, t glossary.Term) error {
	if t.Aliases == nil {
		t.Aliases = []string{}
	}
	if t.Forbidden == nil {
		t.Forbidden = []string{}
	}
	return g.s.exec(ctx, org, `INSERT INTO glossary_terms (org_id, id, scope, ref, country, term, definition, aliases, forbidden, source, pack, updated_by, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
		ON CONFLICT (org_id, id) DO UPDATE SET country=EXCLUDED.country, term=EXCLUDED.term, definition=EXCLUDED.definition, aliases=EXCLUDED.aliases,
			forbidden=EXCLUDED.forbidden, source=EXCLUDED.source, pack=EXCLUDED.pack, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at
		WHERE glossary_terms.scope = EXCLUDED.scope AND glossary_terms.ref = EXCLUDED.ref`,
		org, t.ID, t.Scope, t.Ref, t.Country, t.Term, t.Definition, t.Aliases, t.Forbidden, t.Source, t.Pack, t.UpdatedBy, t.UpdatedAt)
}

func (g glossaries) Delete(ctx context.Context, org, id string) error {
	return g.s.exec(ctx, org, `DELETE FROM glossary_terms WHERE org_id=$1 AND id=$2`, org, id)
}

func (g glossaries) Countries(ctx context.Context, org, scope, ref string) ([]string, error) {
	cs, err := one(ctx, g.s, org, func(r scanner) ([]string, error) {
		var c []string
		return c, r.Scan(&c)
	}, `SELECT countries FROM glossary_countries WHERE org_id=$1 AND scope=$2 AND ref=$3`, org, scope, ref)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	return cs, err
}

func (g glossaries) SetCountries(ctx context.Context, org, scope, ref string, countries []string) error {
	if countries == nil {
		countries = []string{}
	}
	return g.s.exec(ctx, org, `INSERT INTO glossary_countries (org_id, scope, ref, countries) VALUES ($1,$2,$3,$4)
		ON CONFLICT (org_id, scope, ref) DO UPDATE SET countries = EXCLUDED.countries`, org, scope, ref, countries)
}
