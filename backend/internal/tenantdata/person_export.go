package tenantdata

import (
	"archive/zip"
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/auth"
)

// PersonManifest is MANIFEST.json of the export of one person.
type PersonManifest struct {
	FormatVersion int                 `json:"format_version"`
	Organization  ManifestOrg         `json:"organization"`
	Person        PersonRef           `json:"person"`
	GeneratedAt   time.Time           `json:"generated_at"`
	GeneratedBy   string              `json:"generated_by,omitempty"`
	Tables        []PersonManifestRow `json:"tables"`
	Redaction     string              `json:"redaction_policy"`
}

// PersonManifestRow is one file of the export.
type PersonManifestRow struct {
	Name     string   `json:"name"`
	File     string   `json:"file"`
	Rows     int64    `json:"rows"`
	Why      string   `json:"why,omitempty"`
	Redacted []string `json:"redacted_columns,omitempty"`
}

// personExportTables lists, for every table that holds something about the person, the predicate selecting those rows
// (alias t; $1 id, $2 e-mail, $3 name, $4 unused). The same discovery as the erasure, so a table covered by one is
// covered by the other.
func (s *Schema) personExportTables() ([]ExportTable, map[string]string) {
	preds := map[string][]string{}
	why := map[string]string{}
	if del, err := s.PersonDeleteOrder(); err == nil {
		for _, st := range del {
			preds[st.Name] = append(preds[st.Name], st.Scope)
			if r, ok := PersonOwned[st.Name]; ok {
				why[st.Name] = r.Why
			} else {
				why[st.Name] = "hangs from a record that is hers"
			}
		}
	}
	for _, st := range s.PersonAttribSteps() {
		preds[st.Table] = append(preds[st.Table], "("+st.Where+")")
		if _, ok := why[st.Table]; !ok {
			why[st.Table] = "records that name her"
		}
	}
	for n, p := range personExportExtra {
		preds[n] = append(preds[n], "("+p+")")
		if _, ok := why[n]; !ok {
			why[n] = "records she asked for"
		}
	}
	var names []string
	for n := range preds {
		names = append(names, n)
	}
	sort.Strings(names)
	var out []ExportTable
	for _, n := range names {
		t := s.Tables[n]
		if t == nil {
			continue
		}
		if _, skip := ExcludedFromExport[n]; skip && n == "hl_private" {
			continue // confidential cases and payroll: other people's records, never in a download (they are scrubbed on erasure)
		}
		et := ExportTable{Name: n, Kind: t.Kind, Scope: "(" + strings.Join(preds[n], " OR ") + ")"}
		if x := ExportRowSkip[n]; x != "" {
			et.Scope += " AND NOT (" + x + ")"
		}
		for _, c := range t.Columns {
			switch {
			case secretColumn(n, c):
				et.Redacted = append(et.Redacted, c.Name)
			case c.Type == "bytea":
				et.Redacted = append(et.Redacted, c.Name) // file bytes are not part of the personal export (see README.txt)
			case c.Type == "tsvector":
				et.Derived = append(et.Derived, c.Name)
			case c.Type == "real[]":
				et.Derived = append(et.Derived, c.Name) // embeddings
			}
		}
		out = append(out, et)
	}
	return out, why
}

