// Package warehouse holds the read-only cloud data warehouse sources: Snowflake, BigQuery and Databricks SQL
// (providers "snowflake", "bigquery", "databricks"; docs/architecture/data-warehouse-sources.md). They follow the
// pattern of the PostgreSQL source (package database): agents granted a connection can list what they may read
// (db.schema) and run one read statement (db.query), under limits on rows, bytes and time that are ours.
//
// Each warehouse is reached through its own HTTP API with net/http, without any SDK:
//
//	Snowflake    SQL API v2          POST /api/v2/statements
//	BigQuery     jobs.query (REST)   POST /bigquery/v2/projects/{project}/queries
//	Databricks   Statement Execution POST /api/2.0/sql/statements/
//
// The credential of a connection is ONE secret pasted by an admin: a small JSON document that holds the token (or
// the service account key) and where the warehouse is. It is stored sealed in the vault like every other secret
// (KindAPIKey, envelope encryption) and lent to the provider only for the duration of one call (Handle.Secret);
// it is never part of a response, an event, a log or a prompt. Nothing in this package calls any server of ours.
//
// Read-only is enforced in layers: (1) checkSQL (check.go, a conservative lexical check, see its comment for the
// limit); (2) the warehouse itself: BigQuery is asked for the bigquery.readonly scope only, and Snowflake and
// Databricks take the privileges of the role or token the admin gives (give them a read-only one); (3) our own caps.
//
// On behalf of the person: BigQuery and Databricks and Snowflake accept an OAuth access token of the person; the
// connection can hold one (field "token" or "access_token") and then every query runs with that person's rights.
// The OAuth consent flow itself is not run by us: the account URLs differ per customer (Snowflake account,
// Databricks workspace), so a single manifest cannot carry them. BigQuery otherwise uses a service account, which
// acts as the service account, not as a person (documented in the architecture note).
package warehouse

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/connections"
)

// The three provider ids.
const (
	Snowflake  = "snowflake"
	BigQuery   = "bigquery"
	Databricks = "databricks"
)

// Codes of this package besides the sql_* ones (check.go). Credentials that the warehouse rejects use the existing
// reauth_required code (the connection then asks for a new secret).
const (
	CodeNotConfigured = "wh_not_configured"
	CodeUnreachable   = "wh_unreachable"
	CodeQueryFailed   = "wh_query_failed"
)

// MaxTables bounds a schema listing.
const MaxTables = 300

// Limits bound one call. They are ours: the warehouse role cannot widen them.
type Limits struct {
	MaxRows          int
	MaxBytes         int
	MaxCellChars     int
	StatementTimeout time.Duration
}

// DefaultLimits are the limits of every query.
var DefaultLimits = Limits{MaxRows: 500, MaxBytes: 1 << 20, MaxCellChars: 2000, StatementTimeout: 30 * time.Second}

type column struct{ Name, Type string }

// result is a capped result set. A nil cell is SQL NULL.
type result struct {
	Columns     []column
	Rows        [][]*string
	Truncated   bool
	TruncatedBy string // rows | bytes
}

// queryFailed is the warehouse refusing or failing the statement (syntax, missing table, permission on an object).
// Its message is for the agent so it can fix the query; it is third-party text and goes through the sanitizer.
type queryFailed struct{ msg string }

func (e *queryFailed) Error() string { return CodeQueryFailed }

// backend is one warehouse reached with the credential of one call.
type backend interface {
	account() string
	// run sends one statement that already passed checkSQL (or one of our own metadata statements).
	run(ctx context.Context, sql string) (result, error)
	// schemaSQL builds the metadata statement of db.schema.
	schemaSQL(schema, table string) (string, error)
}

// Provider implements connections.Provider for one warehouse.
type Provider struct {
	manifest connections.Manifest
	kind     string
	dialect  dialect
	// Limits of every call (DefaultLimits unless a test narrows them).
	Limits Limits
	client *http.Client
	// Test hooks: when set they replace the public service addresses (an httptest server).
	baseURL  string
	tokenURL string
}

var _ connections.Provider = (*Provider)(nil)

