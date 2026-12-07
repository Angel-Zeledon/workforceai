package api_test

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/connectors"
	"aiworkforce/backend/internal/domain"
)

// Network connectors over HTTP: who may manage them, the one-time token, the public routes the connector program uses
// (enrol, link) with their rate limit, one organization per connector, revocation.

func connectorEnv(t *testing.T) *env {
	t.Helper()
	return newEnv(t, opts{auth: true, deps: func(d *api.Deps) {
		rec := d.Rec
		svc, err := connectors.New(connectors.Config{Store: connectors.NewMemStore(), ServerURL: "https://app.example.com/api/v1",
			Audit: func(ctx context.Context, org, actor, action, id string, det map[string]any) {
				if rec != nil {
					rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "connector", EntityID: id, Details: det})
				}
			}})
		if err != nil {
			t.Fatal(err)
		}
		d.Connectors, d.ConnectorHandler, d.ConnectorLimiter = svc, &connectors.Handler{Svc: svc}, auth.NewMemoryLimiter()
	}})
}

func decodeMap(raw []byte) map[string]any {
	var m map[string]any
	_ = json.Unmarshal(raw, &m)
	return m
}

func TestConnectorsAdminAndPublicRoutes(t *testing.T) {
	e := connectorEnv(t)
	owner := e.register("owner-cn@example.com", "CnCo")
	member := e.member(owner, "member-cn@example.com", auth.RoleMember)
	rival := e.register("rival-cn@example.com", "RivalCn")
	base := api1 + "/connectors"

	// Only admins create, rotate, issue tokens and revoke; a member may look at the list (to choose one).
	if s := e.status("POST", base, member, map[string]any{"name": "x"}); s != 403 {
		t.Fatalf("member create = %d", s)
	}
	if s := e.status("GET", base, member, nil); s != 200 {
		t.Fatalf("member list = %d", s)
	}
	if s := e.status("GET", base, "", nil); s != 401 {
		t.Fatalf("anonymous list = %d", s)
	}
	if s := e.status("POST", base, owner.AccessToken, map[string]any{"name": " "}); s != 400 {
		t.Fatalf("empty name = %d", s)
	}

	resp, raw := e.do("POST", base, owner.AccessToken, map[string]any{"name": "Sede central"}, nil)
	if resp.StatusCode != 201 || resp.Header.Get("Cache-Control") != "no-store" {
		t.Fatalf("create = %d %v %s", resp.StatusCode, resp.Header, raw)
	}
	created := decodeMap(raw)
	token, _ := created["token"].(string)
	cn := created["connector"].(map[string]any)
	id := cn["id"].(string)
	if !strings.HasPrefix(token, "wfc_enrol_") || cn["state"] != "waiting" || created["server_url"] != "https://app.example.com/api/v1" {
		t.Fatalf("created = %s", raw)
	}
	// The token is shown once: the list never has it.
	_, listRaw := e.do("GET", base, owner.AccessToken, nil, nil)
	if strings.Contains(string(listRaw), token) || strings.Contains(string(listRaw), "hash") {
		t.Fatalf("the list leaks: %s", listRaw)
	}

	// Another organization does not see it and cannot touch it.
	if _, r := e.do("GET", base, rival.AccessToken, nil, nil); strings.Contains(string(r), id) {
		t.Fatalf("rival sees the connector: %s", r)
	}
	for _, p := range []string{"/rotate", "/token", "/revoke"} {
		if s := e.status("POST", base+"/"+id+p, rival.AccessToken, nil); s != 404 {
			t.Fatalf("rival POST %s = %d", p, s)
		}
	}
	if s := e.status("POST", base+"/"+id+"/revoke", member, nil); s != 403 {
		t.Fatalf("member revoke = %d", s)
	}

	// The connector program: enrol (public)...
	post := func(tok string) (int, map[string]any) {
		r, b := e.do("POST", api1+"/connector/enrol", "", map[string]any{"token": tok, "version": "1.0.0", "platform": "linux/amd64"}, nil)
		return r.StatusCode, decodeMap(b)
	}
	if c, _ := post("wfc_enrol_wrong"); c != 401 {
		t.Fatalf("wrong token = %d", c)
	}
	c, out := post(token)
	cred, _ := out["credential"].(string)
	if c != 200 || cred == "" || out["connector_id"] != id {
		t.Fatalf("enrol = %d %v", c, out)
	}
	if c, _ := post(token); c != 401 {
		t.Fatalf("used token = %d", c)
	}

	// ...then the link (a WebSocket, with the credential as bearer).
	wsURL := "ws" + strings.TrimPrefix(e.srv.URL, "http") + api1 + "/connector/link"
	if _, r, err := websocket.DefaultDialer.Dial(wsURL, nil); err == nil || r == nil || r.StatusCode != 401 {
		t.Fatalf("link without credential: %v", err)
	}
	ws, _, err := websocket.DefaultDialer.Dial(wsURL, http.Header{"Authorization": {"Bearer " + cred}, "X-Connector-Version": {"1.4.0"}})
	if err != nil {
		t.Fatalf("link: %v", err)
	}
	defer ws.Close()
	state := func() map[string]any {
		_, b := e.do("GET", base, owner.AccessToken, nil, nil)
		l := decodeMap(b)["connectors"].([]any)
		return l[0].(map[string]any)
	}
	deadline := time.Now().Add(3 * time.Second)
	for state()["state"] != "online" && time.Now().Before(deadline) {
		time.Sleep(20 * time.Millisecond)
	}
	if st := state(); st["state"] != "online" || st["version"] != "1.4.0" {
		t.Fatalf("after linking = %v", st)
	}

	// Revoke: the program is told, the link closes, the credential is dead.
	if s := e.status("POST", base+"/"+id+"/revoke", owner.AccessToken, nil); s != 200 {
		t.Fatalf("revoke = %d", s)
	}
	_ = ws.SetReadDeadline(time.Now().Add(3 * time.Second))
	var sawBye bool
	for {
		_, msg, err := ws.ReadMessage()
		if err != nil {
			break
		}
		if strings.Contains(string(msg), `"t":"bye"`) && strings.Contains(string(msg), "revoked") {
			sawBye = true
		}
	}
	if !sawBye {
		t.Error("the connector must be told it was revoked")
	}
	if _, r, err := websocket.DefaultDialer.Dial(wsURL, http.Header{"Authorization": {"Bearer " + cred}}); err == nil || r == nil || r.StatusCode != 401 {
		t.Fatalf("revoked credential must not link: %v", err)
	}
	if st := state(); st["state"] != "revoked" {
		t.Fatalf("state after revoke = %v", st)
	}
}

func TestConnectorEnrolIsRateLimitedPerAddress(t *testing.T) {
	e := connectorEnv(t)
	limited := false
	for i := 0; i < 60 && !limited; i++ {
		r, _ := e.do("POST", api1+"/connector/enrol", "", map[string]any{"token": "wfc_enrol_guess"}, nil)
		limited = r.StatusCode == http.StatusTooManyRequests
	}
	if !limited {
		t.Fatal("guessing tokens must hit a rate limit")
	}
}

func TestConnectorDownloadOnlyServesTheKnownFiles(t *testing.T) {
	e := connectorEnv(t)
	// no CONNECTOR_DIST_DIR configured: nothing is served
	for _, n := range []string{"connector-linux-amd64", "../../etc/passwd", "SHA256SUMS"} {
		if s := e.status("GET", api1+"/connector/download/"+n, "", nil); s != 404 {
			t.Fatalf("download %q = %d", n, s)
		}
	}
}
