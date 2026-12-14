package extdocs

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"
)

// fakeGraph is a Microsoft Graph that answers like the documented API, for tests (no network).
type fakeGraph struct {
	t   *testing.T
	srv *httptest.Server

	mu      sync.Mutex
	Secret  string
	deltas  map[string][]string // cursor token ("" = first) -> JSON body template; "NEXT:<tok>" / "DELTA:<tok>" are replaced by links
	perms   map[string]string   // item id -> JSON value of the permissions list
	labels  map[string]string   // item id -> JSON of labels
	content map[string]string
	gone    map[string]bool
	users   map[string]string // email -> JSON of the user
	groups  map[string]string // user id -> JSON of the memberships
	// counters
	ContentCalls map[string]int
	// delegated side: consent code -> account, accounts whose grant is closed, and what each account can open
	codes      map[string]string
	closed     map[string]bool
	readable   map[string]map[string]bool // account -> item id -> can open
	clock      func() time.Time
	UserAuth   []string // paths asked with a person's token: "<account> <path>"
	DeltaCalls int
	TokenCalls int
	Auth       []string
}

func newFakeGraph(t *testing.T) *fakeGraph {
	f := &fakeGraph{t: t, Secret: "s3cret", deltas: map[string][]string{}, perms: map[string]string{}, labels: map[string]string{}, content: map[string]string{},
		gone: map[string]bool{}, users: map[string]string{}, groups: map[string]string{}, ContentCalls: map[string]int{},
		codes: map[string]string{}, closed: map[string]bool{}, readable: map[string]map[string]bool{}}
	f.srv = httptest.NewServer(http.HandlerFunc(f.serve))
	t.Cleanup(f.srv.Close)
	return f
}

func (f *fakeGraph) connector() *Graph {
	return &Graph{TenantID: "tenant", ClientID: "app", ClientSecret: f.Secret, Base: f.srv.URL + "/v1.0", AuthBase: f.srv.URL, HTTP: f.srv.Client(), Now: f.clock}
}

func (f *fakeGraph) setPerms(id, json string) { f.mu.Lock(); f.perms[id] = json; f.mu.Unlock() }
func (f *fakeGraph) setDelta(tok string, body ...string) {
	f.mu.Lock()
	f.deltas[tok] = body
	f.mu.Unlock()
}
func (f *fakeGraph) remove(id string) { f.mu.Lock(); f.gone[id] = true; f.mu.Unlock() }

func (f *fakeGraph) link(s string) string { return strings.ReplaceAll(s, "BASE", f.srv.URL+"/v1.0") }

