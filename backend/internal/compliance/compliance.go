// Package compliance is the search and the export of the legal department: an owner (or an administrator the owner
// allowed) looks for conversations, requests, approvals and audit entries by person, department, dates and text,
// and downloads them as a ZIP of readable JSON and CSV files with an index. Every search and every export is
// written to the audit trail by the caller (who, what, when).
package compliance

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/csv"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/legalhold"
)

// The kinds of data that can be searched.
const (
	KindConversations = "conversations"
	KindRequests      = "requests"
	KindApprovals     = "approvals"
	KindAudit         = "audit"
)

// Kinds lists them in the order of the export.
var Kinds = []string{KindConversations, KindRequests, KindApprovals, KindAudit}

// Limits of one export.
const (
	// MaxRows is the most rows of one kind an export may hold: beyond it the search must be narrowed.
	MaxRows = 20000
	// MaxBytes is the most the files may weigh before compression.
	MaxBytes = 48 << 20
	// PreviewRows is how many rows of each kind the search screen shows.
	PreviewRows = 20
	maxText     = 200
)

// ErrTooLarge means the result is too big for one export: narrow the dates, the person or the text.
var ErrTooLarge = errors.New("compliance: too many results for one export, narrow the search")

// Query is what the legal department asks for.
type Query struct {
	Person     string     `json:"person"`     // user id ("" = anybody)
	Department string     `json:"department"` // office/department id ("" = every one)
	From       *time.Time `json:"from"`
	To         *time.Time `json:"to"` // exclusive
	Text       string     `json:"text"`
	Kinds      []string   `json:"kinds"` // empty = all

	// The three fields below are never read from a client: the server sets them (the guard of the search).
	//
	// Reader is who asks (the log of reads of personal chats names them) and Via what they read through.
	Reader string `json:"-"`
	Via    string `json:"-"`
	// ExcludeIDs are the departments and agents the reader has no access to (private departments without an active
	// exceptional access): nothing of them comes out, whatever else the query names.
	ExcludeIDs []string `json:"-"`
}

// Filter is a Query with the people, agents and departments resolved to ids. nil slices mean "no filter".
type Filter struct {
	PersonIDs []string
	DeptIDs   []string
	From, To  *time.Time
	Text      string
	// ExcludeIDs: departments and agents left out of every kind (see Query.ExcludeIDs).
	ExcludeIDs []string
	// ChatOwners are the people whose PERSONAL chats (private threads) may be read; a personal chat of anybody else
	// never comes out. nil = nobody's: the default is that a personal chat is its owner's alone (chatread).
	ChatOwners []string
}

// Table is one kind of result, readable as it is: the columns and the rows of text.
type Table struct {
	Columns []string
	Rows    [][]string
}

// Source reads the data (Postgres in production).
type Source interface {
	// Count returns how many rows each kind has for the filter.
	Count(ctx context.Context, org string, f Filter) (map[string]int, error)
	// Rows returns at most limit rows of one kind, oldest first.
	Rows(ctx context.Context, org string, f Filter, kind string, limit int) (Table, error)
}

// PrivateOwnerLister is implemented by a Source that keeps personal chats: it names the owners of the personal chats
// the filter matches (the filter's own ChatOwners ignored), so the policy can decide on each of them.
type PrivateOwnerLister interface {
	PrivateOwners(ctx context.Context, org string, f Filter) ([]string, error)
}

// ChatPolicy is the company's rule on reading the personal chats of the people (internal/chatread).
type ChatPolicy interface {
	// Allow returns the owners, of those given, whose personal chats the reader may read.
	Allow(ctx context.Context, org, reader string, owners []string) ([]string, error)
	// Read records that a query of reader included the personal chats of owners (before the result leaves).
	Read(ctx context.Context, org, reader, via string, owners []string) error
}

// Service runs the searches and the exports.
type Service struct {
	Source Source
	Expand legalhold.Expander // turns a department or a person into the ids their work carries (optional)
	// ChatPolicy decides whose personal chats come out. nil: nobody's (a personal chat is its owner's alone).
	ChatPolicy ChatPolicy
	Now        func() time.Time
	// MaxRows and MaxBytes override the limits (tests).
	MaxRows  int
	MaxBytes int
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) maxRows() int {
	if s.MaxRows > 0 {
		return s.MaxRows
	}
	return MaxRows
}

