package extagents

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/intake"
)

type fakeSealer struct{}

func (fakeSealer) Seal(_ context.Context, org, purpose string, plain []byte) ([]byte, error) {
	return append([]byte(org+"|"+purpose+"|"), plain...), nil
}

func (fakeSealer) Unseal(_ context.Context, org, purpose string, sealed []byte) ([]byte, error) {
	p := org + "|" + purpose + "|"
	if !strings.HasPrefix(string(sealed), p) {
		return nil, errors.New("wrong org or purpose")
	}
	return sealed[len(p):], nil
}

type fakeTransport struct {
	mu    sync.Mutex
	calls []Invocation
	out   string
	err   error
}

func (f *fakeTransport) Invoke(_ context.Context, in Invocation) (string, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.calls = append(f.calls, in)
	return f.out, f.err
}

type auditRec struct {
	mu   sync.Mutex
	rows []string
	det  map[string]map[string]any
}

func (a *auditRec) write(_ context.Context, _, actor, action, id string, d map[string]any) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.rows = append(a.rows, action)
	if a.det == nil {
		a.det = map[string]map[string]any{}
	}
	a.det[action] = d
}

func (a *auditRec) has(action string) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	for _, r := range a.rows {
		if r == action {
			return true
		}
	}
	return false
}

func allowAll(string) error { return nil }

func setup(t *testing.T) (*Service, *fakeTransport, *auditRec, *MemStore) {
	t.Helper()
	st := NewMemStore()
	tr := &fakeTransport{out: "respuesta del agente externo"}
	au := &auditRec{}
	n := 0
	svc := New(Config{Store: st, Sealer: fakeSealer{}, Transport: tr, URLCheck: allowAll, Audit: au.write,
		NewID: func() string { n++; return string(rune('a'+n/26)) + string(rune('a'+n%26)) }})
	return svc, tr, au, st
}

func in(mod func(*RegisterInput)) RegisterInput {
	r := RegisterInput{OfficeID: "ventas", Name: "Agente de cotizaciones", Platform: "Copilot Studio", OwnerID: "ana", OwnerName: "Ana",
		Purpose: "Prepara cotizaciones a partir del catálogo de productos", EndpointType: EndpointWebhook, EndpointURL: "https://agentes.example.com/hook",
		Data: []string{intake.DataPublic}}
	if mod != nil {
		mod(&r)
	}
	return r
}

func TestRegisterLowRiskIsARegistration(t *testing.T) {
	svc, _, au, _ := setup(t)
	a, err := svc.Register(context.Background(), "org1", "ana", in(nil))
	if err != nil {
		t.Fatal(err)
	}
	if a.Status != intake.StatusApproved || !a.Registered || a.Level != intake.RiskLow || a.Route != intake.RouteLeader || !a.Working() {
		t.Fatalf("low risk is a registration that works at once: %+v", a)
	}
	if !au.has("external_agent.registered") {
		t.Fatalf("audit: %v", au.rows)
	}
	// the leader looks at it: «visto»
	seen, err := svc.Decide(context.Background(), "org1", a.ID, "leader", true, "", false)
	if err != nil || seen.Registered || !au.has("external_agent.seen") {
		t.Fatalf("seen: %+v %v", seen, err)
	}
}

