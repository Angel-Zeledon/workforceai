package webtool

import (
	"context"
	"errors"
	"net/netip"
	"testing"
)

func mustInternal(t *testing.T, entries []string, ports []int) *Internal {
	t.Helper()
	in, err := ParseInternal(entries, ports)
	if err != nil {
		t.Fatalf("ParseInternal(%v): %v", entries, err)
	}
	return &in
}

// Whatever the administrator types, these never become reachable.
func TestParseInternalRefusesDangerousRanges(t *testing.T) {
	for _, e := range []string{
		"0.0.0.0/0", "::/0", "127.0.0.0/8", "127.0.0.1", "::1", "169.254.0.0/16", "169.254.169.254", "169.254.169.254/32", "fe80::/10",
		"fd00:ec2::254", "fd00:ec2::/32", "100.100.100.200", "192.0.0.192", "0.0.0.0", "224.0.0.1", "8.8.8.8", "8.8.8.0/24", "1.1.1.1/32",
		"10.0.0.0/7", "10.0.0.0/4", "172.0.0.0/8", "192.0.0.0/8", "::ffff:10.0.0.0/104", "fc00::/6", "2001:db8::/32",
		"64:ff9b::a00:1", "2002:a00:1::/48", "localhost", "metadata.google.internal", "metadata", "instance-data", "127.0.0.1.nip.io.localhost",
		"2130706433", "0x7f.1", "http://erp.corp", "erp.corp/x", "user@erp.corp", "*.corp.example", "10.0.0.1:80",
	} {
		if _, err := ParseInternal([]string{e}, nil); err == nil {
			t.Errorf("%q must not be accepted as an allowed range", e)
		}
	}
	for _, p := range []int{22, 25, 3306, 5432, 6379, 2375, 0, -1, 70000} {
		if _, err := ParseInternal([]string{"10.0.0.0/8"}, []int{p}); err == nil {
			t.Errorf("port %d must not be accepted", p)
		}
	}
	for _, e := range []string{"10.0.0.0/8", "10.20.0.0/16", "172.16.0.0/12", "192.168.1.5", "100.65.0.0/16", "fd12:3456::/48", "erp.corp.example.local", "erp"} {
		if _, err := ParseInternal([]string{e}, []int{8080}); err != nil {
			t.Errorf("%q should be accepted: %v", e, err)
		}
	}
}

func TestInternalOffByDefault(t *testing.T) {
	g := NetGuard{}
	for _, u := range []string{"http://10.0.0.5/", "https://192.168.1.1/", "https://[fd12::1]/", "https://erp.corp.example.local/"} {
		if _, _, err := g.CheckURL(u); err == nil {
			t.Errorf("%s must be refused without a policy", u)
		}
	}
}

func TestInternalAllowsOnlyListedRanges(t *testing.T) {
	g := NetGuard{Internal: mustInternal(t, []string{"10.20.0.0/16", "erp.corp.example.local"}, []int{8443})}
	if _, _, err := g.CheckURL("https://10.20.3.4/x"); err != nil {
		t.Fatalf("listed range: %v", err)
	}
	if _, _, err := g.CheckURL("https://10.20.3.4:8443/x"); err != nil {
		t.Fatalf("listed extra port: %v", err)
	}
	if _, _, err := g.CheckURL("https://10.20.3.4:5432/x"); !errors.Is(err, ErrPort) {
		t.Fatalf("unlisted port: %v", err)
	}
	for _, u := range []string{
		"https://10.21.0.1/", "https://192.168.0.1/", "https://127.0.0.1/", "https://[::1]/", "https://169.254.169.254/latest/meta-data",
		"https://[::ffff:169.254.169.254]/", "https://[::ffff:127.0.0.1]/", "https://[fd00:ec2::254]/", "https://100.100.100.200/",
		"https://2130706433/", "https://0x0a140304/", "https://metadata.google.internal/", "https://localhost/",
		"https://other.corp.example.local/", "https://[::ffff:10.20.3.4]:9999/",
	} {
		if _, _, err := g.CheckURL(u); err == nil {
			t.Errorf("%s must stay refused", u)
		}
	}
	// IPv4-mapped spelling of a listed address is the listed address (same host): allowed, as is the plain form.
	if _, _, err := g.CheckURL("https://[::ffff:10.20.3.4]/"); err != nil {
		t.Errorf("mapped form of a listed address is the same address: %v", err)
	}
	if _, _, err := g.CheckURL("https://erp.corp.example.local/x"); err != nil {
		t.Fatalf("listed host: %v", err)
	}
}

