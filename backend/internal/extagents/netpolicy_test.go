package extagents

import (
	"context"
	"errors"
	"net/netip"
	"testing"
	"time"

	"aiworkforce/backend/internal/webtool"
)

type fixedResolver map[string][]string

func (f fixedResolver) LookupNetIP(_ context.Context, _, host string) ([]netip.Addr, error) {
	var out []netip.Addr
	for _, s := range f[host] {
		out = append(out, netip.MustParseAddr(s))
	}
	if len(out) == 0 {
		return nil, errors.New("no such host")
	}
	return out, nil
}

// The default policy (no URLCheck) is the public one; an organization that was allowed a range can register agents in it,
// another organization cannot, and the metadata endpoints can never be allowed.
func TestNetPolicyOpensOnlyForTheOrganizationThatAskedAndNeverToMetadata(t *testing.T) {
	st := NewMemStore()
	au := &auditRec{}
	svc := New(Config{Store: st, Sealer: fakeSealer{}, Transport: &fakeTransport{out: "ok"}, Audit: au.write})
	ctx := context.Background()
	internal := func(r *RegisterInput) { r.EndpointURL = "https://10.20.0.5/hook" }

	if _, err := svc.Register(ctx, "org1", "ana", in(internal)); !errors.Is(err, ErrInvalid) {
		t.Fatalf("internal address before any policy: %v", err)
	}
	if _, err := svc.SetNetPolicy(ctx, "org1", "ti", NetPolicy{Enabled: true}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("on with an empty list must be refused: %v", err)
	}
	for _, bad := range []string{"169.254.169.254", "169.254.0.0/16", "127.0.0.1", "0.0.0.0/0", "metadata.google.internal", "fd00:ec2::254", "8.8.8.8/32"} {
		if _, err := svc.SetNetPolicy(ctx, "org1", "ti", NetPolicy{Enabled: true, Allow: []string{bad}}); !errors.Is(err, ErrInvalid) {
			t.Errorf("%s must never be allowed: %v", bad, err)
		}
	}
	p, err := svc.SetNetPolicy(ctx, "org1", "ti", NetPolicy{Enabled: true, Allow: []string{"10.20.0.0/16", " ERP.corp.example.local "}, Ports: []int{8443, 80}})
	if err != nil {
		t.Fatal(err)
	}
	if !p.Enabled || len(p.Allow) != 2 || len(p.Ports) != 1 || p.UpdatedBy != "ti" {
		t.Fatalf("saved policy: %+v", p)
	}
	if !au.has("external_agent.net_policy") {
		t.Fatalf("the change must be audited: %v", au.rows)
	}
	if _, err := svc.Register(ctx, "org1", "ana", in(internal)); err != nil {
		t.Fatalf("allowed range: %v", err)
	}
	if _, err := svc.Register(ctx, "org2", "eva", in(internal)); !errors.Is(err, ErrInvalid) {
		t.Fatalf("another organization must still be refused: %v", err)
	}
	for _, u := range []string{"https://10.21.0.5/hook", "https://169.254.169.254/latest", "https://127.0.0.1/x", "https://[::ffff:169.254.169.254]/x", "https://10.20.0.5:5432/x"} {
		if _, err := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.EndpointURL = u })); !errors.Is(err, ErrInvalid) {
			t.Errorf("%s must be refused even with the policy on: %v", u, err)
		}
	}
	// turning it off closes it again at once
	if _, err := svc.SetNetPolicy(ctx, "org1", "ti", NetPolicy{Enabled: false, Allow: []string{"10.20.0.0/16"}}); err != nil {
		t.Fatal(err)
	}
	if svc.Internal(ctx, "org1") != nil {
		t.Fatal("off means off")
	}
	if _, err := svc.Register(ctx, "org1", "ana", in(internal)); !errors.Is(err, ErrInvalid) {
		t.Fatalf("after turning it off: %v", err)
	}
}