func TestRegisterRiskRoutesLikeIntake(t *testing.T) {
	svc, _, au, _ := setup(t)
	ctx := context.Background()
	med, err := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.Actions = []string{intake.ActionChangeRecords} }))
	if err != nil {
		t.Fatal(err)
	}
	if med.Level != intake.RiskMedium || med.Route != intake.RouteDirection || med.Status != intake.StatusReview || med.Working() {
		t.Fatalf("medium waits for the direction: %+v", med)
	}
	high, _ := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) {
		r.Actions = []string{intake.ActionPay}
		r.Data = []string{intake.DataFinancial}
	}))
	if high.Level != intake.RiskHigh || high.Status != intake.StatusReview {
		t.Fatalf("pay is high: %+v", high)
	}
	// the person who registered it cannot approve it when somebody else could
	if _, err := svc.Decide(ctx, "org1", med.ID, "ana", true, "", false); !errors.Is(err, ErrSelfApproval) {
		t.Fatalf("self approval: %v", err)
	}
	// somebody else approves
	ok, err := svc.Decide(ctx, "org1", med.ID, "carla", true, "", false)
	if err != nil || ok.Status != intake.StatusApproved || !ok.Working() || ok.DecidedBy != "carla" || !au.has("external_agent.approved") {
		t.Fatalf("approve: %+v %v", ok, err)
	}
	// sole approver: needs a reason
	if _, err := svc.Decide(ctx, "org1", high.ID, "ana", true, "", true); !errors.Is(err, ErrInvalid) {
		t.Fatalf("the sole approver must say why: %v", err)
	}
	s, err := svc.Decide(ctx, "org1", high.ID, "ana", true, "no hay nadie más con Cumplimiento", true)
	if err != nil || !s.SelfApproved || !au.has("external_agent.self_approved_no_other") {
		t.Fatalf("sole: %+v %v", s, err)
	}
	// send back needs a note
	m2, _ := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.Actions = []string{intake.ActionSend} }))
	if _, err := svc.Decide(ctx, "org1", m2.ID, "carla", false, "", false); !errors.Is(err, ErrInvalid) {
		t.Fatalf("a return needs a note: %v", err)
	}
	ret, err := svc.Decide(ctx, "org1", m2.ID, "carla", false, "falta el responsable de datos", false)
	if err != nil || ret.Status != intake.StatusReturned || ret.Working() {
		t.Fatalf("return: %+v %v", ret, err)
	}
}

func TestUpdateReevaluatesTheFicha(t *testing.T) {
	svc, _, au, _ := setup(t)
	ctx := context.Background()
	a, _ := svc.Register(ctx, "org1", "ana", in(nil))
	// only the wording: nothing changes
	name := "Cotizaciones 2"
	b, err := svc.Update(ctx, "org1", a.ID, "ana", UpdateInput{Name: &name})
	if err != nil || b.Status != intake.StatusApproved || b.Name != name {
		t.Fatalf("rename: %+v %v", b, err)
	}
	// now it can send: back to review
	acts := []string{intake.ActionSend}
	c, err := svc.Update(ctx, "org1", a.ID, "ana", UpdateInput{Actions: &acts})
	if err != nil || c.Status != intake.StatusReview || c.Working() || !au.has("external_agent.rereview") {
		t.Fatalf("a new outside action sends it to review: %+v %v", c, err)
	}
	// the endpoint moved: also a new review once approved
	if _, err := svc.Decide(ctx, "org1", a.ID, "carla", true, "", false); err != nil {
		t.Fatal(err)
	}
	u := "https://otro.example.com/hook"
	d, err := svc.Update(ctx, "org1", a.ID, "ana", UpdateInput{EndpointURL: &u})
	if err != nil || d.Status != intake.StatusReview {
		t.Fatalf("a different endpoint is a new review: %+v %v", d, err)
	}
}

