package api_test

import (
	"crypto/ed25519"
	"crypto/rand"
	"encoding/json"
	"testing"
	"time"

	"aiworkforce/backend/internal/license"
)

var licNow = time.Date(2027, 3, 1, 12, 0, 0, 0, time.UTC)

func licKeys(t *testing.T) (ed25519.PrivateKey, license.KeySet) {
	t.Helper()
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	return priv, license.KeySet{"k1": pub}
}

func licFile(t *testing.T, priv ed25519.PrivateKey, id string, issued, until time.Time) []byte {
	t.Helper()
	raw, err := license.Sign(priv, "k1", license.Payload{ID: id, Customer: "Acme", Edition: "enterprise", Seats: 100, IssuedAt: issued, ValidUntil: &until, GraceDays: 30})
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

func onPremManager(keys license.KeySet) *license.Manager {
	return &license.Manager{Mode: license.ModeOnPrem, Keys: keys, Store: &license.MemStore{}, Now: func() time.Time { return licNow }}
}

// An expired license makes the product read-only: reads and the license upload stay open, every write is refused with a
// stable code, and nothing is deleted.
func TestExpiredLicenseIsReadOnlyOverHTTP(t *testing.T) {
	priv, keys := licKeys(t)
	m := onPremManager(keys)
	if _, err := m.Upload(t.Context(), licFile(t, priv, "L-1", licNow.AddDate(-2, 0, 0), licNow.AddDate(-1, 0, 0)), "t"); err != nil {
		t.Fatal(err)
	}
	e := newEnv(t, opts{license: m})
	if resp, body := e.do("GET", "/api/v1/agents", "", nil, nil); resp.StatusCode != 200 {
		t.Fatalf("reads must keep working: %d %s", resp.StatusCode, body)
	}
	resp, body := e.do("POST", "/api/v1/requests", "", map[string]any{"text": "hola"}, nil)
	var out struct{ Code string }
	_ = json.Unmarshal(body, &out)
	if resp.StatusCode != 423 || out.Code != "license_read_only" {
		t.Fatalf("write must be refused: %d %s", resp.StatusCode, body)
	}
	if resp, _ := e.do("DELETE", "/api/v1/agents/any", "", nil, nil); resp.StatusCode != 423 {
		t.Fatalf("delete must be refused too: %d", resp.StatusCode)
	}
	resp, body = e.do("GET", "/api/v1/license/status", "", nil, nil)
	var st struct {
		State    string
		ReadOnly bool `json:"read_only"`
		Warn     bool
		Mode     string
	}
	_ = json.Unmarshal(body, &st)
	if resp.StatusCode != 200 || st.State != "expired" || !st.ReadOnly || !st.Warn || st.Mode != "onprem" {
		t.Fatalf("status: %d %s", resp.StatusCode, body)
	}
}

func TestUploadingARenewalReopensWritesAndAForgeryChangesNothing(t *testing.T) {
	priv, keys := licKeys(t)
	_, otherKeys := licKeys(t)
	m := onPremManager(keys)
	e := newEnv(t, opts{license: m})
	// no license yet: read-only
	if resp, _ := e.do("POST", "/api/v1/requests", "", map[string]any{"text": "x"}, nil); resp.StatusCode != 423 {
		t.Fatalf("missing license: %d", resp.StatusCode)
	}
	// forged (signed by a key the product does not trust)
	fpriv, _ := licKeys(t)
	_ = otherKeys
	forged := licFile(t, fpriv, "L-X", licNow.AddDate(0, -1, 0), licNow.AddDate(10, 0, 0))
	resp, body := e.do("POST", "/api/v1/license", "", forged, nil)
	var out struct{ Code string }
	_ = json.Unmarshal(body, &out)
	if resp.StatusCode != 422 || out.Code != "license_bad_signature" {
		t.Fatalf("forged upload: %d %s", resp.StatusCode, body)
	}
	if resp, _ := e.do("POST", "/api/v1/license", "", []byte("not a license"), nil); resp.StatusCode != 422 {
		t.Fatalf("garbage upload: %d", resp.StatusCode)
	}
	if resp, _ := e.do("POST", "/api/v1/requests", "", map[string]any{"text": "x"}, nil); resp.StatusCode != 423 {
		t.Fatal("still read-only after refused uploads")
	}
	// the real one
	good := licFile(t, priv, "L-2", licNow.AddDate(0, -1, 0), licNow.AddDate(1, 0, 0))
	if resp, body := e.do("POST", "/api/v1/license", "", good, nil); resp.StatusCode != 200 {
		t.Fatalf("upload: %d %s", resp.StatusCode, body)
	}
	if resp, body := e.do("POST", "/api/v1/requests", "", map[string]any{"text": "x"}, nil); resp.StatusCode == 423 {
		t.Fatalf("writes must reopen: %d %s", resp.StatusCode, body)
	}
	resp, body = e.do("GET", "/api/v1/license", "", nil, nil)
	var v struct {
		Status  struct{ Customer string }
		Modules []struct {
			ID      string
			Covered bool
		}
	}
	_ = json.Unmarshal(body, &v)
	if resp.StatusCode != 200 || v.Status.Customer != "Acme" || len(v.Modules) == 0 {
		t.Fatalf("view: %d %s", resp.StatusCode, body)
	}
}

func TestHostedModeNeedsNoLicense(t *testing.T) {
	m := &license.Manager{Mode: license.ModeHosted, Now: func() time.Time { return licNow }}
	e := newEnv(t, opts{license: m})
	if resp, body := e.do("POST", "/api/v1/requests", "", map[string]any{"text": "x"}, nil); resp.StatusCode == 423 {
		t.Fatalf("hosted must never be gated: %s", body)
	}
	resp, body := e.do("GET", "/api/v1/license/status", "", nil, nil)
	var st struct {
		Mode string
		Warn bool
	}
	_ = json.Unmarshal(body, &st)
	if resp.StatusCode != 200 || st.Mode != "hosted" || st.Warn {
		t.Fatalf("%d %s", resp.StatusCode, body)
	}
}

func TestOfflineAuditEndpoint(t *testing.T) {
	_, keys := licKeys(t)
	m := onPremManager(keys)
	t.Setenv("OFFLINE_MODE", "true")
	t.Setenv("OPENAI_API_KEY", "sk-test-not-real")
	e := newEnv(t, opts{license: m})
	resp, body := e.do("GET", "/api/v1/system/offline", "", nil, nil)
	var r struct {
		OfflineMode bool `json:"offline_mode"`
		Clean       bool
		External    []struct{ Host string }
	}
	_ = json.Unmarshal(body, &r)
	found := false
	for _, x := range r.External {
		found = found || x.Host == "api.openai.com"
	}
	if resp.StatusCode != 200 || !r.OfflineMode || r.Clean || !found {
		t.Fatalf("%d %s", resp.StatusCode, body)
	}
}