func (s *Service) maxBytes() int {
	if s.MaxBytes > 0 {
		return s.MaxBytes
	}
	return MaxBytes
}

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: "+format, append([]any{domain.ErrInvalid}, a...)...)
}

func (q Query) kinds() ([]string, error) {
	if len(q.Kinds) == 0 {
		return Kinds, nil
	}
	var out []string
	for _, k := range Kinds { // keep the export order
		for _, w := range q.Kinds {
			if w == k {
				out = append(out, k)
				break
			}
		}
	}
	for _, w := range q.Kinds {
		ok := false
		for _, k := range Kinds {
			ok = ok || w == k
		}
		if !ok {
			return nil, invalid("unknown kind %q", w)
		}
	}
	return out, nil
}

// Resolve checks the query and turns it into a Filter.
func (s *Service) Resolve(ctx context.Context, org string, q Query) (Filter, []string, error) {
	var f Filter
	kinds, err := q.kinds()
	if err != nil {
		return f, nil, err
	}
	q.Text = strings.TrimSpace(q.Text)
	if len([]rune(q.Text)) > maxText {
		return f, nil, invalid("the text to look for is too long")
	}
	if q.From != nil && q.To != nil && !q.To.After(*q.From) {
		return f, nil, invalid("the end date must be after the start date")
	}
	f.From, f.To, f.Text = q.From, q.To, q.Text
	f.ExcludeIDs = q.ExcludeIDs
	if p := strings.TrimSpace(q.Person); p != "" {
		f.PersonIDs = []string{p}
	}
	if d := strings.TrimSpace(q.Department); d != "" {
		f.DeptIDs = []string{d}
		if s.Expand != nil {
			ids, err := s.Expand.Expand(ctx, org, []legalhold.Hold{{Scope: legalhold.ScopeDepartment, Target: d}})
			if err != nil {
				return f, nil, err
			}
			f.DeptIDs = ids
		}
	}
	return f, kinds, nil
}

// scopeChats limits the personal chats of the filter to the owners the policy lets the reader read and returns them
// (what has to be recorded as read when the result carries conversations).
func (s *Service) scopeChats(ctx context.Context, org string, q Query, f *Filter) ([]string, error) {
	f.ChatOwners = nil
	l, ok := s.Source.(PrivateOwnerLister)
	if !ok || s.ChatPolicy == nil {
		return nil, nil
	}
	owners, err := l.PrivateOwners(ctx, org, *f)
	if err != nil || len(owners) == 0 {
		return nil, err
	}
	allowed, err := s.ChatPolicy.Allow(ctx, org, q.Reader, owners)
	if err != nil {
		return nil, err
	}
	f.ChatOwners = allowed
	return allowed, nil
}

// convCount is how many conversation rows the result will carry (0 when the kind was not asked for).
func convCount(kinds []string, counts map[string]int) int {
	for _, k := range kinds {
		if k == KindConversations {
			return counts[KindConversations]
		}
	}
	return 0
}

// recordReads writes the log of the reads of personal chats when the result has conversations.
func (s *Service) recordReads(ctx context.Context, org string, q Query, owners []string, conversations int) error {
	if s.ChatPolicy == nil || len(owners) == 0 || conversations == 0 {
		return nil
	}
	via := q.Via
	if via == "" {
		via = "compliance"
	}
	return s.ChatPolicy.Read(ctx, org, q.Reader, via, owners)
}

// Summary is the answer of a search: the number of rows of each kind and a first look.
type Summary struct {
	Counts  map[string]int      `json:"counts"`
	Preview map[string][]Record `json:"preview"`
	// TooLarge lists the kinds that exceed one export.
	TooLarge []string `json:"too_large"`
	Limit    int      `json:"limit"`
}

// Record is one row shown as a set of named values.
type Record map[string]string

func (t Table) records() []Record {
	out := make([]Record, 0, len(t.Rows))
	for _, r := range t.Rows {
		rec := Record{}
		for i, c := range t.Columns {
			if i < len(r) {
				rec[c] = r[i]
			}
		}
		out = append(out, rec)
	}
	return out
}