// ExportPerson writes the ZIP of everything the organization holds about one person (GDPR art. 15): her account, the
// rows that are hers, the records that name her, the notes that quote her and the audit entries about her. The
// snapshot is read only and bound to the organization by RLS, so another company's person is not reachable even with a
// wrong predicate. Secrets are removed inside the database, like the organization export.
func (s *Service) ExportPerson(ctx context.Context, orgID, userID, actor string, w io.Writer) (PersonManifest, error) {
	var m PersonManifest
	tx, err := s.App.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.RepeatableRead, AccessMode: pgx.ReadOnly})
	if err != nil {
		return m, err
	}
	defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
	if err := auth.SetOrgID(ctx, tx, orgID); err != nil {
		return m, err
	}
	org := ManifestOrg{ID: orgID}
	if err := tx.QueryRow(ctx, `SELECT name, slug FROM organizations WHERE id = $1`, orgID).Scan(&org.Name, &org.Slug); err != nil {
		if err == pgx.ErrNoRows {
			return m, ErrPersonNotFound
		}
		return m, err
	}
	plan, err := s.planTx(ctx, tx, orgID, userID)
	if err != nil {
		return m, err
	}
	sc, err := Discover(ctx, tx)
	if err != nil {
		return m, err
	}
	m = PersonManifest{FormatVersion: 1, Organization: org, Person: plan.Person, GeneratedAt: time.Now().UTC(), GeneratedBy: actor,
		Redaction: "passwords, session and token hashes, keys, vault contents and file bytes are never exported; they appear as [REDACTED] or are left out"}
	p := plan.Person
	args := []any{p.ID, strings.ToLower(p.Email), p.Name, ""}
	zw := zip.NewWriter(w)

	// The account (without its password hash).
	if err := writeEntry(zw, "account.json", func(w io.Writer) error {
		var doc []byte
		if err := tx.QueryRow(ctx, `SELECT COALESCE((SELECT to_jsonb(u) - 'password_hash' FROM users u WHERE u.id = $1), '{}'::jsonb)::text`, p.ID).Scan(&doc); err != nil {
			return err
		}
		_, err := w.Write(append(doc, '\n'))
		return err
	}); err != nil {
		return m, err
	}

	tables, why := sc.personExportTables()
	for _, t := range tables {
		mt, err := writePersonTable(ctx, tx, zw, t, args, why[t.Name])
		if err != nil {
			return m, err
		}
		if mt.Rows > 0 {
			m.Tables = append(m.Tables, mt)
		}
	}
	// Notes and records that quote her.
	pat := termsOf(p).pg()
	for _, mc := range PersonMentionColumns {
		if !sc.mentionColumnExists(mc) || mc.NoExport {
			continue
		}
		mt, err := writeMentions(ctx, tx, zw, mc, pat, args)
		if err != nil {
			return m, err
		}
		if mt.Rows > 0 {
			m.Tables = append(m.Tables, mt)
		}
	}
	// The audit trail about her.
	if mt, err := writeAudit(ctx, tx, zw, orgID, p, pat); err != nil {
		return m, err
	} else if mt.Rows > 0 {
		m.Tables = append(m.Tables, mt)
	}
	if err := writeEntry(zw, "MANIFEST.json", func(w io.Writer) error {
		enc := json.NewEncoder(w)
		enc.SetIndent("", "  ")
		return enc.Encode(m)
	}); err != nil {
		return m, err
	}
	if err := writeEntry(zw, "README.txt", func(w io.Writer) error { _, err := io.WriteString(w, personReadme(m)); return err }); err != nil {
		return m, err
	}
	return m, zw.Close()
}

func writePersonTable(ctx context.Context, tx pgx.Tx, zw *zip.Writer, t ExportTable, args []any, why string) (PersonManifestRow, error) {
	mt := PersonManifestRow{Name: t.Name, File: t.Name + ".jsonl", Why: why, Redacted: t.Redacted}
	drop := append(append([]string{}, t.Redacted...), t.Derived...)
	rows, err := tx.Query(ctx, `SELECT to_jsonb(t) - $5::text[] FROM `+ident(t.Name)+` t WHERE `+t.Scope+padParams+` ORDER BY t.ctid`,
		append(append([]any{}, args...), drop)...)
	if err != nil {
		return mt, fmt.Errorf("tenantdata: export person %s: %w", t.Name, err)
	}
	return streamRows(rows, zw, mt, t.Redacted)
}

