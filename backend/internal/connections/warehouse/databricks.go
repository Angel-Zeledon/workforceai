package warehouse

import (
	"context"
	"encoding/json"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"aiworkforce/backend/internal/connections"
)

// Databricks SQL Statement Execution API. Secret (JSON):
//
//	{"host":"adb-123456789.1.azuredatabricks.net","warehouse_id":"abcdef0123456789","token":"<personal access token or
//	 OAuth access token>","catalog":"main","schema":"default"}
//
// With an OAuth token of a person (U2M) the statement runs with that person's Unity Catalog privileges; with a
// service principal token, with the service principal's. The host must be a Databricks domain: it is never an
// arbitrary address.
type databricksCfg struct {
	Host        string `json:"host"`
	WarehouseID string `json:"warehouse_id"`
	Token       string `json:"token"`
	Catalog     string `json:"catalog"`
	Schema      string `json:"schema"`
}

var (
	dbxHostRe  = regexp.MustCompile(`^[a-z0-9][a-z0-9.-]{0,200}$`)
	dbxWhRe    = regexp.MustCompile(`^[A-Za-z0-9]{4,64}$`)
	dbxNameRe  = regexp.MustCompile(`^[^\x00-\x1f\x7f]{0,255}$`)
	dbxDomains = []string{".databricks.com", ".azuredatabricks.net", ".databricks.azure.cn", ".databricks.azure.us"}
)

type databricks struct {
	p   *Provider
	cfg databricksCfg
}

func newDatabricks(p *Provider, secret []byte) (backend, error) {
	var c databricksCfg
	if err := json.Unmarshal(secret, &c); err != nil || c.Token == "" {
		return nil, &connections.ProviderError{Code: CodeNotConfigured}
	}
	c.Host = strings.TrimSuffix(strings.ToLower(strings.TrimSpace(strings.TrimPrefix(strings.TrimPrefix(strings.TrimSpace(c.Host), "https://"), "http://"))), "/")
	okHost := false
	for _, d := range dbxDomains {
		okHost = okHost || strings.HasSuffix(c.Host, d)
	}
	if !okHost || !dbxHostRe.MatchString(c.Host) || !dbxWhRe.MatchString(c.WarehouseID) || !dbxNameRe.MatchString(c.Catalog) || !dbxNameRe.MatchString(c.Schema) {
		return nil, &connections.ProviderError{Code: CodeNotConfigured}
	}
	return &databricks{p: p, cfg: c}, nil
}

func (d *databricks) account() string { return d.cfg.Host + "/" + d.cfg.WarehouseID }

func (d *databricks) base() string {
	if d.p.baseURL != "" {
		return d.p.baseURL
	}
	return "https://" + d.cfg.Host
}

type dbxResponse struct {
	Message   string `json:"message"`
	ErrorCode string `json:"error_code"`
	Status    struct {
		State string `json:"state"`
		Error struct {
			ErrorCode string `json:"error_code"`
			Message   string `json:"message"`
		} `json:"error"`
	} `json:"status"`
	Manifest struct {
		Truncated bool `json:"truncated"`
		Schema    struct {
			Columns []struct {
				Name     string `json:"name"`
				TypeText string `json:"type_text"`
			} `json:"columns"`
		} `json:"schema"`
	} `json:"manifest"`
	Result struct {
		DataArray [][]any `json:"data_array"`
	} `json:"result"`
}

func (d *databricks) run(ctx context.Context, sql string) (result, error) {
	// wait_timeout takes 5s..50s; a statement still running then is cancelled by the server (on_wait_timeout)
	wait := int(d.p.Limits.StatementTimeout / time.Second)
	wait = min(max(wait, 5), 50)
	body := map[string]any{"statement": sql, "warehouse_id": d.cfg.WarehouseID, "wait_timeout": strconv.Itoa(wait) + "s",
		"on_wait_timeout": "CANCEL", "disposition": "INLINE", "format": "JSON_ARRAY",
		"row_limit": d.p.Limits.MaxRows, "byte_limit": d.p.Limits.MaxBytes}
	if d.cfg.Catalog != "" {
		body["catalog"] = d.cfg.Catalog
	}
	if d.cfg.Schema != "" {
		body["schema"] = d.cfg.Schema
	}
	status, raw, err := d.p.call(ctx, http.MethodPost, d.base()+"/api/2.0/sql/statements/",
		map[string]string{"Authorization": "Bearer " + d.cfg.Token}, body, "")
	if err != nil {
		return result{}, err
	}
	var r dbxResponse
	_ = json.Unmarshal(raw, &r)
	if status != http.StatusOK {
		if err := statusErr(status); err != nil {
			return result{}, err
		}
		return result{}, &queryFailed{msg: r.Message}
	}
	switch r.Status.State {
	case "SUCCEEDED":
		res := result{Truncated: r.Manifest.Truncated}
		if res.Truncated {
			res.TruncatedBy = "rows"
		}
		for _, c := range r.Manifest.Schema.Columns {
			res.Columns = append(res.Columns, column{c.Name, c.TypeText})
		}
		res.Rows = rowsOf(r.Result.DataArray)
		return res, nil
	case "FAILED":
		if r.Status.Error.ErrorCode == "PERMISSION_DENIED" && strings.Contains(strings.ToLower(r.Status.Error.Message), "token") {
			return result{}, &connections.ProviderError{Code: connections.CodeReauthRequired}
		}
		return result{}, &queryFailed{msg: r.Status.Error.Message}
	default: // CANCELED (our wait_timeout), CLOSED, still PENDING or RUNNING
		return result{}, context.DeadlineExceeded
	}
}

func (d *databricks) schemaSQL(schema, table string) (string, error) {
	cat := ""
	if d.cfg.Catalog != "" {
		if !identRe.MatchString(d.cfg.Catalog) {
			return "", &connections.ProviderError{Code: CodeNotConfigured}
		}
		cat = "`" + d.cfg.Catalog + "`."
	}
	q := "SELECT table_schema, table_name, column_name, data_type FROM " + cat + "information_schema.columns WHERE table_schema <> 'information_schema'"
	for _, f := range []struct{ col, val string }{{"table_schema", schema}, {"table_name", table}} {
		if f.val == "" {
			continue
		}
		if !identRe.MatchString(f.val) {
			return "", &connections.ProviderError{Code: connections.CodeInvalidArgs}
		}
		q += " AND lower(" + f.col + ") = lower(" + quoteLit(f.val) + ")"
	}
	return q + " ORDER BY table_schema, table_name, ordinal_position LIMIT 5000", nil
}