func TestRegisterValidation(t *testing.T) {
	svc, _, _, _ := setup(t)
	ctx := context.Background()
	bad := []func(*RegisterInput){
		func(r *RegisterInput) { r.Name = "x" },
		func(r *RegisterInput) { r.Platform = "" },
		func(r *RegisterInput) { r.OwnerID = "" },
		func(r *RegisterInput) { r.Purpose = "corto" },
		func(r *RegisterInput) { r.Data = nil },
		func(r *RegisterInput) { r.EndpointType = "ftp" },
		func(r *RegisterInput) { r.Actions = []string{"teleport"} },
		func(r *RegisterInput) { r.EndpointType = EndpointMCP }, // no tool
		func(r *RegisterInput) { r.AuthKind = AuthBearer },      // no secret
		func(r *RegisterInput) { r.AuthKind, r.Secret, r.AuthHeader = AuthHeader, "s", "Bad Header" },
		func(r *RegisterInput) { r.CostPerCallUSD = -1 },
		func(r *RegisterInput) { r.CapMode = "explode" },
	}
	for i, m := range bad {
		if _, err := svc.Register(ctx, "org1", "ana", in(m)); !errors.Is(err, ErrInvalid) {
			t.Fatalf("case %d should be invalid: %v", i, err)
		}
	}
	// the default policy refuses internal addresses and a secret over plain http
	def := New(Config{Store: NewMemStore(), Sealer: fakeSealer{}, Transport: &fakeTransport{}})
	for _, u := range []string{"http://localhost/x", "https://10.0.0.5/x", "https://metadata.google.internal/x", "ftp://a.example.com"} {
		if _, err := def.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.EndpointURL = u })); !errors.Is(err, ErrInvalid) {
			t.Fatalf("%s must be refused: %v", u, err)
		}
	}
	if _, err := def.Register(ctx, "org1", "ana", in(func(r *RegisterInput) {
		r.EndpointURL, r.AuthKind, r.Secret = "http://agentes.example.com/x", AuthBearer, "tok"
	})); !errors.Is(err, ErrInvalid) {
		t.Fatalf("a secret over http must be refused: %v", err)
	}
}

func TestSecretIsSealedAndNeverInTheJSON(t *testing.T) {
	svc, tr, _, st := setup(t)
	ctx := context.Background()
	a, err := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.AuthKind, r.Secret = AuthBearer, "super-secreto" }))
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(a)
	if strings.Contains(string(raw), "super-secreto") || strings.Contains(string(a.Secret), "super-secreto") && !strings.Contains(string(a.Secret), "extagent:") {
		t.Fatalf("the secret leaked: %s", raw)
	}
	stored, _ := st.GetAgent(ctx, "org1", a.ID)
	if string(stored.Secret) == "super-secreto" || len(stored.Secret) == 0 {
		t.Fatalf("the stored secret must be sealed: %q", stored.Secret)
	}
	if _, err := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "hola", Caller: "ana", CallerKind: "person"}); err != nil {
		t.Fatal(err)
	}
	if len(tr.calls) != 1 || tr.calls[0].Secret != "super-secreto" || tr.calls[0].AuthKind != AuthBearer {
		t.Fatalf("the transport gets the opened secret: %+v", tr.calls)
	}
	// another organization cannot open it
	if _, err := (fakeSealer{}).Unseal(ctx, "org2", "extagent:"+a.ID, stored.Secret); err == nil {
		t.Fatal("another organization opened the secret")
	}
}

func TestCallPath(t *testing.T) {
	svc, tr, au, _ := setup(t)
	ctx := context.Background()
	a, _ := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.CostPerCallUSD = 0.5 }))
	res, err := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "cotiza 10 sillas", Caller: "luis", CallerKind: "person", CallerOffice: "ventas"})
	if err != nil || res.Status != CallOK || res.Output != "respuesta del agente externo" || res.CostUSD != 0.5 {
		t.Fatalf("call: %+v %v", res, err)
	}
	if len(tr.calls) != 1 || tr.calls[0].Input != "cotiza 10 sillas" {
		t.Fatalf("transport: %+v", tr.calls)
	}
	// audit with summaries of input and output
	d := au.det["external_agent.call_ok"]
	if d == nil || d["input"] != "cotiza 10 sillas" || d["output"] != "respuesta del agente externo" || d["caller_kind"] != "person" {
		t.Fatalf("audit details: %+v", d)
	}
	// the cost is on the department's ledger
	if sp, _ := svc.Spend(ctx, "org1", "", "ventas"); sp != 0.5 {
		t.Fatalf("chargeback: %v", sp)
	}
	if sp, _ := svc.Spend(ctx, "org1", "", "legal"); sp != 0 {
		t.Fatalf("another department pays nothing: %v", sp)
	}
	// a failing agent costs nothing and says so
	tr.err = errors.New("boom")
	res, _ = svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "otra", Caller: "luis", CallerKind: "person"})
	if res.Status != CallFailed || res.CostUSD != 0 || len(res.Reasons) != 1 || res.Reasons[0] != ReasonUnreachable {
		t.Fatalf("failure: %+v", res)
	}
	tr.err = ErrBadAnswer
	res, _ = svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "otra", Caller: "luis", CallerKind: "person"})
	if res.Reasons[0] != ReasonBadAnswer {
		t.Fatalf("bad answer: %+v", res)
	}
	// empty input is a mistake, not a denial
	if _, err := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "  ", Caller: "luis"}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("empty input: %v", err)
	}
	if _, err := svc.Call(ctx, "org1", Request{ExtID: "nope", Input: "x"}); !errors.Is(err, ErrNotFound) {
		t.Fatalf("unknown agent: %v", err)
	}
}

