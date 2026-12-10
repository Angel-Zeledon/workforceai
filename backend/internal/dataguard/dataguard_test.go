package dataguard

import (
	"context"
	"errors"
	"slices"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

const org = "org-1"

var owner = offices.Viewer{UserID: "u-owner", Admin: true}

// a tree: Finanzas > Cuentas por pagar > Proveedores nacionales, and Ventas apart.
func newSvc(t *testing.T) (*Service, map[string]string) {
	t.Helper()
	ctx := context.Background()
	depts := []offices.Dept{{ID: "d-fin", Name: "Finanzas"}, {ID: "d-ap", Name: "Cuentas por pagar", ParentID: "d-fin"},
		{ID: "d-nat", Name: "Proveedores nacionales", ParentID: "d-ap"}, {ID: "d-sales", Name: "Ventas"}}
	people := []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}}
	of := offices.New(offices.Config{Store: offices.NewMemStore(), TTL: 1,
		Departments: func(context.Context, string) ([]offices.Dept, error) { return depts, nil },
		Placements:  func(context.Context, string) (map[string]string, error) { return map[string]string{}, nil },
		AgentDepts:  func(context.Context, string) (map[string]string, error) { return map[string]string{}, nil },
		People:      func(context.Context, string) ([]offices.Person, error) { return people, nil },
		Agents:      func(context.Context, string) ([]offices.AgentRef, error) { return nil, nil },
	})
	ids := map[string]string{}
	for _, d := range []string{"d-fin", "d-ap", "d-nat", "d-sales"} {
		o, err := of.Enable(ctx, org, owner, d, offices.Open)
		if err != nil {
			t.Fatal(err)
		}
		ids[d] = o.ID
	}
	now := time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)
	return &Service{Store: NewMemStore(), Offices: of, TTL: time.Nanosecond, Now: func() time.Time { now = now.Add(time.Minute); return now }}, ids
}

func TestNothingMandatoryByDefault(t *testing.T) {
	s, ids := newSvc(t)
	e := s.Effective(context.Background(), org, ids["d-fin"])
	if e.ZeroRetentionRequired || len(e.DataRegions) != 0 {
		t.Fatalf("default = %+v", e)
	}
	if f := s.RuntimeFields(context.Background(), org, ids["d-fin"]); len(f) != 0 {
		t.Fatalf("nothing to send, got %v", f)
	}
}

func TestDepartmentRuleInheritsDownTheTree(t *testing.T) {
	s, ids := newSvc(t)
	ctx := context.Background()
	if _, err := s.SetOffice(ctx, org, "u-cumpl", ids["d-ap"], true); err != nil {
		t.Fatal(err)
	}
	for office, want := range map[string]bool{ids["d-fin"]: false, ids["d-ap"]: true, ids["d-nat"]: true, ids["d-sales"]: false, "": false} {
		if got := s.Effective(ctx, org, office).ZeroRetentionRequired; got != want {
			t.Errorf("office %q: required = %v, want %v", office, got, want)
		}
	}
	v, err := s.ViewOffice(ctx, org, ids["d-nat"])
	if err != nil || !v.Required || v.Own || v.Inherits != ids["d-ap"] || v.InheritsName != "Cuentas por pagar" {
		t.Fatalf("view of the leaf = %+v %v", v, err)
	}
}

func TestAChildCannotRelaxWhatAParentDemands(t *testing.T) {
	s, ids := newSvc(t)
	ctx := context.Background()
	s.SetOffice(ctx, org, "u", ids["d-fin"], true)
	if _, err := s.SetOffice(ctx, org, "u", ids["d-nat"], false); err != nil {
		t.Fatal(err)
	}
	if !s.Effective(ctx, org, ids["d-nat"]).ZeroRetentionRequired {
		t.Fatal("the strictest rule must win down the tree")
	}
}