// The transport reads the policy of the organization of the CALL, and only that one.
func TestTransportGuardFollowsTheOrganizationOfTheCall(t *testing.T) {
	st := NewMemStore()
	svc := New(Config{Store: st, Sealer: fakeSealer{}})
	ctx := context.Background()
	if _, err := svc.SetNetPolicy(ctx, "org1", "ti", NetPolicy{Enabled: true, Allow: []string{"10.20.0.0/16"}}); err != nil {
		t.Fatal(err)
	}
	tr := &HTTPTransport{Guard: webtool.NetGuard{Resolver: fixedResolver{"erp.example.com": {"10.20.0.9"}}}, Internal: svc.Internal}
	if g := tr.guard(OrgContext(ctx, "org1")); g.Internal == nil {
		t.Fatal("org1 allowed a range")
	}
	if g := tr.guard(OrgContext(ctx, "org2")); g.Internal != nil {
		t.Fatal("org2 did not")
	}
	if g := tr.guard(ctx); g.Internal != nil {
		t.Fatal("a call without an organization gets the public policy")
	}
	// a caller cannot smuggle a policy through the Guard field of the transport
	tr.Guard.Internal = &webtool.Internal{CIDRs: []netip.Prefix{netip.MustParsePrefix("10.0.0.0/8")}}
	if g := tr.guard(OrgContext(ctx, "org2")); g.Internal != nil {
		t.Fatal("the policy always comes from the organization")
	}
	// the invocation itself is refused before any connection for org2, and for metadata even for org1
	if _, err := tr.Invoke(OrgContext(ctx, "org2"), Invocation{Type: EndpointWebhook, URL: "https://10.20.0.9/hook", Input: "x"}); err == nil {
		t.Fatal("org2 must not reach the private range")
	}
	if _, err := tr.Invoke(OrgContext(ctx, "org1"), Invocation{Type: EndpointWebhook, URL: "https://169.254.169.254/latest", Input: "x"}); err == nil {
		t.Fatal("metadata is never reachable")
	}
	if _, err := tr.Invoke(OrgContext(ctx, "org1"), Invocation{Type: EndpointWebhook, URL: "https://[::ffff:127.0.0.1]/x", Input: "x"}); err == nil {
		t.Fatal("loopback is never reachable")
	}
}

func TestCostByDepartment(t *testing.T) {
	svc, _, _, st := setup(t)
	ctx := context.Background()
	a, _ := svc.Register(ctx, "org1", "ana", in(nil))
	b, _ := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.OfficeID = "legal"; r.Name = "Contratos" }))
	now := time.Now().UTC()
	put := func(id, ext, office, status string, cost float64, at time.Time) {
		_ = st.PutCall(ctx, "org1", Call{ID: id, ExtID: ext, OfficeID: office, Status: status, CostUSD: cost, CreatedAt: at})
	}
	put("c1", a.ID, "ventas", CallOK, 0.5, now)
	put("c2", a.ID, "ventas", CallOK, 0.5, now)
	put("c3", a.ID, "ventas", CallFailed, 0, now)
	put("c4", b.ID, "legal", CallOK, 3, now)
	put("c5", b.ID, "legal", CallOK, 9, now.AddDate(0, -2, 0)) // an old month
	_ = st.PutCall(ctx, "org2", Call{ID: "x1", ExtID: "zz", OfficeID: "ventas", Status: CallOK, CostUSD: 100, CreatedAt: now})
	rows, err := svc.CostByDepartment(ctx, "org1", svc.MonthStart(), time.Time{})
	if err != nil {
		t.Fatal(err)
	}
	if len(rows) != 2 || rows[0].OfficeID != "legal" || rows[0].CostUSD != 3 || rows[1].CostUSD != 1 || rows[1].Calls != 3 || rows[1].Answered != 2 {
		t.Fatalf("per department: %+v", rows)
	}
	if rows[1].Agents[0].Name != "Agente de cotizaciones" {
		t.Fatalf("per agent: %+v", rows[1].Agents)
	}
	old, _ := svc.CostByDepartment(ctx, "org1", now.AddDate(0, -3, 0), now.AddDate(0, -1, 0))
	if len(old) != 1 || old[0].CostUSD != 9 {
		t.Fatalf("a past month: %+v", old)
	}
}
