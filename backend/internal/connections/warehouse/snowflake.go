package warehouse

import (
	"context"
	"encoding/json"
	"net/http"
	"regexp"
	"time"

	"aiworkforce/backend/internal/connections"
)

// Snowflake SQL API v2. Secret (JSON):
//
//	{"account":"myorg-myaccount","token":"<OAuth access token or programmatic access token>","token_type":"oauth|pat",
//	 "warehouse":"ANALYTICS_WH","role":"READONLY_ROLE","database":"SALES","schema":"PUBLIC"}
//
// With an OAuth token of a person the query runs with that person's role; the "role" field picks which one. The
// host is always <account>.snowflakecomputing.com: the account is validated, never taken as an address.
type snowflakeCfg struct {
	Account   string `json:"account"`
	Token     string `json:"token"`
	TokenType string `json:"token_type"`
	Warehouse string `json:"warehouse"`
	Role      string `json:"role"`
	Database  string `json:"database"`
	Schema    string `json:"schema"`
}

var (
	sfAccountRe = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$`)
	sfNameRe    = regexp.MustCompile(`^[^\x00-\x1f\x7f]{0,255}$`)
	// identRe validates a schema or table name that goes into one of our metadata statements.
	identRe = regexp.MustCompile(`^[A-Za-z0-9_$\-]{1,128}$`)
)

type snowflake struct {
	p   *Provider
	cfg snowflakeCfg
}

func newSnowflake(p *Provider, secret []byte) (backend, error) {
	var c snowflakeCfg
	if err := json.Unmarshal(secret, &c); err != nil || c.Token == "" || !sfAccountRe.MatchString(c.Account) {
		return nil, &connections.ProviderError{Code: CodeNotConfigured}
	}
	for _, v := range []string{c.Warehouse, c.Role, c.Database, c.Schema} {
		if !sfNameRe.MatchString(v) {
			return nil, &connections.ProviderError{Code: CodeNotConfigured}
		}
	}
	switch c.TokenType {
	case "", "oauth", "pat":
	default:
		return nil, &connections.ProviderError{Code: CodeNotConfigured}
	}
	return &snowflake{p: p, cfg: c}, nil
}

func (s *snowflake) account() string { return s.cfg.Account }

func (s *snowflake) base() string {
	if s.p.baseURL != "" {
		return s.p.baseURL
	}
	return "https://" + s.cfg.Account + ".snowflakecomputing.com"
}

func (s *snowflake) headers() map[string]string {
	tt := "OAUTH"
	if s.cfg.TokenType == "pat" {
		tt = "PROGRAMMATIC_ACCESS_TOKEN"
	}
	return map[string]string{"Authorization": "Bearer " + s.cfg.Token, "X-Snowflake-Authorization-Token-Type": tt}
}

type sfResponse struct {
	Code              string `json:"code"`
	Message           string `json:"message"`
	StatementHandle   string `json:"statementHandle"`
	ResultSetMetaData struct {
		NumRows int `json:"numRows"`
		RowType []struct {
			Name string `json:"name"`
			Type string `json:"type"`
		} `json:"rowType"`
	} `json:"resultSetMetaData"`
	Data [][]any `json:"data"`
}

// pollEvery is how often a running statement is asked about (a variable for the tests).
var pollEvery = 500 * time.Millisecond

func (s *snowflake) run(ctx context.Context, sql string) (result, error) {
	body := map[string]any{"statement": sql, "timeout": int(s.p.Limits.StatementTimeout / time.Second)}
	for k, v := range map[string]string{"warehouse": s.cfg.Warehouse, "role": s.cfg.Role, "database": s.cfg.Database, "schema": s.cfg.Schema} {
		if v != "" {
			body[k] = v
		}
	}
	status, raw, err := s.p.call(ctx, http.MethodPost, s.base()+"/api/v2/statements", s.headers(), body, "")
	handle := ""
	for polls := 0; ; polls++ {
		if err != nil {
			s.cancel(handle)
			return result{}, err
		}
		var r sfResponse
		_ = json.Unmarshal(raw, &r)
		if r.StatementHandle != "" {
			handle = r.StatementHandle
		}
		if status != http.StatusAccepted {
			return s.parse(status, r)
		}
		if handle == "" || polls >= 120 {
			s.cancel(handle)
			return result{}, context.DeadlineExceeded
		}
		// still running: ask again until the statement timeout (the context) ends it
		select {
		case <-ctx.Done():
			s.cancel(handle)
			return result{}, context.DeadlineExceeded
		case <-time.After(pollEvery):
		}
		status, raw, err = s.p.call(ctx, http.MethodGet, s.base()+"/api/v2/statements/"+handle, s.headers(), nil, "")
	}
}

func (s *snowflake) parse(status int, r sfResponse) (result, error) {
	if status == http.StatusOK {
		res := result{}
		for _, c := range r.ResultSetMetaData.RowType {
			res.Columns = append(res.Columns, column{c.Name, c.Type})
		}
		res.Rows = rowsOf(r.Data)
		// only the first partition is read: the rest of a big result is never downloaded
		if r.ResultSetMetaData.NumRows > len(res.Rows) {
			res.Truncated, res.TruncatedBy = true, "rows"
		}
		return res, nil
	}
	if err := statusErr(status); err != nil {
		return result{}, err
	}
	if r.Code == "000630" || status == http.StatusRequestTimeout {
		return result{}, context.DeadlineExceeded // statement or warehouse timeout
	}
	return result{}, &queryFailed{msg: r.Message}
}

// cancel stops a statement we stopped waiting for (best effort, short deadline of its own).
func (s *snowflake) cancel(handle string) {
	if handle == "" {
		return
	}
	ctx, stop := context.WithTimeout(context.Background(), 5*time.Second)
	defer stop()
	_, _, _ = s.p.call(ctx, http.MethodPost, s.base()+"/api/v2/statements/"+handle+"/cancel", s.headers(), nil, "")
}

func (s *snowflake) schemaSQL(schema, table string) (string, error) {
	q := "SELECT table_schema, table_name, column_name, data_type FROM information_schema.columns WHERE table_schema <> 'INFORMATION_SCHEMA'"
	for _, f := range []struct{ col, val string }{{"table_schema", schema}, {"table_name", table}} {
		if f.val == "" {
			continue
		}
		if !identRe.MatchString(f.val) {
			return "", &connections.ProviderError{Code: connections.CodeInvalidArgs}
		}
		q += " AND upper(" + f.col + ") = upper(" + quoteLit(f.val) + ")"
	}
	return q + " ORDER BY table_schema, table_name, ordinal_position LIMIT 5000", nil
}
