package riskallow

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/domain"
)

type tree map[string][]string // department -> chain (itself first)

func (t tree) Chain(_ context.Context, _, d string) []string { return t[d] }
func (t tree) Exists(_ context.Context, _, d string) bool    { _, ok := t[d]; return ok }

func manifests(t *testing.T) map[string]connections.Manifest {
	m, err := connections.LoadManifests()
	if err != nil {
		t.Fatal(err)
	}
	return m
}

func svc() *Service {
	return &Service{Store: NewMem(), Tree: tree{
		"fin":    {"fin"},
		"ap":     {"ap", "fin"},
		"ap-nat": {"ap-nat", "ap", "fin"},
		"ventas": {"ventas"},
	}}
}

const issues = "github/repo.issue_write"

func TestOnlyWriteCapabilitiesCanBeAllowed(t *testing.T) {
	s, m, ctx := svc(), manifests(t), context.Background()
	for _, c := range []string{"google_gmail/mail.send", "linkedin/post.create", "google_gmail/mail.draft", "github/repo.read", "nada/x", "sin-barra"} {
		err := s.Set(ctx, "o", Allowance{DeptID: "fin", Capability: c, Allow: true, Reason: "porque sí"}, m, "u")
		if !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%s: want invalid, got %v", c, err)
		}
	}
	if err := s.Set(ctx, "o", Allowance{DeptID: "fin", Capability: issues, Allow: true}, m, "u"); !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("a reason is mandatory: %v", err)
	}
	if err := s.Set(ctx, "o", Allowance{DeptID: "no-existe", Capability: issues, Allow: true, Reason: "r"}, m, "u"); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("a missing department: %v", err)
	}
}

func TestAllowanceGoesDownTheTreeAndStrictestWins(t *testing.T) {
	s, m, ctx := svc(), manifests(t), context.Background()
	var audited []string
	s.Audit = func(_ context.Context, _, action, _ string, _ map[string]any) { audited = append(audited, action) }
	if s.Effective(ctx, "o", "ap-nat", issues).Allowed {
		t.Fatal("closed by default")
	}
	if err := s.Set(ctx, "o", Allowance{DeptID: "fin", Capability: issues, Allow: true, Reason: "tickets internos"}, m, "cumplimiento"); err != nil {
		t.Fatal(err)
	}
	for _, d := range []string{"fin", "ap", "ap-nat"} {
		v := s.Effective(ctx, "o", d, issues)
		if !v.Allowed || v.Source != "fin" || v.Reason != "tickets internos" || v.By != "cumplimiento" {
			t.Errorf("%s: %+v", d, v)
		}
	}
	if s.Effective(ctx, "o", "ventas", issues).Allowed {
		t.Error("another branch must not inherit")
	}
	if s.Effective(ctx, "o", "ap", "github/repo.read").Allowed {
		t.Error("another capability must not inherit")
	}
	// a refusal below cancels the allowance for that branch only
	if err := s.Set(ctx, "o", Allowance{DeptID: "ap", Capability: issues, Allow: false, Reason: "proveedores: siempre con persona"}, m, "cumplimiento"); err != nil {
		t.Fatal(err)
	}
	if !s.Effective(ctx, "o", "fin", issues).Allowed || s.Effective(ctx, "o", "ap", issues).Allowed || s.Effective(ctx, "o", "ap-nat", issues).Allowed {
		t.Error("the refusal of ap must hold for ap and ap-nat, not for fin")
	}
	// a company-wide refusal beats an allowance of a department
	if err := s.Set(ctx, "o", Allowance{DeptID: OrgKey, Capability: issues, Allow: false, Reason: "congelado"}, m, "cumplimiento"); err != nil {
		t.Fatal(err)
	}
	if s.Effective(ctx, "o", "fin", issues).Allowed {
		t.Error("a company-wide refusal must win")
	}
	if len(audited) != 3 {
		t.Errorf("every decision is audited: %v", audited)
	}
	if err := s.Clear(ctx, "o", OrgKey, issues, "c"); err != nil {
		t.Fatal(err)
	}
	if !s.Effective(ctx, "o", "fin", issues).Allowed {
		t.Error("clearing the refusal brings the allowance back")
	}
	if s.Effective(ctx, "o", "dept-fantasma", issues).Allowed {
		t.Error("a department the tree does not know is not allowed")
	}
}