func TestPolicyDenyStopsBeforeTheCall(t *testing.T) {
	svc, tr, au, _ := setup(t)
	svc.c.Gate = func(_ context.Context, _ string, r Request, a Agent) string {
		if r.CallerOffice != a.OfficeID {
			return "another department"
		}
		return ""
	}
	ctx := context.Background()
	a, _ := svc.Register(ctx, "org1", "ana", in(nil))
	res, _ := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "x", Caller: "pedro", CallerKind: "person", CallerOffice: "legal"})
	if res.Status != CallDenied || res.Reasons[0] != ReasonRule || len(tr.calls) != 0 || !au.has("external_agent.call_denied") {
		t.Fatalf("the rule of the department denies: %+v calls=%d", res, len(tr.calls))
	}
	res, _ = svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "x", Caller: "luis", CallerKind: "person", CallerOffice: "ventas"})
	if res.Status != CallOK {
		t.Fatalf("same department passes: %+v", res)
	}
	// not approved yet: denied
	m, _ := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.Actions = []string{intake.ActionSend} }))
	res, _ = svc.Call(ctx, "org1", Request{ExtID: m.ID, Input: "x", Caller: "luis", CallerKind: "person", CallerOffice: "ventas"})
	if res.Status != CallDenied || res.Reasons[0] != ReasonNotApproved {
		t.Fatalf("a ficha in review does not work: %+v", res)
	}
}

func TestBudgetModes(t *testing.T) {
	svc, tr, au, _ := setup(t)
	ctx := context.Background()
	mk := func(mode string) Agent {
		a, err := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.CostPerCallUSD, r.MonthlyCapUSD, r.CapMode = 1, 2, mode }))
		if err != nil {
			t.Fatal(err)
		}
		return a
	}
	call := func(a Agent) Result {
		r, err := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "x", Caller: "luis", CallerKind: "person"})
		if err != nil {
			t.Fatal(err)
		}
		return r
	}
	// stop: the third call is denied
	st := mk(CapStop)
	if call(st).Status != CallOK || call(st).Status != CallOK {
		t.Fatal("two calls fit in the cap")
	}
	if r := call(st); r.Status != CallDenied || r.Reasons[0] != ReasonBudgetStop {
		t.Fatalf("stop: %+v", r)
	}
	// warn: keeps working and tells
	w := mk(CapWarn)
	call(w)
	call(w)
	if r := call(w); r.Status != CallOK || !au.has("external_agent.budget_warning") {
		t.Fatalf("warn: %+v", r)
	}
	// approve (the default): the excess waits for a person
	ap := mk("")
	call(ap)
	call(ap)
	n := len(tr.calls)
	r := call(ap)
	if r.Status != CallPending || r.Reasons[0] != ReasonBudgetExcess || len(tr.calls) != n {
		t.Fatalf("approve holds the excess: %+v", r)
	}
	// somebody else approves it and it runs
	done, err := svc.DecideCall(ctx, "org1", r.CallID, "carla", true, "", false)
	if err != nil || done.Status != CallOK || len(tr.calls) != n+1 {
		t.Fatalf("approved excess runs: %+v %v", done, err)
	}
	// the department cap speaks too
	svc.c.Room = func(_ context.Context, _, office string, need float64) Room {
		return Room{Over: office == "ventas", Mode: CapStop}
	}
	free := mk(CapWarn)
	if r := call(free); r.Status != CallDenied || r.Reasons[0] != ReasonBudgetStop {
		t.Fatalf("the cap of the department wins: %+v", r)
	}
}

