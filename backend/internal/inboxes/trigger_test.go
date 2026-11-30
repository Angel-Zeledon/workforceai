package inboxes_test

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/inboxes"
	"aiworkforce/backend/internal/objstore"
)

type fakeRequests struct {
	mu   sync.Mutex
	got  []inboxes.TriggeredRequest
	orgs []string
	err  error
}

func (f *fakeRequests) SubmitTriggered(_ context.Context, org string, r inboxes.TriggeredRequest) (string, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.err != nil {
		return "", f.err
	}
	f.got = append(f.got, r)
	f.orgs = append(f.orgs, org)
	return "req_" + string(rune('a'+len(f.got))), nil
}

func (f *fakeRequests) n() int { f.mu.Lock(); defer f.mu.Unlock(); return len(f.got) }

type fakeTeam map[string]bool // "agent|office" -> works

func (f fakeTeam) AgentWorksFor(_ context.Context, _, agent, office string) (bool, error) {
	return f[agent+"|"+office], nil
}

type trigEnv struct {
	*env
	reqs *fakeRequests
	now  time.Time
	mu   sync.Mutex
}

func (t *trigEnv) clock() time.Time { t.mu.Lock(); defer t.mu.Unlock(); return t.now }
func (t *trigEnv) advance(d time.Duration) {
	t.mu.Lock()
	t.now = t.now.Add(d)
	t.mu.Unlock()
}

func newTrigEnv(t *testing.T) *trigEnv {
	t.Helper()
	te := &trigEnv{reqs: &fakeRequests{}, now: time.Date(2026, 11, 30, 10, 0, 0, 0, time.UTC)}
	e := &env{ctx: application.WithOrg(context.Background(), "o1"), store: inboxes.NewMemStore(), cust: fakeCustomers{}}
	e.drive = drive.New(drive.Config{Store: drive.NewMemStore(), Objects: objstore.NewMemory(), OrgID: "o1"})
	e.svc = inboxes.New(inboxes.Config{Store: e.store, Drive: e.drive, OrgID: "o1", Now: te.clock,
		Gate: func(context.Context, string) error { return e.gate },
		Audit: func(_ context.Context, org, actor, action, id string, d map[string]any) {
			e.mu.Lock()
			e.audits = append(e.audits, auditRec{org, actor, action, id, d})
			e.mu.Unlock()
		}})
	e.svc.SetRequests(te.reqs, fakeTeam{"sales|off1": true})
	te.env = e
	return te
}

func (te *trigEnv) actions(action string) []auditRec {
	te.mu.Lock()
	defer te.mu.Unlock()
	te.env.mu.Lock()
	defer te.env.mu.Unlock()
	var out []auditRec
	for _, a := range te.audits {
		if a.action == action {
			out = append(out, a)
		}
	}
	return out
}

func trigger(max int) *inboxes.TriggerInput {
	return &inboxes.TriggerInput{Enabled: true, Instruction: "Clasifica este lead y prepara una respuesta", OfficeID: "off1", MaxPerHour: max}
}

func TestTriggerOffByDefaultStartsNothing(t *testing.T) {
	te := newTrigEnv(t)
	c := te.create(t, inboxes.Input{Name: "Leads"})
	if c.Trigger.Enabled || c.Trigger.MaxPerHour != inboxes.DefaultTriggerHour {
		t.Fatalf("default trigger: %+v", c.Trigger)
	}
	if _, err := te.push(t, c, "application/json", `{"a":1}`); err != nil {
		t.Fatal(err)
	}
	if te.reqs.n() != 0 || len(te.actions("inbox.triggered")) != 0 {
		t.Fatal("a push to an inbox without trigger must not start work")
	}
}

