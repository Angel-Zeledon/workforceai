package governance

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/compliance"
	"aiworkforce/backend/internal/legalhold"
)

// keepRet records the keep list the purger passes and counts what it was asked to remove.
type keepRet struct {
	*memRet
	keeps [][]string
}

func (k *keepRet) PurgeChats(c context.Context, org string, cut time.Time, limit int, keep []string) (int, int, error) {
	k.keeps = append(k.keeps, keep)
	return k.memRet.PurgeChats(c, org, cut, limit, keep)
}

type holdAuditRet struct {
	keepRet
	purgedAudit int
}

func (a *holdAuditRet) CountAudit(context.Context, string, time.Time) (int, error) { return 5, nil }
func (a *holdAuditRet) PurgeAudit(context.Context, string, time.Time, int) (int, error) {
	a.purgedAudit += 5
	return 5, nil
}

func newHolds(exp legalhold.Expander) *legalhold.Service {
	return &legalhold.Service{Store: legalhold.NewMemoryStore(), Expand: exp}
}

var pol = RetentionPolicy{Enabled: true, ChatsDays: 30, FilesDays: 30, AuditDays: 365}

func TestRetentionSkipsEverythingUnderAnOrgHold(t *testing.T) {
	m := &holdAuditRet{keepRet: keepRet{memRet: newMemRet()}}
	m.msgs["A"] = []time.Time{days(100)}
	m.files["A"] = []time.Time{days(400)}
	h := newHolds(nil)
	p := &Purger{Store: m, Holds: h, Now: func() time.Time { return t0 }}
	if _, err := h.Open(context.Background(), "A", "owner", legalhold.OpenInput{Scope: legalhold.ScopeOrg, Reason: "litigio"}); err != nil {
		t.Fatal(err)
	}
	res, err := p.RunNow(context.Background(), "A", pol)
	if err != nil || !res.OnHold || res.Messages != 0 || res.FilesTrashed != 0 || res.AuditEntries != 0 {
		t.Fatalf("res = %+v %v", res, err)
	}
	if len(m.msgs["A"]) != 1 || len(m.files["A"]) != 1 || m.purgedAudit != 0 {
		t.Fatal("something held was removed")
	}
	// closing the hold lets retention work again
	hs, _ := h.List(context.Background(), "A", true)
	_ = h.CloseHold(context.Background(), "A", hs[0].ID, "owner", "")
	if res, _ := p.RunNow(context.Background(), "A", pol); res.Messages != 1 || res.AuditEntries != 5 || res.OnHold {
		t.Fatalf("after closing: %+v", res)
	}
}

func TestRetentionPassesHeldIDsAndKeepsTheAuditTrail(t *testing.T) {
	m := &holdAuditRet{keepRet: keepRet{memRet: newMemRet()}}
	m.msgs["A"] = []time.Time{days(100)}
	h := newHolds(legalhold.StaticExpander{"ventas": {"agent-v"}})
	_, _ = h.Open(context.Background(), "A", "owner", legalhold.OpenInput{Scope: legalhold.ScopeDepartment, Target: "ventas", Reason: "auditoría"})
	p := &Purger{Store: m, Holds: h, Now: func() time.Time { return t0 }}
	res, err := p.RunNow(context.Background(), "A", pol)
	if err != nil || !res.OnHold || m.purgedAudit != 0 {
		t.Fatalf("res = %+v %v audit=%d (any hold keeps the whole audit trail)", res, err, m.purgedAudit)
	}
	if len(m.keeps) != 1 || !slices.Contains(m.keeps[0], "agent-v") || !slices.Contains(m.keeps[0], "ventas") {
		t.Fatalf("keep = %v", m.keeps)
	}
	// a preview counts with the same exclusions and never deletes
	if _, err := p.Preview(context.Background(), "A", pol); err != nil {
		t.Fatal(err)
	}
}

type brokenHolds struct{ *legalhold.MemoryStore }

func (brokenHolds) List(context.Context, string, bool) ([]legalhold.Hold, error) {
	return nil, errors.New("down")
}

func TestRetentionRemovesNothingWhenHoldsAreUnreadable(t *testing.T) {
	m := newMemRet()
	m.msgs["A"] = []time.Time{days(100)}
	p := &Purger{Store: m, Holds: &legalhold.Service{Store: &brokenHolds{MemoryStore: legalhold.NewMemoryStore()}}, Now: func() time.Time { return t0 }}
	if _, err := p.RunNow(context.Background(), "A", pol); err == nil || len(m.msgs["A"]) != 1 {
		t.Fatalf("err = %v, left %d", err, len(m.msgs["A"]))
	}
}

// ---- HTTP ----

type fakeDelegates struct{ ids []string }

func (f *fakeDelegates) Delegates(context.Context, string) ([]string, error) { return f.ids, nil }
func (f *fakeDelegates) SetDelegates(_ context.Context, _ string, ids []string, _ string) error {
	f.ids = ids
	return nil
}

type fakeSrc struct{}

