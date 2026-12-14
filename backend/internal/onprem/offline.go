// Package onprem holds what the on-premise edition adds around the product: the offline ("sin conexion") audit and
// egress guard, the doctor checks and the support bundle. Nothing here calls the vendor: there is no vendor endpoint.
package onprem

import (
	"context"
	"errors"
	"net"
	"net/http"
	"net/url"
	"os"
	"sort"
	"strings"
	"sync"
	"syscall"
	"time"
)

// Offline reports OFFLINE_MODE=true: an air-gapped install. In this mode nothing may leave the customer's perimeter:
// the default HTTP transport refuses public addresses, the vendor integrations, the web tool and trials are off, and the
// runtime only answers with local models.
func Offline() bool { return truthy(os.Getenv("OFFLINE_MODE")) }

// OnPrem reports DEPLOYMENT_MODE=onprem.
func OnPrem() bool {
	return strings.EqualFold(strings.TrimSpace(os.Getenv("DEPLOYMENT_MODE")), "onprem")
}

func truthy(v string) bool {
	switch strings.ToLower(strings.TrimSpace(v)) {
	case "1", "true", "yes", "on", "si":
		return true
	}
	return false
}

// ---- what counts as inside the perimeter ----

var privateSuffixes = []string{".local", ".internal", ".lan", ".svc", ".cluster.local", ".intranet", ".home.arpa"}

// IsPrivateHost: loopback / private / link-local address, localhost, a single-label name (a compose or Kubernetes service),
// a private-DNS suffix, or a name the operator listed in LOCAL_ENDPOINT_HOSTS / LOCAL_ENDPOINT_DOMAINS. No DNS lookup.
func IsPrivateHost(host string) bool {
	host = strings.TrimSuffix(strings.ToLower(strings.TrimSpace(host)), ".")
	host = strings.Trim(host, "[]")
	if host == "" {
		return false
	}
	if ip := net.ParseIP(host); ip != nil {
		return isPrivateIP(ip)
	}
	if host == "localhost" || !strings.Contains(host, ".") {
		return true
	}
	for _, s := range privateSuffixes {
		if strings.HasSuffix(host, s) {
			return true
		}
	}
	for _, h := range splitList(os.Getenv("LOCAL_ENDPOINT_HOSTS")) {
		if host == h {
			return true
		}
	}
	for _, d := range splitList(os.Getenv("LOCAL_ENDPOINT_DOMAINS")) {
		d = strings.TrimPrefix(d, ".")
		if host == d || strings.HasSuffix(host, "."+d) {
			return true
		}
	}
	return false
}

func isPrivateIP(ip net.IP) bool {
	return ip.IsPrivate() || ip.IsLoopback() || ip.IsLinkLocalUnicast() || ip.IsLinkLocalMulticast() || ip.IsUnspecified()
}

func splitList(s string) []string {
	var out []string
	for _, p := range strings.Split(s, ",") {
		if p = strings.ToLower(strings.TrimSpace(p)); p != "" {
			out = append(out, p)
		}
	}
	return out
}

// HostOf extracts the host of a URL, a host:port or a database/redis URL; "" when there is none.
func HostOf(raw string) string {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return ""
	}
	if !strings.Contains(raw, "://") {
		raw = "//" + raw
	}
	u, err := url.Parse(raw)
	if err != nil {
		return ""
	}
	return strings.ToLower(u.Hostname())
}

// ---- the audit ----

// Endpoint is one configured place the product may talk to.
type Endpoint struct {
	Component string `json:"component"` // database | cache | files | runtime | models | mail | search | meetings | identity | billing | push | integrations
	Setting   string `json:"setting"`   // the environment variable (never its value when it can hold a secret)
	Host      string `json:"host"`
	External  bool   `json:"external"` // outside the customer's perimeter
	Note      string `json:"note,omitempty"`
}

// Report is what the health screen and `server ctl doctor` show.
type Report struct {
	OfflineMode bool       `json:"offline_mode"`
	Endpoints   []Endpoint `json:"endpoints"`
	// External are the endpoints outside the perimeter. Offline reports them as problems; otherwise they are information.
	External []Endpoint `json:"external"`
	// Clean: offline mode is on and nothing external is configured (or: not offline, nothing to say).
	Clean bool `json:"clean"`
}