func TestEffectNeedsApprovalAndTheCallerNeverApprovesIt(t *testing.T) {
	svc, tr, au, _ := setup(t)
	ctx := context.Background()
	a, _ := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.Actions = []string{intake.ActionSend}; r.CostPerCallUSD = 0.25 }))
	if _, err := svc.Decide(ctx, "org1", a.ID, "carla", true, "", false); err != nil {
		t.Fatal(err)
	}
	r, err := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "manda el correo a Acme", Caller: "luis", CallerKind: "person"})
	if err != nil || r.Status != CallPending || r.Reasons[0] != ReasonEffect || len(tr.calls) != 0 || !au.has("external_agent.call_pending") {
		t.Fatalf("an effect outside waits for a person: %+v %v", r, err)
	}
	if p, _ := svc.Pending(ctx, "org1"); len(p) != 1 || p[0].ID != r.CallID {
		t.Fatalf("pending: %+v", p)
	}
	if _, err := svc.DecideCall(ctx, "org1", r.CallID, "luis", true, "", false); !errors.Is(err, ErrSelfApproval) {
		t.Fatalf("the one who asked cannot approve: %v", err)
	}
	// an agent asking for luis: luis cannot approve either
	r2, _ := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "x", Caller: "agent-1", CallerKind: "agent", OnBehalfOf: "marta"})
	if _, err := svc.DecideCall(ctx, "org1", r2.CallID, "marta", true, "", false); !errors.Is(err, ErrSelfApproval) {
		t.Fatalf("the person an agent works for cannot approve: %v", err)
	}
	// rejection never reaches the external agent
	rej, err := svc.DecideCall(ctx, "org1", r2.CallID, "carla", false, "no corresponde enviar eso", false)
	if err != nil || rej.Status != CallRejected || len(tr.calls) != 0 {
		t.Fatalf("reject: %+v %v", rej, err)
	}
	ok, err := svc.DecideCall(ctx, "org1", r.CallID, "carla", true, "", false)
	if err != nil || ok.Status != CallOK || len(tr.calls) != 1 || ok.CostUSD != 0.25 || !au.has("external_agent.call_approved") {
		t.Fatalf("approve runs it: %+v %v", ok, err)
	}
	if _, err := svc.DecideCall(ctx, "org1", r.CallID, "carla", true, "", false); !errors.Is(err, ErrInvalid) {
		t.Fatalf("a call is decided once: %v", err)
	}
	// the rules of the department are checked again on approval
	r3, _ := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "y", Caller: "luis", CallerKind: "person"})
	svc.c.Gate = func(context.Context, string, Request, Agent) string { return "closed" }
	d, _ := svc.DecideCall(ctx, "org1", r3.CallID, "carla", true, "", false)
	if d.Status != CallRejected || d.Reasons[0] != ReasonRule || len(tr.calls) != 1 {
		t.Fatalf("a rule that changed while waiting: %+v", d)
	}
}

