package evidence

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"io"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/accessreview"
	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/domain"
)

func key(t *testing.T) ed25519.PrivateKey {
	_, k, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	return k
}

func period() Period {
	return Period{From: time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC), To: time.Date(2026, 7, 1, 0, 0, 0, 0, time.UTC)}
}

func sources(rec *[]string) Sources {
	ts := time.Date(2026, 3, 1, 12, 0, 0, 0, time.UTC)
	return Sources{
		QueryAudit: func(_ context.Context, org string, q domain.AuditQuery) (domain.AuditPage, error) {
			if q.Action == "legal_hold.*" {
				return domain.AuditPage{Items: []domain.AuditLog{{ID: "a1", TS: ts, Actor: "u1", Action: "legal_hold.opened", OrgID: org, Seq: 1, Hash: "h1"}}}, nil
			}
			return domain.AuditPage{}, nil
		},
		VerifyChain: func(context.Context, string) (audit.Report, error) { return audit.Report{OK: true, Checked: 1}, nil },
		Campaigns: func(context.Context, string) ([]accessreview.Campaign, error) {
			return []accessreview.Campaign{{ID: "c1", Name: "Q1", CreatedAt: ts, Status: "closed"}}, nil
		},
		Items: func(context.Context, string, string) ([]accessreview.Item, error) {
			return []accessreview.Item{{ID: "i1", CampaignID: "c1", Status: "approved"}}, nil
		},
		Members: func(context.Context, string) ([]Member, error) {
			return []Member{{UserID: "u1", Email: "a@x.com", Role: "owner", MFAEnabled: true}, {UserID: "u2", Email: "b@x.com", Role: "member"}}, nil
		},
		Policy: func(context.Context, string) (SignInPolicy, error) { return SignInPolicy{RequireMFA: true}, nil },
		Record: func(_ context.Context, _, _, action string, _ map[string]any) { *rec = append(*rec, action) },
		Now:    func() time.Time { return ts },
	}
}

func TestBuildVerifyAndTamper(t *testing.T) {
	var rec []string
	b := &Builder{S: sources(&rec), Key: key(t)}
	res, err := b.Build(context.Background(), "org1", "u1", period())
	if err != nil {
		t.Fatal(err)
	}
	if strings.Join(rec, ",") != "evidence.export_started,evidence.exported" {
		t.Fatalf("audit entries: %v", rec)
	}
	want := Fingerprint(b.Key.Public().(ed25519.PublicKey))
	man, err := Verify(res.Zip, want)
	if err != nil {
		t.Fatalf("a fresh package must verify: %v", err)
	}
	// What is unavailable is said, with a reason (no git, no backup log in this test).
	got := map[string]bool{}
	for _, u := range man.Unavailable {
		got[u.Source] = true
		if u.Reason == "" {
			t.Errorf("%s has no reason", u.Source)
		}
	}
	if !got["change-management/changes.json"] || !got["host/backup-log"] {
		t.Errorf("unavailable = %+v", man.Unavailable)
	}
	if _, err := Verify(res.Zip, "0000000000000000"); err == nil {
		t.Error("a wrong fingerprint must be refused")
	}

	// Edit one file inside the zip: the hash no longer matches.
	zr, _ := zip.NewReader(bytes.NewReader(res.Zip), int64(len(res.Zip)))
	var out bytes.Buffer
	zw := zip.NewWriter(&out)
	for _, f := range zr.File {
		rc, _ := f.Open()
		data, _ := io.ReadAll(rc)
		rc.Close()
		if f.Name == "identity/members-and-roles.json" {
			data = bytes.Replace(data, []byte(`"with_mfa": 1`), []byte(`"with_mfa": 2`), 1)
		}
		w, _ := zw.Create(f.Name)
		w.Write(data)
	}
	zw.Close()
	if _, err := Verify(out.Bytes(), want); err == nil || !strings.Contains(err.Error(), "modificado") {
		t.Errorf("tampered file must be detected, got %v", err)
	}
}

func TestManifestSignedWithAnotherKeyIsRefused(t *testing.T) {
	var rec []string
	good := &Builder{S: sources(&rec), Key: key(t)}
	res, err := good.Build(context.Background(), "org1", "u1", period())
	if err != nil {
		t.Fatal(err)
	}
	other := Fingerprint(key(t).Public().(ed25519.PublicKey))
	if _, err := Verify(res.Zip, other); err == nil {
		t.Error("the fingerprint the auditor holds must match the signing key")
	}
}

func TestAuditSliceContent(t *testing.T) {
	var rec []string
	b := &Builder{S: sources(&rec), Key: key(t)}
	res, err := b.Build(context.Background(), "org1", "u1", period())
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range res.Manifest.Files {
		if f.Path == "audit/retention-legal-hold-and-keys.jsonl" && f.Records != 1 {
			t.Errorf("legal hold slice records = %d, want 1", f.Records)
		}
		if f.Path == "audit/access-and-role-changes.jsonl" && f.Records != 0 {
			t.Errorf("access slice should be empty in this fixture, got %d", f.Records)
		}
	}
}

func TestParseGitLog(t *testing.T) {
	raw := "aaa\x1f2026-03-01T10:00:00+01:00\x1fAna\x1ffeat: x\x1fHEAD -> main, tag: v1.0\n" +
		"bbb\x1f2025-12-31T10:00:00Z\x1fLuis\x1fold\x1f\n" +
		"broken line\n" +
		"ccc\x1f2026-07-01T00:00:00Z\x1fAna\x1fexactly at the end (excluded)\x1f\n"
	got := ParseGitLog([]byte(raw), period())
	if len(got) != 1 || got[0].Commit != "aaa" || got[0].Tag != "v1.0" {
		t.Fatalf("got %+v", got)
	}
}

func TestPeriodAndKeyValidation(t *testing.T) {
	var rec []string
	b := &Builder{S: sources(&rec), Key: key(t)}
	p := period()
	if _, err := b.Build(context.Background(), "o", "u", Period{From: p.To, To: p.From}); err == nil {
		t.Error("inverted period must fail")
	}
	if _, err := (&Builder{S: sources(&rec)}).Build(context.Background(), "o", "u", p); err == nil {
		t.Error("no key must fail")
	}
	if _, err := KeyFromEnv(""); err == nil {
		t.Error("empty key must fail with instructions")
	}
}