func TestCompanyWideRuleBindsEveryDepartmentAndGeneral(t *testing.T) {
	s, ids := newSvc(t)
	ctx := context.Background()
	if _, _, err := s.PutOrg(ctx, org, "u", OrgSettings{ZeroRetention: true}); err != nil {
		t.Fatal(err)
	}
	for _, o := range []string{ids["d-sales"], ids["d-nat"], offices.GeneralID, ""} {
		if !s.Effective(ctx, org, o).ZeroRetentionRequired {
			t.Errorf("office %q not bound", o)
		}
	}
	// a rule on General speaks for everybody too
	s2, ids2 := newSvc(t)
	s2.SetOffice(ctx, org, "u", offices.GeneralID, true)
	if !s2.Effective(ctx, org, ids2["d-sales"]).ZeroRetentionRequired {
		t.Fatal("a rule on General binds the departments")
	}
}

func TestOtherOrganizationsAreNotAffected(t *testing.T) {
	s, ids := newSvc(t)
	ctx := context.Background()
	s.PutOrg(ctx, org, "u", OrgSettings{ZeroRetention: true, HomeRegion: "eu"})
	if e := s.Effective(ctx, "org-2", ids["d-fin"]); e.ZeroRetentionRequired || len(e.DataRegions) != 0 {
		t.Fatalf("org-2 inherited org-1's rules: %+v", e)
	}
}

func TestAttestationIsRecordedAndOnlyOnNewProviders(t *testing.T) {
	s, _ := newSvc(t)
	ctx := context.Background()
	_, a, err := s.PutOrg(ctx, org, "u-cumpl", OrgSettings{ZDRAttested: []string{"Anthropic", "anthropic"}})
	if err != nil || !slices.Equal(a.ZDRAttested, []string{"anthropic"}) || a.ZDRAttestedBy != "u-cumpl" || a.ZDRAttestedAt == nil {
		t.Fatalf("attestation = %+v %v", a, err)
	}
	at := *a.ZDRAttestedAt
	_, b, _ := s.PutOrg(ctx, org, "u-other", OrgSettings{ZDRAttested: []string{"anthropic"}, HomeRegion: "eu"})
	if b.ZDRAttestedBy != "u-cumpl" || !b.ZDRAttestedAt.Equal(at) {
		t.Fatalf("an unrelated change must not re-sign the attestation: %+v", b)
	}
	_, c, _ := s.PutOrg(ctx, org, "u-other", OrgSettings{})
	if c.ZDRAttestedBy != "" || c.ZDRAttestedAt != nil {
		t.Fatalf("removing every attestation clears who attested: %+v", c)
	}
}

func TestValidation(t *testing.T) {
	s, _ := newSvc(t)
	ctx := context.Background()
	for _, in := range []OrgSettings{{HomeRegion: "mars"}, {AllowedRegions: []string{"eu", "xx"}}, {ZDRAttested: []string{"skynet"}},
		{ProviderRegions: map[string]string{"skynet": "eu"}}, {ProviderRegions: map[string]string{"openai": "moon"}}} {
		if _, _, err := s.PutOrg(ctx, org, "u", in); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%+v accepted: %v", in, err)
		}
	}
	if _, err := s.SetOffice(ctx, org, "u", "no-such-office", true); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown office: %v", err)
	}
}

func TestResidencyDefaultsToTheHomeRegionAndTravels(t *testing.T) {
	s, ids := newSvc(t)
	ctx := context.Background()
	s.PutOrg(ctx, org, "u", OrgSettings{HomeRegion: "EU", ProviderRegions: map[string]string{"anthropic": "eu", "openai": "us"}})
	f := s.RuntimeFields(ctx, org, ids["d-fin"])
	if !slices.Equal(f["data_regions"].([]string), []string{"eu"}) || f["provider_regions"].(map[string]string)["openai"] != "us" {
		t.Fatalf("runtime fields = %v", f)
	}
	s.PutOrg(ctx, org, "u", OrgSettings{HomeRegion: "eu", AllowedRegions: []string{"uk", "eu"}})
	if r := s.Effective(ctx, org, "").DataRegions; !slices.Equal(r, []string{"eu", "uk"}) {
		t.Fatalf("allowed regions = %v", r)
	}
}

