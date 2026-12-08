package main

import (
	"context"
	"encoding/json"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func TestAllowListIsExact(t *testing.T) {
	c := Config{}
	for _, a := range []string{"http://ERP.internal:8080/mcp", "https://crm.internal:443/mcp/", "http://plain.internal"} {
		if err := c.addAllow(a); err != nil {
			t.Fatalf("addAllow(%q): %v", a, err)
		}
	}
	yes := []string{"http://erp.internal:8080/mcp", "https://crm.internal/mcp/", "http://plain.internal/", "http://plain.internal:80/"}
	no := []string{
		"http://erp.internal:8080/mcp/", "http://erp.internal:8080/other", "http://erp.internal:9090/mcp", "https://erp.internal:8080/mcp",
		"http://erp.internal.evil.com:8080/mcp", "http://erp.internal:8080/mcp?x=1", "http://user:pw@erp.internal:8080/mcp",
		"https://crm.internal/mcp", "file:///etc/passwd", "", "not a url", "http://127.0.0.1:8080/mcp",
	}
	for _, u := range yes {
		if !c.allowed(u) {
			t.Errorf("%q should be allowed", u)
		}
	}
	for _, u := range no {
		if c.allowed(u) {
			t.Errorf("%q must be refused", u)
		}
	}
	if err := c.addAllow("ftp://x/y"); err == nil {
		t.Error("an ftp address must not be accepted into the list")
	}
}

func TestRelayOnlyToAllowList(t *testing.T) {
	var hits atomic.Int32
	mux := http.NewServeMux()
	mux.HandleFunc("/mcp", func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		b, _ := io.ReadAll(r.Body)
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Mcp-Session-Id", "s1")
		w.Header().Set("X-Secret-Internal", "no")
		_, _ = w.Write([]byte(`{"echo":` + string(b) + `,"auth":"` + r.Header.Get("Authorization") + `"}`))
	})
	mux.HandleFunc("/other", func(w http.ResponseWriter, r *http.Request) { hits.Add(100) })
	mux.HandleFunc("/redir", func(w http.ResponseWriter, r *http.Request) { http.Redirect(w, r, "/other", http.StatusFound) })
	mux.HandleFunc("/big", func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(strings.Repeat("x", MaxResponseBytes+10)))
	})
	srv := httptest.NewServer(mux)
	defer srv.Close()
	cfg := Config{}
	for _, p := range []string{"/mcp", "/redir", "/big"} {
		_ = cfg.addAllow(srv.URL + p)
	}
	r := NewRelayer(cfg.allowed)

	ok := r.Do(context.Background(), Frame{T: FrameReq, ID: "1", Method: "POST", URL: srv.URL + "/mcp",
		Header: map[string]string{"Authorization": "Bearer k", "Host": "evil", "Content-Length": "999"}, Body: []byte(`{"a":1}`)})
	if ok.Err != "" || ok.Status != 200 || !strings.Contains(string(ok.Body), `"auth":"Bearer k"`) || ok.Header["Mcp-Session-Id"] != "s1" {
		t.Fatalf("allowed request: %+v", ok)
	}
	if _, leaked := ok.Header["X-Secret-Internal"]; leaked {
		t.Error("only the headers the platform needs go back")
	}

	before := hits.Load()
	for _, u := range []string{srv.URL + "/other", srv.URL + "/mcp?x=1", "http://169.254.169.254/latest/meta-data/", "http://localhost:1/"} {
		res := r.Do(context.Background(), Frame{T: FrameReq, ID: "2", Method: "POST", URL: u})
		if res.Err != ErrNotAllowed {
			t.Errorf("%q: want not_allowed, got %+v", u, res)
		}
	}
	if hits.Load() != before {
		t.Error("a refused address must never be contacted")
	}

	// a redirect is handed back as it is, never followed (the key must not travel to another address)
	rd := r.Do(context.Background(), Frame{T: FrameReq, ID: "3", Method: "POST", URL: srv.URL + "/redir"})
	if rd.Status != http.StatusFound || hits.Load() != before {
		t.Errorf("redirect: %+v hits %d", rd, hits.Load())
	}
	if big := r.Do(context.Background(), Frame{T: FrameReq, ID: "4", Method: "POST", URL: srv.URL + "/big"}); big.Err != ErrTooLarge {
		t.Errorf("a huge answer must be refused: %+v", big)
	}
	if bad := r.Do(context.Background(), Frame{T: FrameReq, ID: "5", Method: "PUT", URL: srv.URL + "/mcp"}); bad.Err != ErrBadRequest {
		t.Errorf("method: %+v", bad)
	}
	if huge := r.Do(context.Background(), Frame{T: FrameReq, ID: "6", Method: "POST", URL: srv.URL + "/mcp", Body: make([]byte, MaxRequestBytes+1)}); huge.Err != ErrTooLarge {
		t.Errorf("request too large: %+v", huge)
	}
	srv.Close()
	if gone := r.Do(context.Background(), Frame{T: FrameReq, ID: "7", Method: "POST", URL: srv.URL + "/mcp"}); gone.Err != ErrUnreachable {
		t.Errorf("a server that is down: %+v", gone)
	}
}