// Search counts what the query finds and returns the first rows of each kind.
func (s *Service) Search(ctx context.Context, org string, q Query) (Summary, error) {
	f, kinds, err := s.Resolve(ctx, org, q)
	if err != nil {
		return Summary{}, err
	}
	owners, err := s.scopeChats(ctx, org, q, &f)
	if err != nil {
		return Summary{}, err
	}
	counts, err := s.Source.Count(ctx, org, f)
	if err != nil {
		return Summary{}, err
	}
	if err := s.recordReads(ctx, org, q, owners, convCount(kinds, counts)); err != nil {
		return Summary{}, err
	}
	sum := Summary{Counts: map[string]int{}, Preview: map[string][]Record{}, TooLarge: []string{}, Limit: s.maxRows()}
	for _, k := range kinds {
		sum.Counts[k] = counts[k]
		if counts[k] > s.maxRows() {
			sum.TooLarge = append(sum.TooLarge, k)
		}
		t, err := s.Source.Rows(ctx, org, f, k, PreviewRows)
		if err != nil {
			return Summary{}, err
		}
		sum.Preview[k] = t.records()
	}
	return sum, nil
}

// Manifest is what an export contains: it is the index of the ZIP and the entry of the audit trail.
type Manifest struct {
	Org         string            `json:"organization"`
	GeneratedAt time.Time         `json:"generated_at"`
	GeneratedBy string            `json:"generated_by"`
	Filters     map[string]string `json:"filters"`
	Counts      map[string]int    `json:"counts"`
	Files       []ManifestFile    `json:"files"`
	Bytes       int               `json:"bytes"`
	Note        string            `json:"note"`
}

// ManifestFile is one file of the ZIP.
type ManifestFile struct {
	Name   string `json:"name"`
	Kind   string `json:"kind"`
	Format string `json:"format"`
	Rows   int    `json:"rows"`
	Bytes  int    `json:"bytes"`
	SHA256 string `json:"sha256"`
}

var fileNames = map[string]string{
	KindConversations: "conversaciones", KindRequests: "pedidos", KindApprovals: "aprobaciones", KindAudit: "auditoria",
}

// csvSafe keeps a spreadsheet from running a cell as a formula.
func csvSafe(v string) string {
	if v != "" && strings.ContainsRune("=+-@\t\r", rune(v[0])) {
		return "'" + v
	}
	return v
}

func (t Table) csv() ([]byte, error) {
	var b bytes.Buffer
	b.WriteString("\xef\xbb\xbf") // so a spreadsheet reads the accents
	w := csv.NewWriter(&b)
	if err := w.Write(t.Columns); err != nil {
		return nil, err
	}
	for _, r := range t.Rows {
		row := make([]string, len(r))
		for i, v := range r {
			row[i] = csvSafe(v)
		}
		if err := w.Write(row); err != nil {
			return nil, err
		}
	}
	w.Flush()
	return b.Bytes(), w.Error()
}

func (t Table) json() ([]byte, error) {
	return json.MarshalIndent(t.records(), "", " ")
}

func filterLabels(q Query) map[string]string {
	m := map[string]string{"persona": q.Person, "departamento": q.Department, "texto": strings.TrimSpace(q.Text)}
	if q.From != nil {
		m["desde"] = q.From.UTC().Format(time.RFC3339)
	}
	if q.To != nil {
		m["hasta"] = q.To.UTC().Format(time.RFC3339)
	}
	for k, v := range m {
		if v == "" {
			delete(m, k)
		}
	}
	return m
}