func TestTriggerStartsRequestWithInstructionPathAndRequester(t *testing.T) {
	te := newTrigEnv(t)
	in := inboxes.Input{Name: "Leads", Trigger: trigger(0)}
	in.Trigger.AgentID = "sales"
	c := te.create(t, in)
	res, err := te.push(t, c, "application/json", `{"lead":"ana@acme.com"}`)
	if err != nil {
		t.Fatal(err)
	}
	if te.reqs.n() != 1 || res.RequestID == "" {
		t.Fatalf("requests=%d result=%+v", te.reqs.n(), res)
	}
	r := te.reqs.got[0]
	if r.Requester != "u_admin" || r.OfficeID != "off1" || r.AgentID != "sales" || te.reqs.orgs[0] != "o1" {
		t.Fatalf("request: %+v", r)
	}
	if !strings.Contains(r.Text, "Clasifica este lead") || !strings.Contains(r.Text, res.Files[0].Path) {
		t.Fatalf("text must carry the instruction and the stored path: %q", r.Text)
	}
	if strings.Contains(r.Text, "ana@acme.com") {
		t.Fatalf("the payload content must never be copied into the request text: %q", r.Text)
	}
	if a := te.actions("inbox.triggered"); len(a) != 1 || a[0].d["request_id"] != res.RequestID {
		t.Fatalf("audit: %+v", a)
	}
}

func TestTriggerDedupesSamePayloadFor10Minutes(t *testing.T) {
	te := newTrigEnv(t)
	c := te.create(t, inboxes.Input{Name: "Leads", Trigger: trigger(0)})
	for i := 0; i < 2; i++ {
		if _, err := te.push(t, c, "application/json", `{"lead":"same"}`); err != nil {
			t.Fatal(err)
		}
	}
	if te.reqs.n() != 1 {
		t.Fatalf("same payload twice: %d requests", te.reqs.n())
	}
	sk := te.actions("inbox.trigger_skipped")
	if len(sk) != 1 || sk[0].d["reason"] != inboxes.SkipDuplicate {
		t.Fatalf("skipped audit: %+v", sk)
	}
	te.advance(11 * time.Minute)
	if _, err := te.push(t, c, "application/json", `{"lead":"same"}`); err != nil {
		t.Fatal(err)
	}
	if te.reqs.n() != 2 {
		t.Fatalf("after the window the same payload triggers again: %d", te.reqs.n())
	}
}

func TestTriggerRateLimitPerHour(t *testing.T) {
	te := newTrigEnv(t)
	c := te.create(t, inboxes.Input{Name: "Leads", Trigger: trigger(2)})
	for _, body := range []string{`{"n":1}`, `{"n":2}`, `{"n":3}`} {
		if _, err := te.push(t, c, "application/json", body); err != nil {
			t.Fatal(err)
		}
	}
	if te.reqs.n() != 2 {
		t.Fatalf("limit 2 per hour: %d requests", te.reqs.n())
	}
	sk := te.actions("inbox.trigger_skipped")
	if len(sk) != 1 || sk[0].d["reason"] != inboxes.SkipRateLimited {
		t.Fatalf("skipped audit: %+v", sk)
	}
	// The file of the skipped push is stored all the same.
	if ps, _ := te.svc.Pushes(te.ctx, c.ID, 10); len(ps) != 3 {
		t.Fatalf("pushes stored: %d", len(ps))
	}
	te.advance(61 * time.Minute)
	if _, err := te.push(t, c, "application/json", `{"n":4}`); err != nil {
		t.Fatal(err)
	}
	if te.reqs.n() != 3 {
		t.Fatalf("an hour later the inbox triggers again: %d", te.reqs.n())
	}
}

func TestTriggerCapCannotBeRaised(t *testing.T) {
	te := newTrigEnv(t)
	_, err := te.svc.Create(te.ctx, "u_admin", inboxes.Input{Name: "x", Trigger: trigger(inboxes.MaxTriggerHour + 1)})
	if !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("above the ceiling: %v", err)
	}
}