func TestKillSwitchAndPause(t *testing.T) {
	svc, tr, au, _ := setup(t)
	ctx := context.Background()
	a, _ := svc.Register(ctx, "org1", "ana", in(nil))
	e, _ := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.Actions = []string{intake.ActionSend}; r.Name = "Con efecto" }))
	svc.Decide(ctx, "org1", e.ID, "carla", true, "", false)
	pend, _ := svc.Call(ctx, "org1", Request{ExtID: e.ID, Input: "x", Caller: "luis", CallerKind: "person"})

	if _, err := svc.SetPaused(ctx, "org1", a.ID, "ana", true); err != nil {
		t.Fatal(err)
	}
	r, _ := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "x", Caller: "luis", CallerKind: "person"})
	if r.Status != CallDenied || r.Reasons[0] != ReasonPaused || len(tr.calls) != 0 {
		t.Fatalf("paused: %+v", r)
	}
	svc.SetPaused(ctx, "org1", a.ID, "ana", false)
	if r, _ = svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "x", Caller: "luis", CallerKind: "person"}); r.Status != CallOK {
		t.Fatalf("resumed: %+v", r)
	}
	// the kill switch
	if _, err := svc.Kill(ctx, "org1", a.ID, "carla"); err != nil {
		t.Fatal(err)
	}
	r, _ = svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "x", Caller: "luis", CallerKind: "person"})
	if r.Status != CallDenied || r.Reasons[0] != ReasonKilled || !au.has("external_agent.killed") {
		t.Fatalf("killed: %+v", r)
	}
	if _, err := svc.SetPaused(ctx, "org1", a.ID, "ana", false); !errors.Is(err, ErrInvalid) {
		t.Fatalf("a stopped agent is not resumed by the pause: %v", err)
	}
	// killing an agent rejects what waited for it
	svc.Kill(ctx, "org1", e.ID, "carla")
	c, _ := svc.GetCall(ctx, "org1", pend.CallID)
	if c.Status != CallRejected || c.Payload != "" {
		t.Fatalf("pending call of a killed agent: %+v", c)
	}
	if _, err := svc.DecideCall(ctx, "org1", pend.CallID, "carla", true, "", false); !errors.Is(err, ErrInvalid) {
		t.Fatalf("already decided: %v", err)
	}
	// revive: back paused, then resumed
	rv, _ := svc.Revive(ctx, "org1", a.ID, "carla")
	if rv.Killed || !rv.Paused || rv.Working() {
		t.Fatalf("revive: %+v", rv)
	}
	svc.SetPaused(ctx, "org1", a.ID, "carla", false)
	if r, _ = svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "x", Caller: "luis", CallerKind: "person"}); r.Status != CallOK {
		t.Fatalf("after revive: %+v", r)
	}
}

func TestApprovalOfAKilledAgentDoesNotRun(t *testing.T) {
	svc, tr, _, _ := setup(t)
	ctx := context.Background()
	a, _ := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.Actions = []string{intake.ActionSend} }))
	svc.Decide(ctx, "org1", a.ID, "carla", true, "", false)
	r, _ := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "x", Caller: "luis", CallerKind: "person"})
	// paused (not killed) while the approval waited
	svc.SetPaused(ctx, "org1", a.ID, "ana", true)
	d, _ := svc.DecideCall(ctx, "org1", r.CallID, "carla", true, "", false)
	if d.Status != CallRejected || d.Reasons[0] != ReasonRevoked || len(tr.calls) != 0 {
		t.Fatalf("an approval never overrides a pause: %+v", d)
	}
}

func TestOrganizationsDoNotMix(t *testing.T) {
	svc, _, _, _ := setup(t)
	ctx := context.Background()
	a, _ := svc.Register(ctx, "org1", "ana", in(nil))
	if _, err := svc.Get(ctx, "org2", a.ID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("org2 sees org1's agent: %v", err)
	}
	if _, err := svc.Call(ctx, "org2", Request{ExtID: a.ID, Input: "x"}); !errors.Is(err, ErrNotFound) {
		t.Fatalf("org2 calls org1's agent: %v", err)
	}
	if l, _ := svc.List(ctx, "org2"); len(l) != 0 {
		t.Fatalf("list: %+v", l)
	}
}

// ---- A2A card and the HTTP transport (httptest, no real network) ----

const cardJSON = `{
 "name": "Asistente de compras", "description": "Responde dudas sobre órdenes de compra y proveedores", "version": "1.2.0",
 "url": "%s/a2a", "provider": {"organization": "Agentforce"},
 "skills": [{"id":"po-status","name":"Estado de orden","description":"Consulta el estado de una orden","tags":["compras","ordenes"]},
            {"id":"","name":"Proveedores"}],
 "securitySchemes": {"k": {"type":"apiKey","in":"header","name":"X-Api-Key"}}
}`

