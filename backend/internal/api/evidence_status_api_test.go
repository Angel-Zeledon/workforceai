package api_test

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/evidence"
	"aiworkforce/backend/internal/status"
)

type fakeEvidence struct{ calls int }

func (f *fakeEvidence) Build(_ context.Context, org, actor string, _ evidence.Period) (evidence.Result, error) {
	f.calls++
	return evidence.Result{Zip: []byte("PK-fake"), Manifest: evidence.Manifest{Signature: evidence.SignatureInfo{Fingerprint: "abc123"}}}, nil
}

// The evidence export belongs to the compliance and platform functions only; the status page is public and carries no
// internal detail.
func TestEvidenceExportGatingAndPublicStatus(t *testing.T) {
	fe := &fakeEvidence{}
	e, owner, _, _, _, _, _, org := officesWorldSealedOpts(t, func(o *opts) {
		base := o.deps
		o.deps = func(x *api.Deps) {
			base(x)
			x.Evidence = fe
			x.Status = &status.Service{Store: &status.Mem{}, Probes: []status.Probe{{ID: "app", Name: "Aplicación web"}, {ID: "api", Name: "API"}}}
		}
	})
	ownerP := auth.Principal{UserID: e.userID(owner), OrgID: org, Role: auth.RoleOwner}
	email := "evidence-admin@example.com"
	e.register(email, "Xevid")
	if _, err := e.svc.AddMember(context.Background(), ownerP, email, auth.RoleAdmin); err != nil {
		t.Fatal(err)
	}
	s, err := e.svc.Login(context.Background(), auth.LoginInput{Email: email, Password: goodPW, OrgID: org}, auth.ClientMeta{})
	if err != nil {
		t.Fatal(err)
	}
	admin, adminID := s.AccessToken, e.userID(s.AccessToken)
	body := map[string]any{"from": "2026-01-01", "to": "2026-06-30"}
	path := api1 + "/compliance/evidence-export"

	if c := e.status("POST", path, "", body); c != 401 {
		t.Fatalf("without a session = %d, want 401", c)
	}
	// An administrator with finance only holds neither function.
	e.json("PUT", api1+"/members/"+adminID+"/functions", owner, map[string]any{"functions": []string{"finance"}}, 200)
	if c := e.status("POST", path, admin, body); c != 403 {
		t.Fatalf("finance-only administrator = %d, want 403", c)
	}
	// Platform opens it.
	e.json("PUT", api1+"/members/"+adminID+"/functions", owner, map[string]any{"functions": []string{"platform"}}, 200)
	resp, raw := e.do("POST", path, admin, body, nil)
	if resp.StatusCode != 200 || string(raw) != "PK-fake" || resp.Header.Get("Content-Type") != "application/zip" {
		t.Fatalf("platform administrator: %d %q %s", resp.StatusCode, raw, resp.Header.Get("Content-Type"))
	}
	if resp.Header.Get("X-Evidence-Key-Fingerprint") != "abc123" {
		t.Errorf("the key fingerprint must travel with the file")
	}
	if c := e.status("POST", path, owner, map[string]any{"from": "2026-06-30", "to": "2026-01-01"}); c != 400 {
		t.Errorf("inverted period = %d, want 400", c)
	}
	if c := e.status("POST", path, owner, map[string]any{"from": "2024-01-01", "to": "2026-06-30"}); c != 400 {
		t.Errorf("a period over 400 days = %d, want 400", c)
	}
	if fe.calls != 1 {
		t.Errorf("builder calls = %d, want 1 (refused requests must not build)", fe.calls)
	}

	// Public status: no token, no internal detail.
	resp, raw = e.do("GET", api1+"/status", "", nil, nil)
	out := string(raw)
	if resp.StatusCode != 200 || !strings.Contains(out, `"overall":"operational"`) || strings.Contains(out, "error") {
		t.Fatalf("status: %d %s", resp.StatusCode, out)
	}
}