type source struct {
	env, component, note string
	// whenEmpty is the host the product would use when the setting is empty AND the feature is enabled by `enabled`.
	whenEmpty string
	enabled   func(get func(string) string) bool
}

func set(name string) func(func(string) string) bool {
	return func(get func(string) string) bool { return strings.TrimSpace(get(name)) != "" }
}

var sources = []source{
	{env: "DATABASE_URL", component: "database"},
	{env: "MIGRATE_DATABASE_URL", component: "database"},
	{env: "REDIS_URL", component: "cache"},
	{env: "RUNTIME_URL", component: "runtime"},
	{env: "S3_ENDPOINT", component: "files"},
	{env: "SANDBOX_URL", component: "runtime"},
	{env: "SMTP_HOST", component: "mail"},
	{env: "CUSTOM_LLM_BASE_URL", component: "models"},
	{env: "VLLM_BASE_URL", component: "models"},
	{env: "OLLAMA_BASE_URL", component: "models"},
	{env: "LMSTUDIO_BASE_URL", component: "models"},
	{env: "TGI_BASE_URL", component: "models"},
	{env: "AZURE_OPENAI_BASE_URL", component: "models"},
	{env: "OPENAI_BASE_URL", component: "models"},
	{env: "EMBEDDINGS_BASE_URL", component: "models"},
	{env: "WEB_SEARCH_URL", component: "search"},
	{env: "GITHUB_API_URL", component: "integrations"},
	{env: "MEETINGS_JITSI_BASE_URL", component: "meetings"},
	{env: "ONVO_API_BASE", component: "billing"},
	{env: "HTTPS_PROXY", component: "proxy", note: "traffic to cloud providers leaves through this proxy"},
	// Features whose default endpoint is a public service when they are switched on without an address.
	{env: "EMBEDDINGS_PROVIDER", component: "models", whenEmpty: "api.openai.com / generativelanguage.googleapis.com",
		note: "embeddings by a cloud provider", enabled: func(g func(string) string) bool {
			p := strings.ToLower(strings.TrimSpace(g("EMBEDDINGS_PROVIDER")))
			return (p == "openai" || p == "gemini") && strings.TrimSpace(g("EMBEDDINGS_BASE_URL")) == ""
		}},
	{env: "ONVO_SECRET_KEY", component: "billing", whenEmpty: "api.onvopay.com", note: "card billing (hosted only)", enabled: set("ONVO_SECRET_KEY")},
	{env: "GOOGLE_OAUTH_CLIENT_ID", component: "integrations", whenEmpty: "accounts.google.com", enabled: set("GOOGLE_OAUTH_CLIENT_ID")},
	{env: "MICROSOFT_OAUTH_CLIENT_ID", component: "integrations", whenEmpty: "login.microsoftonline.com", enabled: set("MICROSOFT_OAUTH_CLIENT_ID")},
	{env: "LINKEDIN_OAUTH_CLIENT_ID", component: "integrations", whenEmpty: "api.linkedin.com", enabled: set("LINKEDIN_OAUTH_CLIENT_ID")},
	{env: "WEB_SEARCH_API_KEY", component: "search", whenEmpty: "api.tavily.com / api.search.brave.com", enabled: set("WEB_SEARCH_API_KEY")},
	{env: "GEMINI_API_KEY", component: "models", whenEmpty: "generativelanguage.googleapis.com", note: "Gemini key on the runtime", enabled: set("GEMINI_API_KEY")},
	{env: "ANTHROPIC_API_KEY", component: "models", whenEmpty: "api.anthropic.com", enabled: set("ANTHROPIC_API_KEY")},
	{env: "OPENAI_API_KEY", component: "models", whenEmpty: "api.openai.com", enabled: func(g func(string) string) bool {
		return strings.TrimSpace(g("OPENAI_API_KEY")) != "" && strings.TrimSpace(g("OPENAI_BASE_URL")) == ""
	}},
	{env: "DEEPSEEK_API_KEY", component: "models", whenEmpty: "api.deepseek.com", enabled: set("DEEPSEEK_API_KEY")},
	{env: "KIMI_API_KEY", component: "models", whenEmpty: "api.moonshot.ai", enabled: set("KIMI_API_KEY")},
}