func TestFailsClosedWhenTheSettingsCannotBeRead(t *testing.T) {
	s, ids := newSvc(t)
	s.Store = brokenStore{}
	e := s.Effective(context.Background(), org, ids["d-fin"])
	if !e.ZeroRetentionRequired || len(e.DataRegions) == 0 {
		t.Fatalf("a failing store must close the door: %+v", e)
	}
	if s.Block(context.Background(), org, "openai") == "" {
		t.Fatal("Block must refuse when the settings are unreadable")
	}
}

type brokenStore struct{ *MemStore }

func (brokenStore) Org(context.Context, string) (OrgSettings, bool, error) {
	return OrgSettings{}, false, errors.New("db down")
}
func (brokenStore) Offices(context.Context, string) ([]OfficeRule, error) {
	return nil, errors.New("db down")
}

func TestBlockForCompanyWideProviders(t *testing.T) {
	s, ids := newSvc(t)
	ctx := context.Background()
	if got := s.Block(ctx, org, "openai"); got != "" {
		t.Fatalf("no rule: %q", got)
	}
	// a rule in ONE department is enough to keep unattested embeddings away: the index mixes every department's text
	s.SetOffice(ctx, org, "u", ids["d-sales"], true)
	if got := s.Block(ctx, org, "openai"); got != "zero_retention_unavailable" {
		t.Fatalf("zero retention anywhere: %q", got)
	}
	s.PutOrg(ctx, org, "u", OrgSettings{ZDRAttested: []string{"openai"}})
	if got := s.Block(ctx, org, "openai"); got != "" {
		t.Fatalf("attested: %q", got)
	}
	s.PutOrg(ctx, org, "u", OrgSettings{ZDRAttested: []string{"openai"}, HomeRegion: "eu", ProviderRegions: map[string]string{"openai": "us", "custom": "eu"}})
	if got := s.Block(ctx, org, "openai"); got != "region_blocked" {
		t.Fatalf("openai in the US, rule says EU: %q", got)
	}
	if got := s.Block(ctx, org, "gemini"); got != "region_blocked" {
		t.Fatalf("undeclared region must block: %q", got)
	}
}

func TestHoldingFloorBindsTheCompanyAndFailsClosed(t *testing.T) {
	s, ids := newSvc(t)
	ctx := context.Background()
	zdr, regions := true, []string{"mx", "us"}
	var ferr error
	s.Floor = func(context.Context, string) (bool, []string, error) { return zdr, regions, ferr }
	e := s.Effective(ctx, org, ids["d-sales"])
	if !e.ZeroRetentionRequired || !slices.Equal(e.DataRegions, []string{"mx", "us"}) {
		t.Fatalf("floor not applied: %+v", e)
	}
	// the company can narrow the regions, never widen them
	if _, _, err := s.PutOrg(ctx, org, "u1", OrgSettings{HomeRegion: "mx", AllowedRegions: []string{"mx", "eu"}}); err != nil {
		t.Fatal(err)
	}
	if e := s.Effective(ctx, org, ""); !slices.Equal(e.DataRegions, []string{"mx"}) {
		t.Fatalf("regions = %v, want the intersection [mx]", e.DataRegions)
	}
	// no region in common: nothing is acceptable
	regions = []string{"us"}
	if e := s.Effective(ctx, org, ""); slices.Contains(e.DataRegions, "mx") || len(e.DataRegions) == 0 {
		t.Fatalf("disjoint regions must leave nothing acceptable: %v", e.DataRegions)
	}
	// an unreadable floor fails closed
	ferr = errors.New("db down")
	if e := s.Effective(ctx, org, ""); !e.ZeroRetentionRequired {
		t.Fatal("floor error must fail closed")
	}
}
