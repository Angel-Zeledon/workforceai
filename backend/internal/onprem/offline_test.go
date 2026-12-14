package onprem

import (
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func envOf(m map[string]string) func(string) string { return func(k string) string { return m[k] } }

func TestPrivateHosts(t *testing.T) {
	for _, h := range []string{"localhost", "127.0.0.1", "10.0.0.4", "192.168.5.5", "172.16.0.9", "postgres", "minio.storage.svc.cluster.local", "gpu1.corp.local", "::1", "fd00::1"} {
		if !IsPrivateHost(h) {
			t.Errorf("%s should be private", h)
		}
	}
	for _, h := range []string{"api.openai.com", "8.8.8.8", "meet.jit.si", "example.com", ""} {
		if IsPrivateHost(h) {
			t.Errorf("%s should be public", h)
		}
	}
	t.Setenv("LOCAL_ENDPOINT_DOMAINS", "ai.bigcorp.com")
	if !IsPrivateHost("gpu.ai.bigcorp.com") || IsPrivateHost("evilai.bigcorp.com") {
		t.Fatal("operator domains need the dot boundary")
	}
}

func TestAuditAirGappedInstallIsClean(t *testing.T) {
	r := Audit(envOf(map[string]string{
		"OFFLINE_MODE": "true", "DATABASE_URL": "postgres://u:p@pg.db.svc:5432/w", "REDIS_URL": "redis://:x@redis:6379",
		"S3_ENDPOINT": "http://minio:9000", "RUNTIME_URL": "http://agent-runtime:8000", "VLLM_BASE_URL": "http://10.2.0.8:8000/v1",
		"MEETINGS_JITSI_BASE_URL": "https://jitsi.corp.local", "SMTP_HOST": "smtp.corp.local",
	}))
	if !r.OfflineMode || !r.Clean || len(r.External) != 0 {
		t.Fatalf("%+v", r.External)
	}
	// the password never appears in what is reported
	for _, e := range r.Endpoints {
		if strings.Contains(e.Host+e.Note+e.Setting, "p@") || strings.Contains(e.Host, ":x") {
			t.Fatalf("secret leaked: %+v", e)
		}
	}
}

func TestAuditListsEveryExternalEndpoint(t *testing.T) {
	r := Audit(envOf(map[string]string{
		"OFFLINE_MODE": "true", "DATABASE_URL": "postgres://u:p@db.example.com/w", "OPENAI_API_KEY": "sk-x", "ANTHROPIC_API_KEY": "k",
		"EMBEDDINGS_PROVIDER": "gemini", "WEB_SEARCH_API_KEY": "k", "GOOGLE_OAUTH_CLIENT_ID": "id", "ONVO_SECRET_KEY": "onvo_live_secret_key_x",
	}), Endpoint{Component: "models", Setting: "runtime", Host: "api.deepseek.com", External: true})
	if r.Clean {
		t.Fatal("must not be clean")
	}
	got := map[string]bool{}
	for _, e := range r.External {
		got[e.Host] = true
	}
	for _, want := range []string{"db.example.com", "api.openai.com", "api.anthropic.com", "api.onvopay.com", "accounts.google.com", "api.deepseek.com", "meet.jit.si"} {
		if !got[want] {
			t.Errorf("missing external %s in %v", want, got)
		}
	}
}

func TestOpenAIKeyWithPrivateBaseIsNotExternal(t *testing.T) {
	r := Audit(envOf(map[string]string{"OPENAI_API_KEY": "k", "OPENAI_BASE_URL": "http://llm-gw.corp.local/v1", "MEETINGS_JITSI_BASE_URL": "http://jitsi"}))
	if !r.Clean {
		t.Fatalf("%+v", r.External)
	}
}

// ---- the egress guard: air-gapped mode must refuse a public destination even when something tries ----

func TestGuardedTransportRefusesPublicAddressesAllowsPrivate(t *testing.T) {
	// a private listener (127.0.0.1) is reachable
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(204) }))
	defer srv.Close()
	GuardDefaultTransport()
	cl := &http.Client{Transport: http.DefaultTransport}
	res, err := cl.Get(srv.URL)
	if err != nil {
		t.Fatalf("private destination refused: %v", err)
	}
	res.Body.Close()
	// a public literal address is refused at dial time (no packet leaves)
	if _, err := cl.Get("http://8.8.8.8:80/"); err == nil || !strings.Contains(err.Error(), ErrOffline.Error()) {
		t.Fatalf("public address must be refused, got %v", err)
	}
	if _, err := cl.Get("http://[2001:4860:4860::8888]:80/"); err == nil {
		t.Fatal("public IPv6 address must be refused")
	}
	// http.DefaultClient (used by every careless caller) is covered as well
	if _, err := http.Get("http://1.1.1.1/"); err == nil {
		t.Fatal("http.Get to a public address must be refused")
	}
}

func TestDialPrivateOnly(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	if c, err := DialPrivateOnly(t.Context(), "tcp", l.Addr().String()); err != nil {
		t.Fatal(err)
	} else {
		c.Close()
	}
	if _, err := DialPrivateOnly(t.Context(), "tcp", "93.184.216.34:80"); err == nil {
		t.Fatal("public address dialled")
	}
}