// Audit lists every configured endpoint and which of them are outside the perimeter. extra are endpoints another service
// reported (the runtime tells which model hosts it has). env is os.Getenv in production.
func Audit(get func(string) string, extra ...Endpoint) Report {
	r := Report{OfflineMode: truthy(get("OFFLINE_MODE"))}
	seen := map[string]bool{}
	add := func(e Endpoint) {
		k := e.Component + "|" + e.Setting + "|" + e.Host
		if seen[k] {
			return
		}
		seen[k] = true
		r.Endpoints = append(r.Endpoints, e)
		if e.External {
			r.External = append(r.External, e)
		}
	}
	for _, s := range sources {
		v := strings.TrimSpace(get(s.env))
		if s.whenEmpty != "" {
			if s.enabled != nil && s.enabled(get) {
				add(Endpoint{Component: s.component, Setting: s.env, Host: s.whenEmpty, External: true, Note: s.note})
			}
			continue
		}
		if v == "" {
			if s.env == "MEETINGS_JITSI_BASE_URL" {
				add(Endpoint{Component: "meetings", Setting: s.env, Host: "meet.jit.si", External: true,
					Note: "default video-call links point to a public service: set your own Jitsi"})
			}
			continue
		}
		h := HostOf(v)
		if h == "" {
			continue
		}
		add(Endpoint{Component: s.component, Setting: s.env, Host: h, External: !IsPrivateHost(h), Note: s.note})
	}
	for _, e := range extra {
		add(e)
	}
	sort.Slice(r.Endpoints, func(i, j int) bool {
		return r.Endpoints[i].Component+r.Endpoints[i].Setting < r.Endpoints[j].Component+r.Endpoints[j].Setting
	})
	sort.Slice(r.External, func(i, j int) bool {
		return r.External[i].Component+r.External[i].Setting < r.External[j].Component+r.External[j].Setting
	})
	r.Clean = len(r.External) == 0
	return r
}

// ---- egress guard ----

// ErrOffline is returned by the guarded transport. It never reaches a person (the callers translate failures).
var ErrOffline = errors.New("offline mode: connection outside the perimeter refused")

var guardOnce sync.Once

// GuardDefaultTransport makes http.DefaultTransport (and so http.DefaultClient and every client that does not bring its own
// transport) refuse any connection whose resolved address is public. Called once at start when OFFLINE_MODE=true. It checks
// the address that is actually dialled, so a public name that resolves to a private address is allowed and a private-looking
// name that resolves to a public one is refused.
func GuardDefaultTransport() {
	guardOnce.Do(func() {
		base, ok := http.DefaultTransport.(*http.Transport)
		if !ok {
			return
		}
		t := base.Clone()
		t.Proxy = nil // a proxy would be a way out
		d := &net.Dialer{Timeout: 10 * time.Second, KeepAlive: 30 * time.Second, Control: ControlPrivateOnly}
		t.DialContext = d.DialContext
		http.DefaultTransport = t
		if http.DefaultClient.Transport == nil {
			http.DefaultClient.Transport = t
		}
	})
}

// ControlPrivateOnly is a net.Dialer.Control that refuses a public destination address.
func ControlPrivateOnly(network, address string, _ syscall.RawConn) error {
	host, _, err := net.SplitHostPort(address)
	if err != nil {
		return ErrOffline
	}
	if ip := net.ParseIP(host); ip == nil || !isPrivateIP(ip) {
		return ErrOffline
	}
	return nil
}

// Dial helper for tests and for components that build their own client: refuse a public address.
func DialPrivateOnly(ctx context.Context, network, addr string) (net.Conn, error) {
	d := &net.Dialer{Timeout: 10 * time.Second, Control: ControlPrivateOnly}
	return d.DialContext(ctx, network, addr)
}