func TestTriggerRefusedSubmitIsAuditedAndPushStillStored(t *testing.T) {
	te := newTrigEnv(t)
	te.reqs.err = errors.New("budget exceeded")
	c := te.create(t, inboxes.Input{Name: "Leads", Trigger: trigger(0)})
	res, err := te.push(t, c, "application/json", `{"a":1}`)
	if err != nil || len(res.Files) != 1 || res.RequestID != "" {
		t.Fatalf("the push must succeed even when the work is refused: %+v %v", res, err)
	}
	sk := te.actions("inbox.trigger_skipped")
	if len(sk) != 1 || sk[0].d["reason"] != inboxes.SkipSubmit {
		t.Fatalf("audit: %+v", sk)
	}
	if strings.Contains(sk[0].d["detail"].(string), "budget exceeded") {
		t.Fatalf("an unexpected error text must not reach the audit detail: %v", sk[0].d)
	}
	// A refused request does not count against the rate limit.
	te.reqs.err = nil
	if _, err := te.push(t, c, "application/json", `{"a":1}`); err != nil || te.reqs.n() != 1 {
		t.Fatalf("retry: %v %d", err, te.reqs.n())
	}
}

func TestTriggerKillSwitchRefusesPushAndStartsNothing(t *testing.T) {
	te := newTrigEnv(t)
	c := te.create(t, inboxes.Input{Name: "Leads", Trigger: trigger(0)})
	te.gate = inboxes.ErrKillSwitch
	if _, err := te.push(t, c, "application/json", `{"a":1}`); !errors.Is(err, inboxes.ErrKillSwitch) {
		t.Fatalf("kill switch: %v", err)
	}
	if te.reqs.n() != 0 {
		t.Fatal("kill switch: work started")
	}
}

func TestTriggerValidation(t *testing.T) {
	te := newTrigEnv(t)
	bad := []*inboxes.TriggerInput{
		{Enabled: true, Instruction: "   ", OfficeID: "off1"},
		{Enabled: true, Instruction: strings.Repeat("x", inboxes.MaxInstruction+1), OfficeID: "off1"},
		{Enabled: true, Instruction: "ok", OfficeID: "off1", AgentID: "sales-of-other-office"},
		{Enabled: true, Instruction: "ok", OfficeID: "off2", AgentID: "sales"}, // sales does not work for off2
	}
	for i, tr := range bad {
		if _, err := te.svc.Create(te.ctx, "u_admin", inboxes.Input{Name: "x", Trigger: tr}); !errors.Is(err, domain.ErrInvalid) {
			t.Fatalf("case %d: %v", i, err)
		}
	}
	// An off trigger keeps its text and needs nothing else.
	c := te.create(t, inboxes.Input{Name: "ok", Trigger: &inboxes.TriggerInput{Instruction: "later"}})
	if c.Trigger.Enabled || c.Trigger.Instruction != "later" {
		t.Fatalf("%+v", c.Trigger)
	}
}

func TestTriggerUpdateKeepsOrChangesIt(t *testing.T) {
	te := newTrigEnv(t)
	c := te.create(t, inboxes.Input{Name: "Leads", Trigger: trigger(5)})
	v, err := te.svc.Update(te.ctx, "u_other", c.ID, inboxes.Input{Name: "Leads 2"})
	if err != nil || !v.Trigger.Enabled || v.Trigger.RequestedBy != "u_admin" || v.Trigger.MaxPerHour != 5 {
		t.Fatalf("update without trigger keeps it: %+v %v", v.Trigger, err)
	}
	v, err = te.svc.Update(te.ctx, "u_other", c.ID, inboxes.Input{Name: "Leads 2", Trigger: trigger(3)})
	if err != nil || v.Trigger.RequestedBy != "u_other" || v.Trigger.MaxPerHour != 3 {
		t.Fatalf("the person who saves the trigger becomes the requester: %+v %v", v.Trigger, err)
	}
	g, _ := te.svc.Get(te.ctx, c.ID)
	if g.Trigger.RequestedBy != "u_other" {
		t.Fatalf("stored: %+v", g.Trigger)
	}
	v, _ = te.svc.Update(te.ctx, "u_other", c.ID, inboxes.Input{Name: "Leads 2", Trigger: &inboxes.TriggerInput{Enabled: false, Instruction: "x"}})
	if v.Trigger.Enabled {
		t.Fatal("trigger must switch off")
	}
}
