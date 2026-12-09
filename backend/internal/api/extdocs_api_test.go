package api_test

import (
	"context"
	"strings"
	"sync"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/extdocs"
)

// stubSource is a source that answers without a network.
type stubSource struct{ secret string }

func (s stubSource) Check(context.Context) error {
	if s.secret == "bad" {
		return extdocs.ErrAuth
	}
	return nil
}
func (stubSource) Scopes(context.Context) ([]string, error) { return nil, nil }
func (stubSource) Delta(context.Context, string, string) (extdocs.DeltaPage, error) {
	return extdocs.DeltaPage{Final: "done"}, nil
}
func (stubSource) Item(context.Context, string) (extdocs.Item, error) {
	return extdocs.Item{}, extdocs.ErrGone
}
func (stubSource) Readers(context.Context, string) ([]string, error)     { return nil, nil }
func (stubSource) Content(context.Context, extdocs.Item) (string, error) { return "", nil }
func (stubSource) Identity(context.Context, string) (extdocs.Identity, error) {
	return extdocs.Identity{}, extdocs.ErrGone
}
func (stubSource) CanRead(context.Context, string, string, extdocs.Identity) (bool, error) {
	return false, nil
}

// Microsoft 365 and Google Drive: the administration of the platform connects them (the credentials are tried
// first and never come back), a department's groups are set only by who may enter it, every change is audited, and
// every person with access to the files reads what they can open.
func TestExtDocsRoutes(t *testing.T) {
	var (
		mu      sync.Mutex
		actions []string
		svc     *extdocs.Service
	)
	p := newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			svc = extdocs.New(extdocs.ServiceConfig{Store: extdocs.NewMemStore(),
				Factory: func(_ extdocs.Connection, s extdocs.Secret) (extdocs.Connector, error) {
					return stubSource{secret: s.ClientSecret}, nil
				},
				Seal: func(_ context.Context, _, _ string, b []byte) ([]byte, error) {
					return append([]byte("sealed:"), b...), nil
				},
				Unseal: func(_ context.Context, _, _ string, b []byte) ([]byte, error) {
					return []byte(strings.TrimPrefix(string(b), "sealed:")), nil
				},
				Audit: func(_ context.Context, _, _, action string, _ map[string]any) {
					mu.Lock()
					actions = append(actions, action)
					mu.Unlock()
				}})
			d.ExtDocs = svc
		}
	})
	e, owner := p.e, p.owner
	member := e.member(owner, "member-ext@example.com", auth.RoleMember)
	ti := e.member(owner, "ti-ext@example.com", auth.RoleAdmin)
	compliance := e.member(owner, "cum-ext@example.com", auth.RoleAdmin)
	e.status("PUT", api1+"/members/"+e.userID(ti)+"/functions", owner.AccessToken, map[string]any{"functions": []string{"platform"}})
	e.status("PUT", api1+"/members/"+e.userID(compliance)+"/functions", owner.AccessToken, map[string]any{"functions": []string{"compliance"}})

	// who may connect: the platform administration (and the owner), nobody else
	e.json("GET", api1+"/extdocs/connections", member, nil, 403)
	e.json("GET", api1+"/extdocs/connections", compliance, nil, 403)
	e.json("PUT", api1+"/extdocs/m365/connection", member, map[string]any{"tenant_id": "t", "client_id": "c", "client_secret": "s"}, 403)
	got := e.json("GET", api1+"/extdocs/connections", ti, nil, 200)
	if src := got["sources"].([]any); len(src) != 2 || src[0].(map[string]any)["connected"] != false {
		t.Fatalf("both sources, none connected: %v", got)
	}

	// connect: data missing, a secret the source refuses, and the real thing
	e.json("PUT", api1+"/extdocs/dropbox/connection", ti, map[string]any{}, 404)
	if r := e.json("PUT", api1+"/extdocs/m365/connection", ti, map[string]any{"client_id": "c", "client_secret": "s"}, 400); r["code"] != "extdocs_invalid" {
		t.Fatalf("%v", r)
	}
	if r := e.json("PUT", api1+"/extdocs/m365/connection", ti, map[string]any{"tenant_id": "t", "client_id": "c", "client_secret": "bad"}, 400); r["code"] != "extdocs_auth_failed" {
		t.Fatalf("%v", r)
	}
	if r := e.json("GET", api1+"/extdocs/connections", ti, nil, 200)["sources"].([]any)[0].(map[string]any); r["connected"] != false {
		t.Fatalf("a refused secret saves nothing: %v", r)
	}
	resp, raw := e.do("PUT", api1+"/extdocs/m365/connection", ti, map[string]any{"tenant_id": "t", "client_id": "c", "client_secret": "TOP-SECRET-VALUE"}, nil)
	if resp.StatusCode != 200 || strings.Contains(string(raw), "TOP-SECRET-VALUE") || strings.Contains(string(raw), "sealed") {
		t.Fatalf("connected, and the secret never comes back: %d %s", resp.StatusCode, raw)
	}
	svc.Wait()
	m365 := e.json("GET", api1+"/extdocs/connections", ti, nil, 200)["sources"].([]any)[0].(map[string]any)
	if m365["connected"] != true || m365["config"].(map[string]any)["tenant_id"] != "t" {
		t.Fatalf("%v", m365)
	}
	// changing the settings without the secret keeps the one saved
	e.json("PUT", api1+"/extdocs/m365/connection", ti, map[string]any{"tenant_id": "t2", "client_id": "c"}, 200)
	svc.Wait()

	// a round on demand
	e.json("POST", api1+"/extdocs/google/sync", ti, nil, 404) // not connected
	e.json("POST", api1+"/extdocs/m365/sync", ti, nil, 202)
	svc.Wait()

	// labels
	e.json("PUT", api1+"/extdocs/m365/labels", ti, map[string]any{"allowed": []string{"LBL-1"}}, 200)
	svc.Wait()
	e.json("PUT", api1+"/extdocs/google/labels", ti, map[string]any{"allowed": []string{"x"}}, 404)

	// the groups of a department: 404 for an unknown department and for one the administrator cannot enter
	e.json("PUT", api1+"/extdocs/m365/offices/"+p.dep+"/groups", ti, map[string]any{"groups": []string{"G-1"}}, 404)
	g := e.json("PUT", api1+"/extdocs/m365/offices/"+p.dep+"/groups", owner.AccessToken, map[string]any{"groups": []string{"G-LEGAL", "g-legal"}}, 200)
	if gs := g["groups"].([]any); len(gs) != 1 || gs[0] != "g-legal" {
		t.Fatalf("groups are kept once, in lower case: %v", g)
	}
	e.json("GET", api1+"/extdocs/m365/offices/"+p.dep+"/groups", ti, nil, 404)
	e.json("GET", api1+"/extdocs/m365/offices/nope/groups", owner.AccessToken, nil, 404)
	e.json("PUT", api1+"/extdocs/google/offices/"+p.dep+"/groups", owner.AccessToken, map[string]any{"groups": []string{"x"}}, 404) // not connected

	// every person reads what they can open (nothing here: the stub knows nobody)
	docs := e.json("GET", api1+"/extdocs/documents", member, nil, 200)
	if docs["connected"] != true || len(docs["documents"].([]any)) != 0 {
		t.Fatalf("%v", docs)
	}
	e.json("GET", api1+"/extdocs/documents?q=vacaciones", member, nil, 200)

	// disconnect
	e.json("DELETE", api1+"/extdocs/m365/connection", member, nil, 403)
	e.json("DELETE", api1+"/extdocs/m365/connection", ti, nil, 200)
	e.json("DELETE", api1+"/extdocs/m365/connection", ti, nil, 404)
	if docs := e.json("GET", api1+"/extdocs/documents", member, nil, 200); docs["connected"] != false {
		t.Fatalf("%v", docs)
	}

	mu.Lock()
	defer mu.Unlock()
	joined := strings.Join(actions, ",")
	for _, a := range []string{"extdocs.connected", "extdocs.labels_changed", "extdocs.office_group_changed", "extdocs.disconnected"} {
		if !strings.Contains(joined, a) {
			t.Errorf("not audited: %s (%s)", a, joined)
		}
	}
}