func (f *fakeGraph) serve(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	path := r.URL.Path
	reply := func(body string) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(f.link(body)))
	}
	if strings.HasSuffix(path, "/oauth2/v2.0/token") {
		f.TokenCalls++
		_ = r.ParseForm()
		if r.Form.Get("client_secret") != f.Secret {
			w.WriteHeader(http.StatusBadRequest)
			reply(`{"error":"invalid_client","error_description":"AADSTS7000215 secret text that must never reach a screen"}`)
			return
		}
		switch r.Form.Get("grant_type") {
		case "authorization_code":
			acct, ok := f.codes[r.Form.Get("code")]
			if !ok || r.Form.Get("code_verifier") == "" {
				w.WriteHeader(http.StatusBadRequest)
				reply(`{"error":"invalid_grant"}`)
				return
			}
			delete(f.codes, r.Form.Get("code")) // a code works once
			reply(`{"access_token":"u:` + acct + `","refresh_token":"r:` + acct + `","expires_in":3600}`)
		case "refresh_token":
			acct := strings.TrimPrefix(r.Form.Get("refresh_token"), "r:")
			if !strings.HasPrefix(r.Form.Get("refresh_token"), "r:") || f.closed[acct] {
				w.WriteHeader(http.StatusBadRequest)
				reply(`{"error":"invalid_grant"}`)
				return
			}
			reply(`{"access_token":"u:` + acct + `","refresh_token":"r:` + acct + `","expires_in":3600}`)
		case "urn:ietf:params:oauth:grant-type:jwt-bearer":
			a := r.Form.Get("assertion")
			if !strings.HasPrefix(a, "a:") || r.Form.Get("requested_token_use") != "on_behalf_of" {
				w.WriteHeader(http.StatusBadRequest)
				reply(`{"error":"invalid_grant"}`)
				return
			}
			reply(`{"access_token":"u:` + strings.TrimPrefix(a, "a:") + `","expires_in":3600}`)
		default:
			reply(`{"access_token":"tok","expires_in":3600}`)
		}
		return
	}
	if tok := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer "); strings.HasPrefix(tok, "u:") {
		f.serveUser(w, r, strings.TrimPrefix(tok, "u:"))
		return
	}
	if r.Header.Get("Authorization") != "Bearer tok" {
		w.WriteHeader(http.StatusUnauthorized)
		return
	}
	f.Auth = append(f.Auth, path)
	p := strings.TrimPrefix(path, "/v1.0")
	switch {
	case p == "/sites":
		reply(`{"value":[{"id":"site1"}]}`)
	case p == "/sites/site1/drives":
		reply(`{"value":[{"id":"d1"}]}`)
	case p == "/drives/d1/root/delta":
		f.DeltaCalls++
		tok := r.URL.Query().Get("token")
		pages, ok := f.deltas[tok]
		if !ok {
			w.WriteHeader(http.StatusGone)
			return
		}
		pg := 0
		if v := r.URL.Query().Get("page"); v != "" {
			pg = int(v[0] - '0')
		}
		reply(pages[pg])
	case strings.HasPrefix(p, "/drives/d1/items/"):
		rest := strings.TrimPrefix(p, "/drives/d1/items/")
		id, sub, _ := strings.Cut(rest, "/")
		if f.gone[id] {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		switch sub {
		case "permissions":
			v, ok := f.perms[id]
			if !ok {
				v = `[]`
			}
			reply(`{"value":` + v + `}`)
		case "extractSensitivityLabels":
			v, ok := f.labels[id]
			if !ok {
				v = `[]`
			}
			reply(`{"labels":` + v + `}`)
		case "content":
			f.ContentCalls[id]++
			_, _ = w.Write([]byte(f.content[id]))
		default:
			reply(`{"id":"` + id + `","name":"` + id + `.txt","webUrl":"https://contoso.sharepoint.com/` + id + `","cTag":"c1","size":10,"file":{"mimeType":"text/plain"},"parentReference":{"id":"root"}}`)
		}
	case strings.HasPrefix(p, "/users/") && strings.HasSuffix(p, "/transitiveMemberOf"):
		id := strings.TrimSuffix(strings.TrimPrefix(p, "/users/"), "/transitiveMemberOf")
		reply(`{"value":` + f.groups[id] + `}`)
	case strings.HasPrefix(p, "/users/"):
		u, ok := f.users[strings.ToLower(strings.TrimPrefix(p, "/users/"))]
		if !ok {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		reply(u)
	default:
		f.t.Errorf("unexpected call %s %s", r.Method, r.URL)
		w.WriteHeader(http.StatusNotFound)
	}
}

func mustJSON(t *testing.T, s string) string {
	t.Helper()
	if !json.Valid([]byte(s)) {
		t.Fatalf("bad test json: %s", s)
	}
	return s
}

// serveUser answers as Microsoft does for a person's own token: only what that person may open.
func (f *fakeGraph) serveUser(w http.ResponseWriter, r *http.Request, acct string) {
	f.UserAuth = append(f.UserAuth, acct+" "+r.URL.Path)
	p := strings.TrimPrefix(r.URL.Path, "/v1.0")
	w.Header().Set("Content-Type", "application/json")
	switch {
	case p == "/me":
		u, ok := f.users[acct]
		if !ok {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		_, _ = w.Write([]byte(u))
	case p == "/me/transitiveMemberOf":
		id := "U?"
		var u struct {
			ID string `json:"id"`
		}
		if json.Unmarshal([]byte(f.users[acct]), &u) == nil {
			id = u.ID
		}
		_, _ = w.Write([]byte(`{"value":` + f.groups[id] + `}`))
	case strings.HasPrefix(p, "/drives/d1/items/"):
		id := strings.TrimPrefix(p, "/drives/d1/items/")
		if f.gone[id] || f.readable[acct] == nil || !f.readable[acct][id] {
			w.WriteHeader(http.StatusNotFound) // Graph hides what the person cannot open
			return
		}
		_, _ = w.Write([]byte(`{"id":"` + id + `"}`))
	default:
		w.WriteHeader(http.StatusNotFound)
	}
}