// Export writes the ZIP of the query to w and returns its manifest (the caller records it in the audit trail). The
// ZIP is built in memory and checked against the limits first, so nothing is written when it is too large.
func (s *Service) Export(ctx context.Context, org, by string, q Query, w io.Writer) (Manifest, error) {
	f, kinds, err := s.Resolve(ctx, org, q)
	if err != nil {
		return Manifest{}, err
	}
	owners, err := s.scopeChats(ctx, org, q, &f)
	if err != nil {
		return Manifest{}, err
	}
	counts, err := s.Source.Count(ctx, org, f)
	if err != nil {
		return Manifest{}, err
	}
	if err := s.recordReads(ctx, org, q, owners, convCount(kinds, counts)); err != nil {
		return Manifest{}, err
	}
	for _, k := range kinds {
		if counts[k] > s.maxRows() {
			return Manifest{}, fmt.Errorf("%w: %s has %d rows (the limit is %d)", ErrTooLarge, k, counts[k], s.maxRows())
		}
	}
	m := Manifest{Org: org, GeneratedAt: s.now(), GeneratedBy: by, Filters: filterLabels(q), Counts: map[string]int{}, Files: []ManifestFile{},
		Note: "Las fechas están en UTC. Cada archivo se entrega en JSON y en CSV (UTF-8, ábrelo con Excel o cualquier hoja de cálculo)."}
	type file struct {
		name string
		data []byte
	}
	var files []file
	total := 0
	for _, k := range kinds {
		t, err := s.Source.Rows(ctx, org, f, k, s.maxRows()+1)
		if err != nil {
			return Manifest{}, err
		}
		if len(t.Rows) > s.maxRows() {
			return Manifest{}, fmt.Errorf("%w: %s has more than %d rows", ErrTooLarge, k, s.maxRows())
		}
		m.Counts[k] = len(t.Rows)
		jb, err := t.json()
		if err != nil {
			return Manifest{}, err
		}
		cb, err := t.csv()
		if err != nil {
			return Manifest{}, err
		}
		for _, x := range []struct {
			ext, format string
			data        []byte
		}{{".json", "json", jb}, {".csv", "csv", cb}} {
			total += len(x.data)
			if total > s.maxBytes() {
				return Manifest{}, fmt.Errorf("%w: the files would weigh more than %d MB", ErrTooLarge, s.maxBytes()>>20)
			}
			sum := sha256.Sum256(x.data)
			name := fileNames[k] + x.ext
			files = append(files, file{name, x.data})
			m.Files = append(m.Files, ManifestFile{Name: name, Kind: k, Format: x.format, Rows: len(t.Rows), Bytes: len(x.data), SHA256: hex.EncodeToString(sum[:])})
		}
	}
	m.Bytes = total
	idx, err := json.MarshalIndent(m, "", " ")
	if err != nil {
		return Manifest{}, err
	}
	zw := zip.NewWriter(w)
	stamp := m.GeneratedAt
	put := func(name string, data []byte) error {
		h := &zip.FileHeader{Name: name, Method: zip.Deflate, Modified: stamp}
		fw, err := zw.CreateHeader(h)
		if err != nil {
			return err
		}
		_, err = fw.Write(data)
		return err
	}
	if err := put("indice.json", idx); err != nil {
		return Manifest{}, err
	}
	if err := put("indice.txt", []byte(m.text())); err != nil {
		return Manifest{}, err
	}
	for _, x := range files {
		if err := put(x.name, x.data); err != nil {
			return Manifest{}, err
		}
	}
	return m, zw.Close()
}

var kindTitles = map[string]string{
	KindConversations: "Conversaciones", KindRequests: "Pedidos", KindApprovals: "Aprobaciones", KindAudit: "Auditoría",
}

// text is the index a person reads first.
func (m Manifest) text() string {
	var b strings.Builder
	fmt.Fprintf(&b, "Exportación de cumplimiento\n===========================\n\n")
	fmt.Fprintf(&b, "Generada: %s (UTC)\nPor: %s\nOrganización: %s\n\n", m.GeneratedAt.Format("2006-01-02 15:04:05"), m.GeneratedBy, m.Org)
	b.WriteString("Búsqueda\n--------\n")
	if len(m.Filters) == 0 {
		b.WriteString("Sin filtros: todo lo de la empresa.\n")
	}
	for _, k := range []string{"persona", "departamento", "desde", "hasta", "texto"} {
		if v, ok := m.Filters[k]; ok {
			fmt.Fprintf(&b, "%s: %s\n", k, v)
		}
	}
	b.WriteString("\nContenido\n---------\n")
	for _, k := range Kinds {
		if n, ok := m.Counts[k]; ok {
			fmt.Fprintf(&b, "%s: %d filas -> %s.json y %s.csv\n", kindTitles[k], n, fileNames[k], fileNames[k])
		}
	}
	b.WriteString("\nHuellas (SHA-256)\n-----------------\n")
	for _, f := range m.Files {
		fmt.Fprintf(&b, "%s  %s\n", f.SHA256, f.Name)
	}
	b.WriteString("\n" + m.Note + "\n")
	return b.String()
}

// Audit is the metadata the caller writes to the audit trail for an export: what was asked and what left.
func (m Manifest) Audit() map[string]any {
	files := make([]string, 0, len(m.Files))
	for _, f := range m.Files {
		files = append(files, f.Name+":"+f.SHA256[:12])
	}
	return map[string]any{"filters": m.Filters, "counts": m.Counts, "bytes": m.Bytes, "files": files}
}