func writeMentions(ctx context.Context, tx pgx.Tx, zw *zip.Writer, mc MentionColumn, pat string, args []any) (PersonManifestRow, error) {
	name := "mentions_" + mc.Table + "_" + mc.Column
	mt := PersonManifestRow{Name: name, File: name + ".jsonl", Why: "records that quote her name, e-mail or id"}
	skip := ""
	if x := ExportRowSkip[mc.Table]; x != "" {
		skip = " AND NOT (" + x + ")"
	}
	rows, err := tx.Query(ctx, `SELECT jsonb_build_object('table', $5::text, 'column', $6::text, 'text', `+mentionExpr(mc)+`)
		FROM `+ident(mc.Table)+` t WHERE `+mentionExpr(mc)+` ~* $4`+skip+` AND ROW($1::text, $2::text, $3::text) IS NOT NULL`,
		args[0], args[1], args[2], pat, mc.Table, mc.Column)
	if err != nil {
		return mt, fmt.Errorf("tenantdata: export mentions %s.%s: %w", mc.Table, mc.Column, err)
	}
	return streamRows(rows, zw, mt, nil)
}

func writeAudit(ctx context.Context, tx pgx.Tx, zw *zip.Writer, orgID string, p PersonRef, pat string) (PersonManifestRow, error) {
	mt := PersonManifestRow{Name: "audit_logs", File: "audit_logs.jsonl", Why: "audit entries about her (the trail itself is kept; see the erasure)"}
	rows, err := tx.Query(ctx, `SELECT to_jsonb(a) FROM audit_logs a WHERE a.org_id = $1 AND (a.actor = $2 OR a.entity_id = $2 OR a.details::text ~* $3) ORDER BY a.seq NULLS FIRST, a.ts`,
		orgID, p.ID, pat)
	if err != nil {
		return mt, fmt.Errorf("tenantdata: export person audit: %w", err)
	}
	return streamRows(rows, zw, mt, nil)
}

// streamRows writes the one-column JSON rows as a JSON Lines file (redacted columns marked) and closes rows.
func streamRows(rows pgx.Rows, zw *zip.Writer, mt PersonManifestRow, redacted []string) (PersonManifestRow, error) {
	defer rows.Close()
	f, err := zw.CreateHeader(&zip.FileHeader{Name: mt.File, Method: zip.Deflate, Modified: time.Now().UTC()})
	if err != nil {
		return mt, err
	}
	bw := bufio.NewWriterSize(f, 64<<10)
	for rows.Next() {
		var doc []byte
		if err := rows.Scan(&doc); err != nil {
			return mt, err
		}
		if len(redacted) > 0 {
			obj := map[string]json.RawMessage{}
			if err := json.Unmarshal(doc, &obj); err != nil {
				return mt, err
			}
			for _, c := range redacted {
				obj[c] = json.RawMessage(`"` + Redacted + `"`)
			}
			if doc, err = json.Marshal(obj); err != nil {
				return mt, err
			}
		}
		if _, err := bw.Write(append(doc, '\n')); err != nil {
			return mt, err
		}
		mt.Rows++
	}
	if err := rows.Err(); err != nil {
		return mt, err
	}
	return mt, bw.Flush()
}

func personReadme(m PersonManifest) string {
	var b strings.Builder
	fmt.Fprintf(&b, "mymlflow Office - data about one person / Datos de una persona\n\n")
	fmt.Fprintf(&b, "Organization: %s\nGenerated at: %s\n\n", m.Organization.Name, m.GeneratedAt.Format(time.RFC3339))
	b.WriteString(`WHAT THIS CONTAINS
account.json (account without the password), then one JSON Lines file per kind of record that is the person's or that
names the person: memberships, chats and messages, notes kept about the person, requests and approvals she made or
decided, files and versions she created (records, not the file bytes), and the audit entries about her. Files named
mentions_* quote her name, e-mail or id in the text of other records. Secrets are never exported ([REDACTED]).

QUÉ CONTIENE (es)
La cuenta (sin contraseña) y un archivo JSON Lines por cada tipo de registro que es de la persona o la nombra: su
pertenencia a la empresa, sus chats y mensajes, las notas guardadas sobre ella, las solicitudes y aprobaciones que hizo o
decidió, los archivos y versiones que creó (los registros, no el contenido de los archivos) y las entradas de auditoría
sobre ella. Los archivos mentions_* citan su nombre, correo o identificador en el texto de otros registros.

FILES / ARCHIVOS (rows)
`)
	for _, t := range m.Tables {
		fmt.Fprintf(&b, "  %-44s %8d\n", t.File, t.Rows)
	}
	return b.String()
}