// New builds the provider of one warehouse kind (Snowflake, BigQuery or Databricks).
func New(kind string) (*Provider, error) {
	var d dialect
	switch kind {
	case Snowflake:
		d = dialectSnowflake
	case BigQuery:
		d = dialectBigQuery
	case Databricks:
		d = dialectDatabricks
	default:
		return nil, fmt.Errorf("warehouse: unknown kind %q", kind)
	}
	ms, err := connections.LoadManifests()
	if err != nil {
		return nil, err
	}
	m, ok := ms[kind]
	if !ok {
		return nil, fmt.Errorf("warehouse: manifest %s missing", kind)
	}
	return &Provider{manifest: m, kind: kind, dialect: d, Limits: DefaultLimits, client: newClient(DefaultLimits)}, nil
}

// newClient never follows a redirect: a credential must not travel to another address.
func newClient(l Limits) *http.Client {
	return &http.Client{Timeout: l.StatementTimeout + 20*time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
}

func (p *Provider) Manifest() connections.Manifest { return p.manifest }

// The secret is pasted by an admin: there is no OAuth flow here.
func (p *Provider) AuthStart(connections.AuthStartIn) (string, error) {
	return "", &connections.ProviderError{Code: connections.CodeInvalidArgs}
}

func (p *Provider) AuthFinish(context.Context, connections.AuthFinishIn) (connections.Bundle, connections.Identity, error) {
	return connections.Bundle{}, connections.Identity{}, &connections.ProviderError{Code: connections.CodeInvalidArgs}
}

func (p *Provider) Refresh(_ context.Context, _ connections.OAuthApp, secret string) (connections.AccessToken, error) {
	return connections.StaticToken(secret)
}

// Revoke: the credential is revoked in the warehouse; revoking the connection crypto-shreds our copy.
func (p *Provider) Revoke(context.Context, connections.OAuthApp, string) error { return nil }

func (p *Provider) Open(h connections.Handle) connections.Executor { return &executor{p: p, h: h} }

// withBackend lends the secret for the duration of fn and builds the backend from it.
func (p *Provider) withBackend(ctx context.Context, h connections.Handle, fn func(backend) error) error {
	if h.Secret == nil {
		return &connections.ProviderError{Code: connections.CodeConnectionUnavailable}
	}
	return h.Secret(ctx, func(secret []byte) error {
		b, err := p.newBackend(secret)
		if err != nil {
			return err
		}
		return fn(b)
	})
}

func (p *Provider) newBackend(secret []byte) (backend, error) {
	switch p.kind {
	case Snowflake:
		return newSnowflake(p, secret)
	case BigQuery:
		return newBigQuery(p, secret)
	default:
		return newDatabricks(p, secret)
	}
}

// Test connects with the credential and runs SELECT 1.
func (p *Provider) Test(ctx context.Context, h connections.Handle) connections.TestResult {
	if h.Mode == connections.ModeSimulated {
		return connections.TestResult{OK: true, Account: "simulated@" + p.kind}
	}
	start := time.Now()
	res := connections.TestResult{}
	var account string
	err := p.withBackend(ctx, h, func(b backend) error {
		account = b.account()
		cctx, cancel := context.WithTimeout(ctx, p.Limits.StatementTimeout)
		defer cancel()
		_, err := b.run(cctx, "SELECT 1")
		return err
	})
	res.LatencyMS = int(time.Since(start).Milliseconds())
	if err != nil {
		res.Code = codeOf(err)
		return res
	}
	res.OK, res.Account = true, account
	return res
}

// codeOf is the stable code of an error of this package.
func codeOf(err error) string {
	var qf *queryFailed
	if errors.As(err, &qf) {
		return CodeQueryFailed
	}
	if errors.Is(err, context.DeadlineExceeded) {
		return CodeSQLTimeout
	}
	return connections.Classify(err).Code
}

// Query checks the statement and runs it under every rule of the package. A statement the warehouse refuses
// comes back as (result, failure message, nil) so the agent can correct it.
func (p *Provider) Query(ctx context.Context, h connections.Handle, sql string) (result, string, error) {
	clean, err := checkSQL(p.dialect, sql)
	if err != nil {
		return result{}, "", err
	}
	if h.Mode == connections.ModeSimulated {
		return simulatedRows(), "", nil
	}
	var res result
	err = p.withBackend(ctx, h, func(b backend) error {
		cctx, cancel := context.WithTimeout(ctx, p.Limits.StatementTimeout)
		defer cancel()
		r, err := b.run(cctx, clean)
		res = r
		return err
	})
	return p.finish(res, err)
}

// Schema lists the tables and columns the credential may read.
func (p *Provider) Schema(ctx context.Context, h connections.Handle, schema, table string) ([]string, bool, string, error) {
	if h.Mode == connections.ModeSimulated {
		return []string{"public.customers(id integer, name text, city text)", "public.orders(id integer, customer_id integer, total numeric)"}, false, "", nil
	}
	var res result
	err := p.withBackend(ctx, h, func(b backend) error {
		q, err := b.schemaSQL(schema, table)
		if err != nil {
			return err
		}
		cctx, cancel := context.WithTimeout(ctx, p.Limits.StatementTimeout)
		defer cancel()
		r, err := b.run(cctx, q)
		res = r
		return err
	})
	res, msg, err := p.finish(res, err)
	if err != nil || msg != "" {
		return nil, false, msg, err
	}
	return describeTables(res), res.Truncated, "", nil
}

// finish applies the caps and separates a refused statement (message for the agent) from a failure of the call.
func (p *Provider) finish(res result, err error) (result, string, error) {
	var qf *queryFailed
	switch {
	case errors.As(err, &qf):
		return result{}, qf.msg, nil
	case errors.Is(err, context.DeadlineExceeded):
		return result{}, "", &connections.ProviderError{Code: CodeSQLTimeout}
	case err != nil:
		return result{}, "", err
	}
	return capResult(res, p.Limits), "", nil
}

// capResult applies the row, byte and cell caps of our side.
func capResult(res result, l Limits) result {
	out := result{Columns: res.Columns, Truncated: res.Truncated, TruncatedBy: res.TruncatedBy}
	bytes := 0
	for _, row := range res.Rows {
		if len(out.Rows) >= l.MaxRows {
			out.Truncated, out.TruncatedBy = true, "rows"
			break
		}
		nr := make([]*string, len(row))
		size := 0
		for i, c := range row {
			if c == nil {
				continue
			}
			s := connections.Truncate(*c, l.MaxCellChars)
			nr[i] = &s
			size += len(s)
		}
		if bytes+size > l.MaxBytes {
			out.Truncated, out.TruncatedBy = true, "bytes"
			break
		}
		bytes += size
		out.Rows = append(out.Rows, nr)
	}
	if out.Truncated && out.TruncatedBy == "" {
		out.TruncatedBy = "rows"
	}
	return out
}

func str(s string) *string { return &s }

func simulatedRows() result {
	return result{Columns: []column{{"id", "int"}, {"name", "text"}, {"note", "text"}},
		Rows: [][]*string{{str("1"), str("Cliente simulado 1"), str("simulated row: connect the real warehouse to see real data")},
			{str("2"), str("Cliente simulado 2"), nil}, {str("3"), str("Cliente simulado 3"), nil}}}
}

// describeTables turns the rows (schema, table, column, type) of a metadata statement into one line per table.
func describeTables(res result) []string {
	order := []string{}
	cols := map[string][]string{}
	cell := func(r []*string, i int) string {
		if i < len(r) && r[i] != nil {
			return *r[i]
		}
		return ""
	}
	for _, r := range res.Rows {
		key := cell(r, 0) + "." + cell(r, 1)
		if _, ok := cols[key]; !ok {
			if len(order) >= MaxTables {
				continue
			}
			order = append(order, key)
		}
		cols[key] = append(cols[key], strings.TrimSpace(cell(r, 2)+" "+cell(r, 3)))
	}
	lines := make([]string, 0, len(order))
	for _, k := range order {
		if strings.HasSuffix(k, ".") { // a bare list of datasets or schemas: no table, no columns
			lines = append(lines, strings.TrimSuffix(k, "."))
			continue
		}
		lines = append(lines, k+"("+strings.Join(cols[k], ", ")+")")
	}
	sort.Strings(lines)
	return lines
}

func shortHash(s string) string {
	h := sha256.Sum256([]byte(s))
	return hex.EncodeToString(h[:6])
}

// ---- tool executor ----

type executor struct {
	p *Provider
	h connections.Handle
}

// maxPartChars keeps every part under the gateway's 4000-character limit of an untrusted body.
const maxPartChars = 3800

func (x *executor) Execute(ctx context.Context, c connections.ExecCall) (connections.ExecResult, error) {
	maxItems := c.MaxItems
	if maxItems <= 0 {
		maxItems = 10
	}
	switch strings.ToLower(c.Action) {
	case "schema":
		lines, truncated, msg, err := x.p.Schema(ctx, x.h, connections.ArgStr(c.Args, "schema", "dataset"), connections.ArgStr(c.Args, "table"))
		if err != nil {
			return connections.ExecResult{ResourceRef: "schema"}, err
		}
		if msg != "" {
			return failedResult("schema", msg), nil
		}
		if len(lines) == 0 {
			lines = append(lines, "(no hay tablas visibles para esta credencial)")
		}
		items, shown := parts("schema", lines, maxItems)
		for i := range items {
			items[i].Meta["tables_total"] = len(lines)
			items[i].Meta["tables_truncated"] = truncated || shown < len(lines)
		}
		return connections.ExecResult{Items: items, Summary: fmt.Sprintf("%d table(s)", len(lines)), ResourceRef: "schema"}, nil
	case "query":
		sql := connections.ArgStr(c.Args, "sql", "query")
		res, msg, err := x.p.Query(ctx, x.h, sql)
		ref := "query sha=" + shortHash(sql)
		if err != nil {
			return connections.ExecResult{ResourceRef: ref}, err
		}
		if msg != "" {
			return failedResult(ref, msg), nil
		}
		cols := make([]string, len(res.Columns))
		for i, f := range res.Columns {
			cols[i] = f.Name + " (" + f.Type + ")"
		}
		lines := []string{"columnas: " + strings.Join(cols, ", ")}
		for _, r := range res.Rows {
			b, _ := json.Marshal(r)
			lines = append(lines, string(b))
		}
		items, shown := parts("rows", lines, maxItems)
		rowsShown := max(shown-1, 0)
		for i := range items {
			items[i].Meta["rows_returned"] = len(res.Rows)
			items[i].Meta["rows_shown"] = rowsShown
			items[i].Meta["truncated"] = res.Truncated || rowsShown < len(res.Rows)
			if res.Truncated {
				items[i].Meta["truncated_by"] = res.TruncatedBy
			}
		}
		var n int64
		for _, l := range lines {
			n += int64(len(l))
		}
		return connections.ExecResult{Items: items, BytesIn: n, ResourceRef: fmt.Sprintf("%s rows=%d", ref, len(res.Rows)),
			Summary: fmt.Sprintf("%d row(s)", len(res.Rows))}, nil
	}
	return connections.ExecResult{}, connections.InvalidArgs()
}

// failedResult is what the agent gets when the warehouse refused the statement: the reason, to correct the query.
func failedResult(ref, msg string) connections.ExecResult {
	it := connections.Item{ID: "query-error", Meta: map[string]any{"code": CodeQueryFailed},
		Texts: []connections.Text{{Name: "body", Value: "la consulta fallo: " + connections.Truncate(msg, 400) +
			". Corrige la consulta (usa db.schema para ver tablas y columnas) y vuelve a pedirla."}}}
	return connections.ExecResult{Items: []connections.Item{it}, Summary: "query failed: " + CodeQueryFailed, ResourceRef: ref}
}

// parts packs lines into at most max items of at most maxPartChars characters each. It returns the items and how
// many lines they hold.
func parts(prefix string, lines []string, max int) ([]connections.Item, int) {
	var out []connections.Item
	var b strings.Builder
	shown := 0
	flush := func() {
		if b.Len() == 0 {
			return
		}
		out = append(out, connections.Item{ID: fmt.Sprintf("%s-%d", prefix, len(out)+1), Meta: map[string]any{"part": len(out) + 1},
			Texts: []connections.Text{{Name: "body", Value: b.String()}}})
		b.Reset()
	}
	for _, l := range lines {
		l = connections.Truncate(l, maxPartChars)
		if b.Len() > 0 && b.Len()+1+len(l) > maxPartChars {
			flush()
		}
		if len(out) >= max {
			break
		}
		if b.Len() > 0 {
			b.WriteByte('\n')
		}
		b.WriteString(l)
		shown++
	}
	if len(out) < max {
		flush()
	}
	return out, shown
}