func httpSvc(t *testing.T, h http.Handler) (*Service, *httptest.Server) {
	t.Helper()
	srv := httptest.NewServer(h)
	t.Cleanup(srv.Close)
	tr := &HTTPTransport{URLCheck: allowAll, Client: srv.Client(), Timeout: 5 * time.Second}
	return New(Config{Store: NewMemStore(), Sealer: fakeSealer{}, Transport: tr, URLCheck: allowAll}), srv
}

func TestDiscoverFromAnA2ACard(t *testing.T) {
	var srvURL string
	svc, srv := httpSvc(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != WellKnownCard {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(strings.ReplaceAll(cardJSON, "%s", srvURL)))
	}))
	srvURL = srv.URL
	// a bare site gets the well-known path
	d, err := svc.Discover(context.Background(), srv.URL)
	if err != nil {
		t.Fatal(err)
	}
	if d.Name != "Asistente de compras" || d.Platform != "Agentforce" || d.EndpointURL != srv.URL+"/a2a" || d.CardURL != srv.URL+WellKnownCard {
		t.Fatalf("draft: %+v", d)
	}
	if len(d.Skills) != 2 || d.Skills[0].ID != "po-status" || d.Skills[0].Tags[1] != "ordenes" || d.Skills[1].ID != "Proveedores" {
		t.Fatalf("skills: %+v", d.Skills)
	}
	if d.AuthKind != AuthHeader || d.AuthHeader != "X-Api-Key" || d.Purpose == "" {
		t.Fatalf("auth suggestion: %+v", d)
	}
	// registering with only the card address fills the endpoint and the skills
	a, err := svc.Register(context.Background(), "org1", "ana", in(func(r *RegisterInput) {
		r.EndpointType, r.EndpointURL, r.CardURL = EndpointA2A, "", srv.URL+WellKnownCard
	}))
	if err != nil || a.EndpointURL != srv.URL+"/a2a" || len(a.Skills) != 2 || a.CardURL == "" {
		t.Fatalf("register from card: %+v %v", a, err)
	}
	// not a card
	if _, err := svc.Discover(context.Background(), srv.URL+"/nada"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("404: %v", err)
	}
}

func TestParseCardRejectsWhatIsNotACard(t *testing.T) {
	for _, b := range []string{`not json`, `{}`, `{"name":"x"}`, `{"url":"https://a.example.com"}`} {
		if _, err := ParseCard([]byte(b)); !errors.Is(err, ErrInvalid) {
			t.Fatalf("%q: %v", b, err)
		}
	}
	// the interface list gives the address when url is missing
	d, err := ParseCard([]byte(`{"name":"X","additionalInterfaces":[{"url":"https://a.example.com/rpc","transport":"JSONRPC"}]}`))
	if err != nil || d.EndpointURL != "https://a.example.com/rpc" {
		t.Fatalf("interfaces: %+v %v", d, err)
	}
}

func TestDefaultGuardRefusesInternalCardAddresses(t *testing.T) {
	svc := New(Config{Store: NewMemStore(), Transport: &HTTPTransport{}})
	for _, u := range []string{"http://127.0.0.1/x", "https://localhost", "https://192.168.1.4/x", "http://169.254.169.254/latest"} {
		if _, err := svc.Discover(context.Background(), u); !errors.Is(err, ErrInvalid) {
			t.Fatalf("%s: %v", u, err)
		}
	}
}