// fakePlatform is the platform's side of the link, enough to drive the connector.
type fakePlatform struct {
	t      *testing.T
	script func(ws *websocket.Conn)
	auth   atomic.Value
}

func (p *fakePlatform) server() *httptest.Server {
	up := websocket.Upgrader{}
	mux := http.NewServeMux()
	mux.HandleFunc("/connector/link", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer cred-1" && r.Header.Get("Authorization") != "Bearer cred-2" {
			http.Error(w, "no", http.StatusUnauthorized)
			return
		}
		p.auth.Store(r.Header.Get("Authorization"))
		ws, err := up.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer ws.Close()
		p.script(ws)
	})
	mux.HandleFunc("/connector/enrol", func(w http.ResponseWriter, r *http.Request) {
		var in struct{ Token, Version, Platform string }
		_ = json.NewDecoder(r.Body).Decode(&in)
		if in.Token != "good-token" {
			http.Error(w, "no", http.StatusUnauthorized)
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]string{"connector_id": "cn_1", "credential": "cred-1"})
	})
	return httptest.NewServer(mux)
}

func newLink(t *testing.T, server string, allow ...string) *Link {
	t.Helper()
	cfg := Config{Server: server, InsecureHTTP: true, ConnectorID: "cn_1", Credential: "cred-1"}
	for _, a := range allow {
		_ = cfg.addAllow(a)
	}
	l := &Link{ConfigPath: filepath.Join(t.TempDir(), "connector.json"), Cfg: cfg, Log: log.New(io.Discard, "", 0)}
	l.Relayer = NewRelayer(func(u string) bool { return l.Cfg.allowed(u) })
	return l
}

func TestLinkRelaysRotatesAndStopsWhenRevoked(t *testing.T) {
	internal := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"ok":true}`))
	}))
	defer internal.Close()

	done := make(chan struct{})
	p := &fakePlatform{t: t}
	p.script = func(ws *websocket.Conn) {
		defer close(done)
		send := func(f Frame) { b, _ := json.Marshal(f); _ = ws.WriteMessage(websocket.TextMessage, b) }
		read := func() Frame {
			_ = ws.SetReadDeadline(time.Now().Add(5 * time.Second))
			var f Frame
			_, b, err := ws.ReadMessage()
			if err != nil {
				t.Errorf("platform read: %v", err)
				return f
			}
			_ = json.Unmarshal(b, &f)
			return f
		}
		send(Frame{T: FrameReq, ID: "a", Method: "POST", URL: internal.URL + "/mcp", Body: []byte(`{}`)})
		if f := read(); f.T != FrameRes || f.ID != "a" || f.Status != 200 || string(f.Body) != `{"ok":true}` {
			t.Errorf("answer to an allowed address: %+v", f)
		}
		send(Frame{T: FrameReq, ID: "b", Method: "POST", URL: internal.URL + "/not-listed"})
		if f := read(); f.ID != "b" || f.Err != ErrNotAllowed {
			t.Errorf("answer to an address not on the list: %+v", f)
		}
		send(Frame{T: FrameRotate, Cred: "cred-2"})
		if f := read(); f.T != FrameRotated {
			t.Errorf("rotation not acknowledged: %+v", f)
		}
		send(Frame{T: FrameBye, Reason: "revoked"})
	}
	srv := p.server()
	defer srv.Close()
	l := newLink(t, srv.URL+"/", internal.URL+"/mcp")
	l.Cfg.Server = srv.URL

	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	err := l.Run(ctx)
	if err != errRevoked {
		t.Fatalf("a revoked connector must stop with a clear error, got %v", err)
	}
	<-done
	saved, lerr := loadConfig(l.ConfigPath)
	if lerr != nil || saved.Credential != "cred-2" || len(saved.Allow) != 1 {
		t.Fatalf("the rotated credential is saved with the allow-list kept: %+v %v", saved, lerr)
	}
}

func TestLinkStopsOnRefusedCredential(t *testing.T) {
	p := &fakePlatform{t: t, script: func(*websocket.Conn) {}}
	srv := p.server()
	defer srv.Close()
	l := newLink(t, srv.URL)
	l.Cfg.Credential = "wrong"
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := l.Run(ctx); err != errRevoked {
		t.Fatalf("a refused credential must stop the connector, got %v", err)
	}
}

func TestEnrol(t *testing.T) {
	p := &fakePlatform{t: t, script: func(*websocket.Conn) {}}
	srv := p.server()
	defer srv.Close()
	ctx := context.Background()
	id, cred, err := enrol(ctx, srv.URL, "good-token", true)
	if err != nil || id != "cn_1" || cred != "cred-1" {
		t.Fatalf("enrol: %q %q %v", id, cred, err)
	}
	if _, _, err := enrol(ctx, srv.URL, "used-token", true); err == nil || !strings.Contains(err.Error(), "token") {
		t.Fatalf("a wrong token must say what to do, got %v", err)
	}
	if _, _, err := enrol(ctx, srv.URL, "good-token", false); err == nil {
		t.Fatal("plain http to the platform must be refused unless the lab flag is set")
	}
}