// DNS rebinding and mixed answers when the internal network is on.
func TestInternalResolveJudgesEveryAnswer(t *testing.T) {
	ctx := context.Background()
	in := mustInternal(t, []string{"10.20.0.0/16", "erp.corp.example.local"}, nil)
	r := &fakeResolver{m: map[string][]string{
		"erp.corp.example.local":  {"10.20.0.7"},
		"erp-meta.example.com":    {"10.20.0.7", "169.254.169.254"}, // one bad record rejects the host
		"rebind.example.com":      {"203.0.113.9"},
		"mixed.example.com":       {"8.8.8.8", "10.99.0.1"}, // private, but not listed
		"in.example.com":          {"10.20.1.1"},            // a public-looking name that points inside a listed range
		"loop.corp.example.local": {"127.0.0.1"},
		"meta.corp.example.local": {"169.254.169.254"},
	}}
	g := NetGuard{Resolver: r, Internal: in}
	if a, err := g.Resolve(ctx, "erp.corp.example.local"); err != nil || a[0] != netip.MustParseAddr("10.20.0.7") {
		t.Fatalf("listed name: %v %v", a, err)
	}
	if a, err := g.Resolve(ctx, "in.example.com"); err != nil || len(a) != 1 {
		t.Fatalf("name into a listed range: %v %v", a, err)
	}
	for _, h := range []string{"erp-meta.example.com", "mixed.example.com", "rebind.example.com", "nope.example.com"} {
		if _, err := g.Resolve(ctx, h); err == nil {
			t.Errorf("%s must be refused", h)
		}
	}
	// A listed host name can never be used to reach loopback or metadata: only the private ranges open up.
	gl := NetGuard{Resolver: r, Internal: mustInternal(t, []string{"loop.corp.example.local", "meta.corp.example.local"}, nil)}
	for _, h := range []string{"loop.corp.example.local", "meta.corp.example.local"} {
		if _, err := gl.Resolve(ctx, h); err == nil {
			t.Errorf("%s is listed but points at loopback or metadata: must be refused", h)
		}
	}
}

// The kernel-level check judges the final socket address too (a second lookup that rebinds cannot slip through).
func TestInternalControlFuncJudgesTheSocket(t *testing.T) {
	g := NetGuard{Internal: mustInternal(t, []string{"10.20.0.0/16", "erp.corp.example.local"}, nil)}
	ok := func(host, addr string) bool { return g.ControlFuncFor(host)("tcp", addr, nil) == nil }
	if !ok("", "10.20.0.1:443") {
		t.Error("listed range")
	}
	if ok("", "10.30.0.1:443") {
		t.Error("unlisted private address from an IP literal")
	}
	if !ok("erp.corp.example.local", "10.30.0.1:443") {
		t.Error("a listed name may reach any private address it resolves to")
	}
	if ok("other.example.com", "10.30.0.1:443") {
		t.Error("an unlisted name may not")
	}
	for _, a := range []string{"127.0.0.1:443", "[::1]:443", "169.254.169.254:80", "[::ffff:169.254.169.254]:80", "[fd00:ec2::254]:80", "100.100.100.200:80", "0.0.0.0:80"} {
		if ok("erp.corp.example.local", a) || ok("", a) {
			t.Errorf("%s must be refused at the socket", a)
		}
	}
	if ok("", "10.20.0.1:22") {
		t.Error("port 22 is not allowed")
	}
}