func (fakeSrc) Count(context.Context, string, compliance.Filter) (map[string]int, error) {
	return map[string]int{compliance.KindAudit: 1}, nil
}
func (fakeSrc) Rows(_ context.Context, _ string, _ compliance.Filter, _ string, _ int) (compliance.Table, error) {
	return compliance.Table{Columns: []string{"fecha"}, Rows: [][]string{{"x"}}}, nil
}

type legalEnv struct {
	srv     *httptest.Server
	audited []string
	details map[string]map[string]any
	allowed bool
}

func newLegalEnv(t *testing.T) *legalEnv {
	e := &legalEnv{details: map[string]map[string]any{}, allowed: true}
	gate := func(ok *bool) func(http.Handler) http.Handler {
		return func(next http.Handler) http.Handler {
			return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if ok != nil && !*ok {
					http.Error(w, "no", 403)
					return
				}
				next.ServeHTTP(w, r)
			})
		}
	}
	h := &Handler{
		Holds:      newHolds(nil),
		Compliance: &compliance.Service{Source: fakeSrc{}},
		Delegates:  &fakeDelegates{},
		Env: Env{
			Org: func(*http.Request) string { return "o" }, Actor: func(*http.Request) string { return "owner-1" },
			Decode: func(w http.ResponseWriter, r *http.Request, dst any) error {
				if err := json.NewDecoder(r.Body).Decode(dst); err != nil {
					http.Error(w, "bad", 400)
					return err
				}
				return nil
			},
			Fail: func(w http.ResponseWriter, err error) { http.Error(w, err.Error(), 500) },
			Audit: func(_ context.Context, _, _, action, _, _ string, d map[string]any) {
				e.audited = append(e.audited, action)
				e.details[action] = d
			},
			Admin: gate(nil), Owner: gate(nil), Metrics: gate(nil), AuditRead: gate(nil),
			Compliance: gate(&e.allowed),
		},
	}
	r := chi.NewRouter()
	h.Mount(r)
	e.srv = httptest.NewServer(r)
	t.Cleanup(e.srv.Close)
	return e
}

func (e *legalEnv) do(t *testing.T, method, path, body string) (int, string) {
	req, _ := http.NewRequest(method, e.srv.URL+"/governance"+path, strings.NewReader(body))
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var sb strings.Builder
	buf := make([]byte, 4096)
	for {
		n, err := resp.Body.Read(buf)
		sb.Write(buf[:n])
		if err != nil {
			break
		}
	}
	return resp.StatusCode, sb.String()
}

func TestLegalHoldLifecycleIsAudited(t *testing.T) {
	e := newLegalEnv(t)
	if c, _ := e.do(t, "POST", "/legal-holds", `{"scope":"person","target":"bea"}`); c != 400 {
		t.Fatalf("a hold with no reason: %d", c)
	}
	c, b := e.do(t, "POST", "/legal-holds", `{"scope":"person","target":"bea","reason":"investigación","date":"2026-11-30"}`)
	if c != 201 {
		t.Fatalf("open = %d %s", c, b)
	}
	var h legalhold.Hold
	_ = json.Unmarshal([]byte(b), &h)
	if h.Date.Format("2006-01-02") != "2026-11-30" || h.OpenedBy != "owner-1" {
		t.Fatalf("hold = %+v", h)
	}
	if c, _ := e.do(t, "POST", "/legal-holds/nope/close", `{}`); c != 500 && c != 404 {
		t.Fatalf("closing an unknown hold: %d", c)
	}
	if c, _ := e.do(t, "POST", "/legal-holds/"+h.ID+"/close", `{"note":"cerrado"}`); c != 200 {
		t.Fatalf("close = %d", c)
	}
	if !slices.Equal(e.audited, []string{"legal_hold.opened", "legal_hold.closed"}) {
		t.Fatalf("audit = %v", e.audited)
	}
}

func TestComplianceExportIsGuardedAndAudited(t *testing.T) {
	e := newLegalEnv(t)
	e.allowed = false
	if c, _ := e.do(t, "POST", "/compliance/export", `{}`); c != 403 {
		t.Fatalf("an admin without the permission got %d", c)
	}
	if len(e.audited) != 0 {
		t.Fatal("a refused export left an audit entry of an export")
	}
	e.allowed = true
	c, b := e.do(t, "POST", "/compliance/export", `{"person":"bea","from":"2026-01-01","to":"2026-02-01","kinds":["audit"]}`)
	if c != 200 || !strings.HasPrefix(b, "PK") {
		t.Fatalf("export = %d (a ZIP was expected)", c)
	}
	d := e.details["compliance.exported"]
	if d == nil || d["counts"] == nil || d["query"] == nil {
		t.Fatalf("audit of the export = %v (who/what/when must be recorded)", e.audited)
	}
	if c, _ := e.do(t, "POST", "/compliance/search", `{"from":"01/01/2026"}`); c != 500 && c != 400 {
		t.Fatalf("bad date = %d", c)
	}
	if c, _ := e.do(t, "PUT", "/compliance/delegates", `{"user_ids":["ana"," ana ","luis"]}`); c != 200 {
		t.Fatalf("delegates = %d", c)
	}
	if got := e.details["compliance.delegates_set"]["user_ids"]; len(got.([]string)) != 2 {
		t.Fatalf("delegates audited = %v", got)
	}
}
