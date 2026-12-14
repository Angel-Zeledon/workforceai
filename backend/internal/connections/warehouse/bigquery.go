package warehouse

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"time"

	"aiworkforce/backend/internal/connections"
)

// BigQuery jobs.query (REST). Secret (JSON), one of two ways to authenticate:
//
//	{"project_id":"my-project","location":"EU","max_bytes_billed":10737418240,
//	 "service_account":{"client_email":"reader@my-project.iam.gserviceaccount.com","private_key":"-----BEGIN PRIVATE KEY-----..."}}
//
// A service account acts as the service account, not as a person (BigQuery has no per-person delegation without a
// Google OAuth client of the customer). To run as a person, paste that person's OAuth access token instead:
//
//	{"project_id":"my-project","access_token":"ya29...."}
//
// The service account key signs a JWT here (RS256) that is exchanged for a token asking ONLY for the
// bigquery.readonly scope, so BigQuery itself refuses writes. maximumBytesBilled (default 10 GiB) bounds the cost of
// one query. The token endpoint is fixed (https://oauth2.googleapis.com/token): the token_uri of the key file is
// ignored on purpose.
type bigqueryCfg struct {
	ProjectID      string `json:"project_id"`
	Location       string `json:"location"`
	Dataset        string `json:"dataset"` // optional default dataset: the explorer starts there and unqualified tables resolve to it
	MaxBytesBilled int64  `json:"max_bytes_billed"`
	AccessToken    string `json:"access_token"`
	ServiceAccount struct {
		ClientEmail string `json:"client_email"`
		PrivateKey  string `json:"private_key"`
	} `json:"service_account"`
}

const (
	bqScope            = "https://www.googleapis.com/auth/bigquery.readonly"
	bqTokenURL         = "https://oauth2.googleapis.com/token"
	bqBase             = "https://bigquery.googleapis.com"
	bqDefaultMaxBilled = int64(10) << 30
)

var (
	bqProjectRe  = regexp.MustCompile(`^[a-z][a-z0-9.:-]{4,100}$`)
	bqLocationRe = regexp.MustCompile(`^[A-Za-z0-9-]{2,40}$`)
)

type bigquery struct {
	p   *Provider
	cfg bigqueryCfg
	key *rsa.PrivateKey
}

func newBigQuery(p *Provider, secret []byte) (backend, error) {
	var c bigqueryCfg
	bad := &connections.ProviderError{Code: CodeNotConfigured}
	if err := json.Unmarshal(secret, &c); err != nil || !bqProjectRe.MatchString(c.ProjectID) {
		return nil, bad
	}
	if c.Location != "" && !bqLocationRe.MatchString(c.Location) {
		return nil, bad
	}
	if c.Dataset != "" && !identRe.MatchString(c.Dataset) {
		return nil, bad
	}
	if c.MaxBytesBilled <= 0 {
		c.MaxBytesBilled = bqDefaultMaxBilled
	}
	b := &bigquery{p: p, cfg: c}
	if c.AccessToken != "" {
		return b, nil
	}
	blk, _ := pem.Decode([]byte(c.ServiceAccount.PrivateKey))
	if blk == nil || c.ServiceAccount.ClientEmail == "" {
		return nil, bad
	}
	if k, err := x509.ParsePKCS8PrivateKey(blk.Bytes); err == nil {
		rk, ok := k.(*rsa.PrivateKey)
		if !ok {
			return nil, bad
		}
		b.key = rk
	} else if rk, err := x509.ParsePKCS1PrivateKey(blk.Bytes); err == nil {
		b.key = rk
	} else {
		return nil, bad
	}
	return b, nil
}

func (b *bigquery) account() string {
	if b.cfg.ServiceAccount.ClientEmail != "" && b.cfg.AccessToken == "" {
		return b.cfg.ServiceAccount.ClientEmail + " @ " + b.cfg.ProjectID
	}
	return b.cfg.ProjectID
}

func (b *bigquery) base() string {
	if b.p.baseURL != "" {
		return b.p.baseURL
	}
	return bqBase
}

func b64(raw []byte) string { return base64.RawURLEncoding.EncodeToString(raw) }

// token returns the bearer token: the pasted one, or a read-only one minted from the service account key.
func (b *bigquery) token(ctx context.Context) (string, error) {
	if b.cfg.AccessToken != "" {
		return b.cfg.AccessToken, nil
	}
	aud := bqTokenURL
	if b.p.tokenURL != "" {
		aud = b.p.tokenURL
	}
	now := time.Now().Unix()
	hdr, _ := json.Marshal(map[string]string{"alg": "RS256", "typ": "JWT"})
	claims, _ := json.Marshal(map[string]any{"iss": b.cfg.ServiceAccount.ClientEmail, "scope": bqScope, "aud": aud, "iat": now, "exp": now + 3600})
	unsigned := b64(hdr) + "." + b64(claims)
	sum := sha256.Sum256([]byte(unsigned))
	sig, err := rsa.SignPKCS1v15(rand.Reader, b.key, crypto.SHA256, sum[:])
	if err != nil {
		return "", &connections.ProviderError{Code: CodeNotConfigured}
	}
	form := url.Values{"grant_type": {"urn:ietf:params:oauth:grant-type:jwt-bearer"}, "assertion": {unsigned + "." + b64(sig)}}.Encode()
	status, raw, err := b.p.call(ctx, http.MethodPost, aud, nil, nil, form)
	if err != nil {
		return "", err
	}
	if status == http.StatusBadRequest || status == http.StatusUnauthorized || status == http.StatusForbidden {
		return "", &connections.ProviderError{Status: status, Code: connections.CodeReauthRequired} // key revoked, deleted or wrong
	}
	if e := statusErr(status); e != nil {
		return "", e
	}
	var t struct {
		AccessToken string `json:"access_token"`
	}
	if json.Unmarshal(raw, &t) != nil || t.AccessToken == "" {
		return "", &connections.ProviderError{Code: connections.CodeReauthRequired}
	}
	return t.AccessToken, nil
}