func TestHTTPTransportA2AMCPAndWebhook(t *testing.T) {
	var seen []string
	svc, srv := httpSvc(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body := map[string]any{}
		_ = json.NewDecoder(r.Body).Decode(&body)
		seen = append(seen, r.URL.Path+" "+r.Header.Get("Authorization")+" "+r.Header.Get("X-Api-Key"))
		switch r.URL.Path {
		case "/a2a":
			if body["method"] != "message/send" {
				t.Errorf("a2a method: %v", body["method"])
			}
			_, _ = w.Write([]byte(`{"jsonrpc":"2.0","id":1,"result":{"kind":"task","status":{"state":"completed","message":{"parts":[{"kind":"text","text":"orden 4411 enviada"}]}},"artifacts":[{"parts":[{"kind":"text","text":"detalle"}]}]}}`))
		case "/mcp":
			switch body["method"] {
			case "initialize":
				w.Header().Set("Mcp-Session-Id", "s1")
				_, _ = w.Write([]byte(`{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-03-26"}}`))
			case "notifications/initialized":
				w.WriteHeader(http.StatusAccepted)
			case "tools/call":
				if r.Header.Get("Mcp-Session-Id") != "s1" {
					t.Errorf("session header missing")
				}
				w.Header().Set("Content-Type", "text/event-stream")
				_, _ = w.Write([]byte("event: message\ndata: {\"jsonrpc\":\"2.0\",\"id\":2,\"result\":{\"content\":[{\"type\":\"text\",\"text\":\"saldo 1200\"}]}}\n\n"))
			}
		case "/hook":
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write([]byte(`{"output":"hecho"}`))
		case "/plain":
			_, _ = w.Write([]byte("texto plano"))
		case "/err":
			w.WriteHeader(http.StatusInternalServerError)
		}
	}))
	ctx := context.Background()
	mk := func(typ, path, tool string) Agent {
		a, err := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) {
			r.Name, r.EndpointType, r.EndpointURL, r.Tool = "Agente "+path, typ, srv.URL+path, tool
			r.AuthKind, r.Secret = AuthBearer, "tok-123"
		}))
		if err != nil {
			t.Fatal(err)
		}
		return a
	}
	call := func(a Agent) Result {
		r, err := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "hola", Caller: "ana", CallerKind: "person"})
		if err != nil {
			t.Fatal(err)
		}
		return r
	}
	if r := call(mk(EndpointA2A, "/a2a", "")); r.Status != CallOK || r.Output != "orden 4411 enviada\ndetalle" {
		t.Fatalf("a2a: %+v", r)
	}
	if r := call(mk(EndpointMCP, "/mcp", "saldo")); r.Status != CallOK || r.Output != "saldo 1200" {
		t.Fatalf("mcp: %+v", r)
	}
	if r := call(mk(EndpointWebhook, "/hook", "")); r.Status != CallOK || r.Output != "hecho" {
		t.Fatalf("webhook json: %+v", r)
	}
	if r := call(mk(EndpointWebhook, "/plain", "")); r.Status != CallOK || r.Output != "texto plano" {
		t.Fatalf("webhook text: %+v", r)
	}
	if r := call(mk(EndpointWebhook, "/err", "")); r.Status != CallFailed || r.Reasons[0] != ReasonBadAnswer {
		t.Fatalf("500: %+v", r)
	}
	for _, s := range seen {
		if !strings.Contains(s, "Bearer tok-123") {
			t.Fatalf("every request carries the secret: %q", s)
		}
	}
	// an unreachable agent
	srv.Close()
	if r := call(mk(EndpointWebhook, "/hook", "")); r.Status != CallFailed || r.Reasons[0] != ReasonUnreachable {
		t.Fatalf("closed server: %+v", r)
	}
}

func TestStats(t *testing.T) {
	svc, tr, _, _ := setup(t)
	ctx := context.Background()
	a, _ := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.CostPerCallUSD = 2 }))
	svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "x", Caller: "u", CallerKind: "person"})
	tr.err = errors.New("x")
	svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "x", Caller: "u", CallerKind: "person"})
	st, err := svc.StatsOf(ctx, "org1", a.ID)
	if err != nil || st.Calls != 2 || st.OK != 1 || st.Failed != 1 || st.SpendUSD != 2 {
		t.Fatalf("stats: %+v %v", st, err)
	}
}
