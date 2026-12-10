package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/extagents"
	"aiworkforce/backend/internal/intake"
)

type pgFakeSealer struct{}

func (pgFakeSealer) Seal(_ context.Context, org, purpose string, plain []byte) ([]byte, error) {
	return append([]byte(org+"|"+purpose+"|"), plain...), nil
}

func (pgFakeSealer) Unseal(_ context.Context, org, purpose string, sealed []byte) ([]byte, error) {
	p := org + "|" + purpose + "|"
	if len(sealed) < len(p) || string(sealed[:len(p)]) != p {
		return nil, errors.New("wrong organization")
	}
	return sealed[len(p):], nil
}

type pgFakeTransport struct{ calls int }

func (f *pgFakeTransport) Invoke(context.Context, extagents.Invocation) (string, error) {
	f.calls++
	return "listo", nil
}

// Migrations 1120 and 1121 (external_agents, external_agent_calls): the store round-trips with the secret kept sealed,
// the registry follows the risk rules of intake on a real database, an organization never sees, calls or pays for
// another's agents, the monthly spend adds only answered calls, the migrations run twice and the down migrations drop the
// tables. Needs TEST_DATABASE_URL.
func TestPGExternalAgentsStoreAndService(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &ExtAgentStore{S: env.Store}
	tr := &pgFakeTransport{}
	n := 0
	svc := extagents.New(extagents.Config{Store: st, Sealer: pgFakeSealer{}, Transport: tr, URLCheck: func(string) error { return nil },
		NewID: func() string { n++; return string(rune('a' + n)) }})

	low, err := svc.Register(ctx, "org-a", "ana", extagents.RegisterInput{OfficeID: "ventas", Name: "Cotizaciones", Platform: "Copilot Studio", OwnerID: "ana",
		OwnerName: "Ana", Purpose: "Prepara cotizaciones desde el catálogo", EndpointType: extagents.EndpointWebhook, EndpointURL: "https://a.example.com/hook",
		AuthKind: extagents.AuthBearer, Secret: "tok-secreto", Data: []string{intake.DataPublic}, CostPerCallUSD: 0.5, MonthlyCapUSD: 10,
		Skills: []extagents.Skill{{ID: "cotiza", Name: "Cotizar", Tags: []string{"ventas"}}}})
	if err != nil {
		t.Fatal(err)
	}
	got, err := st.GetAgent(ctx, "org-a", low.ID)
	if err != nil || got.Name != "Cotizaciones" || got.Status != intake.StatusApproved || !got.Registered || len(got.Skills) != 1 || got.Skills[0].Tags[0] != "ventas" ||
		got.CostPerCallUSD != 0.5 || got.CapMode != extagents.CapApprove || got.SubmittedAt.IsZero() {
		t.Fatalf("round trip: %+v %v", got, err)
	}
	if string(got.Secret) == "tok-secreto" || len(got.Secret) == 0 {
		t.Fatalf("the secret is stored sealed: %q", got.Secret)
	}
	// risk routing on the real store
	med, err := svc.Register(ctx, "org-a", "ana", extagents.RegisterInput{OfficeID: "ventas", Name: "Con efecto", Platform: "Agentforce", OwnerID: "ana",
		Purpose: "Envía los correos de seguimiento", EndpointType: extagents.EndpointMCP, EndpointURL: "https://b.example.com/mcp", Tool: "enviar",
		Data: []string{intake.DataPersonalCustomers}, Actions: []string{intake.ActionSend}})
	if err != nil || med.Status != intake.StatusReview || med.Level != intake.RiskHigh {
		t.Fatalf("personal data + send is high and waits: %+v %v", med, err)
	}
	if _, err := svc.Decide(ctx, "org-a", med.ID, "ana", true, "", false); !errors.Is(err, extagents.ErrSelfApproval) {
		t.Fatalf("self approval: %v", err)
	}

	// tenant isolation: the other organization sees nothing and cannot call, decide or pause
	if _, err := st.GetAgent(ctx, "org-b", low.ID); !errors.Is(err, extagents.ErrNotFound) {
		t.Fatalf("org-b read org-a's agent: %v", err)
	}
	if l, _ := st.ListAgents(ctx, "org-b"); len(l) != 0 {
		t.Fatalf("org-b lists agents: %+v", l)
	}
	if _, err := svc.Call(ctx, "org-b", extagents.Request{ExtID: low.ID, Input: "x", Caller: "eve", CallerKind: "person"}); !errors.Is(err, extagents.ErrNotFound) {
		t.Fatalf("org-b called org-a's agent: %v", err)
	}
	if _, err := svc.SetPaused(ctx, "org-b", low.ID, "eve", true); !errors.Is(err, extagents.ErrNotFound) {
		t.Fatalf("org-b paused org-a's agent: %v", err)
	}
	if _, err := svc.Decide(ctx, "org-b", med.ID, "eve", true, "", false); !errors.Is(err, extagents.ErrNotFound) {
		t.Fatalf("org-b decided org-a's ficha: %v", err)
	}

	// governed calls: charged only when answered; the effect waits; the kill switch denies
	r, err := svc.Call(ctx, "org-a", extagents.Request{ExtID: low.ID, Input: "cotiza 3 mesas", Caller: "luis", CallerKind: "person", CallerOffice: "ventas"})
	if err != nil || r.Status != extagents.CallOK || r.CostUSD != 0.5 || tr.calls != 1 {
		t.Fatalf("call: %+v %v", r, err)
	}
	if _, err := svc.Decide(ctx, "org-a", med.ID, "carla", true, "", false); err != nil {
		t.Fatal(err)
	}
	pend, err := svc.Call(ctx, "org-a", extagents.Request{ExtID: med.ID, Input: "escribe a Acme", Caller: "luis", CallerKind: "person"})
	if err != nil || pend.Status != extagents.CallPending || tr.calls != 1 {
		t.Fatalf("pending: %+v %v", pend, err)
	}
	if l, _ := st.ListPending(ctx, "org-a"); len(l) != 1 || l[0].Payload != "escribe a Acme" {
		t.Fatalf("pending list keeps the payload: %+v", l)
	}
	if l, _ := st.ListPending(ctx, "org-b"); len(l) != 0 {
		t.Fatalf("org-b sees pending calls: %+v", l)
	}
	if _, err := svc.GetCall(ctx, "org-b", pend.CallID); !errors.Is(err, extagents.ErrNotFound) {
		t.Fatalf("org-b reads org-a's call: %v", err)
	}
	if _, err := svc.DecideCall(ctx, "org-b", pend.CallID, "eve", true, "", false); !errors.Is(err, extagents.ErrNotFound) {
		t.Fatalf("org-b approved org-a's call: %v", err)
	}
	done, err := svc.DecideCall(ctx, "org-a", pend.CallID, "carla", true, "", false)
	if err != nil || done.Status != extagents.CallOK || tr.calls != 2 {
		t.Fatalf("approved call: %+v %v", done, err)
	}
	if c, _ := st.GetCall(ctx, "org-a", pend.CallID); c.Payload != "" || c.DecidedBy != "carla" || c.FinishedAt.IsZero() {
		t.Fatalf("the payload is dropped once decided: %+v", c)
	}
	if sp, _ := svc.Spend(ctx, "org-a", "", "ventas"); sp != 0.5 {
		t.Fatalf("spend of the department: %v", sp)
	}
	if sp, _ := st.Spend(ctx, "org-a", low.ID, "", time.Now().Add(time.Hour)); sp != 0 {
		t.Fatalf("spend since the future: %v", sp)
	}
	if sp, _ := st.Spend(ctx, "org-b", "", "ventas", time.Now().Add(-time.Hour)); sp != 0 {
		t.Fatalf("org-b pays for org-a's calls: %v", sp)
	}
	if _, err := svc.Kill(ctx, "org-a", low.ID, "carla"); err != nil {
		t.Fatal(err)
	}
	if k, _ := svc.Call(ctx, "org-a", extagents.Request{ExtID: low.ID, Input: "otra", Caller: "luis", CallerKind: "person"}); k.Status != extagents.CallDenied || k.Reasons[0] != extagents.ReasonKilled {
		t.Fatalf("killed: %+v", k)
	}
	if l, _ := svc.Calls(ctx, "org-a", low.ID, 10); len(l) != 2 || l[0].Status != extagents.CallDenied {
		t.Fatalf("calls newest first: %+v", l)
	}
	if l, _ := svc.Calls(ctx, "org-b", "", 10); len(l) != 0 {
		t.Fatalf("org-b lists org-a's calls: %+v", l)
	}

	// the migrations run twice without harm and the down migrations drop the tables
	owner := env.owner(t)
	for _, f := range []string{"migrations/1120_external_agents.sql", "migrations/1121_external_agent_calls.sql"} {
		up, err := migrationsFS.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := owner.Exec(ctx, string(up)); err != nil {
			t.Fatalf("%s twice: %v", f, err)
		}
	}
	for _, f := range []string{"1121_external_agent_calls_down.sql", "1120_external_agents_down.sql"} {
		down, err := os.ReadFile("../../../migrations/down/" + f)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := owner.Exec(ctx, string(down)); err != nil {
			t.Fatalf("%s: %v", f, err)
		}
	}
	var reg *string
	if err := owner.QueryRow(ctx, `SELECT to_regclass('external_agents')::text`).Scan(&reg); err != nil || reg != nil {
		t.Fatalf("the down migration drops the table: %v %v", reg, err)
	}
}