type bqResponse struct {
	JobComplete  bool `json:"jobComplete"`
	JobReference struct {
		JobID    string `json:"jobId"`
		Location string `json:"location"`
	} `json:"jobReference"`
	Schema struct {
		Fields []struct {
			Name string `json:"name"`
			Type string `json:"type"`
		} `json:"fields"`
	} `json:"schema"`
	Rows []struct {
		F []struct {
			V any `json:"v"`
		} `json:"f"`
	} `json:"rows"`
	TotalRows string `json:"totalRows"`
	PageToken string `json:"pageToken"`
	Error     struct {
		Message string `json:"message"`
		Errors  []struct {
			Reason string `json:"reason"`
		} `json:"errors"`
	} `json:"error"`
}

func (b *bigquery) run(ctx context.Context, sql string) (result, error) {
	tok, err := b.token(ctx)
	if err != nil {
		return result{}, err
	}
	hdr := map[string]string{"Authorization": "Bearer " + tok}
	body := map[string]any{"query": sql, "useLegacySql": false, "maxResults": b.p.Limits.MaxRows,
		"timeoutMs": int64(b.p.Limits.StatementTimeout / time.Millisecond), "maximumBytesBilled": strconv.FormatInt(b.cfg.MaxBytesBilled, 10)}
	if b.cfg.Location != "" {
		body["location"] = b.cfg.Location
	}
	if b.cfg.Dataset != "" {
		body["defaultDataset"] = map[string]string{"projectId": b.cfg.ProjectID, "datasetId": b.cfg.Dataset}
	}
	status, raw, err := b.p.call(ctx, http.MethodPost, b.base()+"/bigquery/v2/projects/"+url.PathEscape(b.cfg.ProjectID)+"/queries", hdr, body, "")
	if err != nil {
		return result{}, err
	}
	var r bqResponse
	_ = json.Unmarshal(raw, &r)
	if status != http.StatusOK {
		if status == http.StatusForbidden {
			for _, e := range r.Error.Errors {
				if e.Reason == "rateLimitExceeded" || e.Reason == "quotaExceeded" || e.Reason == "userRateLimitExceeded" {
					return result{}, &connections.ProviderError{Status: status, Code: "rate_limited"}
				}
			}
			// 403 of a query is mostly a dataset the identity may not read: the agent can pick another one
			return result{}, &queryFailed{msg: r.Error.Message}
		}
		if err := statusErr(status); err != nil {
			return result{}, err
		}
		return result{}, &queryFailed{msg: r.Error.Message}
	}
	if !r.JobComplete {
		b.cancel(hdr, r.JobReference.JobID, r.JobReference.Location)
		return result{}, context.DeadlineExceeded
	}
	res := result{}
	for _, f := range r.Schema.Fields {
		res.Columns = append(res.Columns, column{f.Name, f.Type})
	}
	for _, row := range r.Rows {
		cells := make([]*string, len(row.F))
		for i, c := range row.F {
			cells[i] = cellText(c.V)
		}
		res.Rows = append(res.Rows, cells)
	}
	total, _ := strconv.Atoi(r.TotalRows)
	if r.PageToken != "" || total > len(res.Rows) {
		res.Truncated, res.TruncatedBy = true, "rows"
	}
	return res, nil
}

// cancel stops a job we stopped waiting for (best effort).
func (b *bigquery) cancel(hdr map[string]string, jobID, location string) {
	if jobID == "" {
		return
	}
	ctx, stop := context.WithTimeout(context.Background(), 5*time.Second)
	defer stop()
	u := b.base() + "/bigquery/v2/projects/" + url.PathEscape(b.cfg.ProjectID) + "/jobs/" + url.PathEscape(jobID) + "/cancel"
	if location != "" {
		u += "?location=" + url.QueryEscape(location)
	}
	_, _, _ = b.p.call(ctx, http.MethodPost, u, hdr, nil, "")
}

// schemaSQL: BigQuery lists columns per dataset, so db.schema needs the dataset (argument "schema" or "dataset");
// without one it lists the datasets of the project's region (needs the location in the secret).
func (b *bigquery) schemaSQL(schema, table string) (string, error) {
	if schema == "" {
		schema = b.cfg.Dataset
	}
	if schema == "" {
		if b.cfg.Location == "" {
			return "", &connections.ProviderError{Code: connections.CodeInvalidArgs} // name a dataset
		}
		return "SELECT schema_name AS table_schema, '' AS table_name, '' AS column_name, '' AS data_type FROM `region-" +
			b.cfg.Location + "`.INFORMATION_SCHEMA.SCHEMATA WHERE catalog_name = " + quoteLit(b.cfg.ProjectID) + " LIMIT 1000", nil
	}
	if !identRe.MatchString(schema) {
		return "", &connections.ProviderError{Code: connections.CodeInvalidArgs}
	}
	q := "SELECT table_schema, table_name, column_name, data_type FROM `" + b.cfg.ProjectID + "." + schema + "`.INFORMATION_SCHEMA.COLUMNS"
	if table != "" {
		if !identRe.MatchString(table) {
			return "", &connections.ProviderError{Code: connections.CodeInvalidArgs}
		}
		q += " WHERE table_name = " + quoteLit(table)
	}
	return q + " ORDER BY table_name, ordinal_position LIMIT 5000", nil
}
