package api_test

import (
	"context"
	"encoding/json"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/tenure"
)

// Temporary helpers and copies from the catalog (internal/tenure, api/agent_tenure.go). Time is injected: nothing sleeps.

// withTenure installs the controls and the tenure service on the test server, with the clock the test moves. It is the
// same wiring as cmd/server/tenure.go (graceful pause at the end, only that pause lifted when extending).
func withTenure(d *api.Deps, now func() time.Time) tenureHandles {
	rec := d.Rec
	if rec == nil {
		rec = &application.Recorder{OrgID: d.Cfg.OrgID, Store: d.Store, Log: d.Log}
	}
	if d.Controls == nil {
		d.Controls = controls.New(controls.NewMemStore(),
			func(c context.Context, org, actor, action, entity, id string, det map[string]any) {
				rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: entity, EntityID: id, Details: det})
			},
			func(context.Context, string, string, map[string]any) {})
	}
	ctl, store := d.Controls, d.Store
	d.Tenure = tenure.New(tenure.Config{Store: tenure.NewMemStore(), OrgID: d.Cfg.OrgID, Now: now,
		Pause: func(ctx context.Context, org, id, reason, actor string) error {
			_, err := ctl.PauseAgent(ctx, org, id, controls.DrainGraceful, reason, actor)
			return err
		},
		Resume: func(ctx context.Context, org, id, actor string) error {
			cur, err := ctl.Agent(ctx, org, id)
			if err != nil {
				return err
			}
			if cur.Control == controls.AgentPaused && cur.PausedBy != tenure.PauseMarker {
				return nil
			}
			_, err = ctl.ResumeAgent(ctx, org, id, actor)
			return err
		},
		Busy: func(ctx context.Context, org, id string) []tenure.Work {
			tasks, _ := store.ListTasks(ctx, org, id, "")
			var out []tenure.Work
			for _, t := range tasks {
				if t.Status != domain.TaskDone && t.Status != domain.TaskFailed {
					out = append(out, tenure.Work{ID: t.ID, Title: t.Title})
				}
			}
			return out
		},
		Audit: func(ctx context.Context, org, actor, action, id string, det map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "agent", EntityID: id, Details: det})
		}})
	return tenureHandles{ten: d.Tenure, ctl: ctl}
}

// tenureHandles are the services of a test server, to drive the clock-dependent parts directly.
type tenureHandles struct {
	ten *tenure.Service
	ctl *controls.Service
}

type tenureEnv struct {
	*officeApprovals
	now    time.Time
	viewer string
	h      tenureHandles
}

func newTenureEnv(t *testing.T) *tenureEnv {
	t.Helper()
	te := &tenureEnv{now: time.Date(2026, 12, 7, 9, 0, 0, 0, time.UTC)}
	te.officeApprovals = newOfficeApprovals(t, func(o *opts) {
		o.deps = func(d *api.Deps) { te.h = withTenure(d, func() time.Time { return te.now }) }
	})
	te.viewer = te.e.member(te.owner, "vera-tn@example.com", auth.RoleViewer)
	return te
}

func (te *tenureEnv) office(name string) string {
	te.e.t.Helper()
	for _, o := range te.e.json("GET", api1+"/offices", te.owner.AccessToken, nil, 200)["offices"].([]any) {
		if m := o.(map[string]any); m["name"] == name {
			return m["id"].(string)
		}
	}
	te.e.t.Fatalf("no office %s", name)
	return ""
}

func (te *tenureEnv) at(s string) {
	t, err := time.Parse(time.RFC3339, s)
	if err != nil {
		te.e.t.Fatal(err)
	}
	te.now = t
}

func (te *tenureEnv) sweep() tenure.SweepResult {
	te.e.t.Helper()
	r, err := te.h.ten.Sweep(context.Background(), te.org)
	if err != nil {
		te.e.t.Fatal(err)
	}
	return r
}

// entry is the directory entry of an agent as the token sees it (nil: not visible).
func (te *tenureEnv) entry(token, agent string) map[string]any {
	te.e.t.Helper()
	resp, raw := te.e.do("GET", api1+"/agents/directory", token, nil, nil)
	var out struct {
		Agents []map[string]any `json:"agents"`
	}
	if resp.StatusCode != 200 || json.Unmarshal(raw, &out) != nil {
		te.e.t.Fatalf("GET /agents/directory = %d %s", resp.StatusCode, raw)
	}
	for _, a := range out.Agents {
		if a["id"] == agent {
			return a
		}
	}
	return nil
}

func (te *tenureEnv) stay(token, agent string) map[string]any {
	te.e.t.Helper()
	return te.e.json("GET", api1+"/agents/"+agent+"/temporary", token, nil, 200)
}

func (te *tenureEnv) helperNotices(token string) []map[string]any {
	te.e.t.Helper()
	resp, raw := te.e.do("GET", api1+"/needs-you", token, nil, nil)
	var out struct {
		Items []map[string]any `json:"items"`
	}
	if resp.StatusCode != 200 || json.Unmarshal(raw, &out) != nil {
		te.e.t.Fatalf("GET /needs-you = %d %s", resp.StatusCode, raw)
	}
	var notices []map[string]any
	for _, it := range out.Items {
		if it["kind"] == "helper_ending" {
			notices = append(notices, it)
		}
	}
	return notices
}

func TestTemporaryHelperHireNoticeEndExtend(t *testing.T) {
	te := newTenureEnv(t)
	own, beto, ana, carla := te.owner.AccessToken, te.beto, te.ana, te.carla
	legal := te.office("Legal")
	before := len(te.e.agentIDs(own))

	// Hiring "por X días" or "hasta la fecha": a bad ask refuses before anything is created.
	for name, body := range map[string]map[string]any{
		"too long":      {"template_id": "data_analyst", "office_id": legal, "temporary_days": 500},
		"both":          {"template_id": "data_analyst", "office_id": legal, "temporary_days": 3, "temporary_until": "2026-12-20"},
		"past":          {"template_id": "data_analyst", "office_id": legal, "temporary_until": "2026-12-01"},
		"unreadable":    {"template_id": "data_analyst", "office_id": legal, "temporary_until": "31 de diciembre"},
		"negative days": {"template_id": "data_analyst", "office_id": legal, "temporary_days": -2},
	} {
		if s := te.e.status("POST", api1+"/agents/from-template", beto, body); s != 400 {
			t.Fatalf("%s = %d, want 400", name, s)
		}
		if n := len(te.e.agentIDs(own)); n != before {
			t.Fatalf("%s left an agent behind (%d -> %d)", name, before, n)
		}
	}
	res := te.e.json("POST", api1+"/agents/from-template", beto, map[string]any{"template_id": "data_analyst", "office_id": legal, "temporary_until": "2026-12-31"}, 201)
	id := res["agent"].(map[string]any)["id"].(string)

	// The end date is on its card for everybody who sees it; only who may manage it sees what it had in hand.
	for who, tok := range map[string]string{"owner": own, "leader": ana, "viewer": te.viewer} {
		e := te.entry(tok, id)
		tmp, _ := e["temporary"].(map[string]any)
		if tmp == nil || tmp["ends_on"] != "2026-12-31" || tmp["status"] != "active" {
			t.Fatalf("%s: the card does not show the end date: %+v", who, e)
		}
	}
	if te.entry(ana, id)["temporary"].(map[string]any)["can_manage"] != true || te.entry(te.viewer, id)["temporary"].(map[string]any)["can_manage"] != false {
		t.Fatal("can_manage must follow who may extend it")
	}
	if te.entry(own, "legal")["temporary"] != nil {
		t.Fatal("a permanent agent has no end date")
	}
	if s := te.e.status("GET", api1+"/agents/legal/temporary", own, nil); s != 404 {
		t.Fatalf("stay of a permanent agent = %d", s)
	}

	// Who may change it: the leader of its department yes; a viewer no; a private department's agent is not even there.
	if s := te.e.status("PUT", api1+"/agents/"+id+"/temporary", te.viewer, map[string]any{"days": 5}); s != 403 {
		t.Fatalf("a viewer changing it = %d", s)
	}
	if s := te.e.status("PUT", api1+"/agents/hr/temporary", ana, map[string]any{"days": 5}); s != 404 {
		t.Fatalf("a leader changing the helper of a private department she is not in = %d", s)
	}
	if s := te.e.status("GET", api1+"/agents/hr/temporary", ana, nil); s != 404 {
		t.Fatalf("reading it = %d", s)
	}
	if s := te.e.status("PUT", api1+"/agents/ghost/temporary", own, map[string]any{"days": 5}); s != 404 {
		t.Fatalf("an agent that does not exist = %d", s)
	}
	if s := te.e.status("PUT", api1+"/agents/"+id+"/temporary", ana, map[string]any{"days": 5, "until": "2026-12-30"}); s != 400 {
		t.Fatalf("days and date together = %d", s)
	}
	// A permanent agent can be made temporary by whoever manages it (carla leads the private one).
	if st := te.e.json("PUT", api1+"/agents/hr/temporary", carla, map[string]any{"days": 14}, 200); st["ends_on"] != "2026-12-20" {
		t.Fatalf("made temporary = %+v", st)
	}
	if e := te.entry(ana, "hr"); e != nil {
		t.Fatalf("the private department's agent is visible to a stranger: %+v", e)
	}

	// Far from the end nobody is bothered; three days before, the leader and the direction get one notice.
	if r := te.sweep(); r.Notified != 0 || len(te.helperNotices(ana)) != 0 {
		t.Fatalf("early: %+v / %+v", r, te.helperNotices(ana))
	}
	te.at("2026-12-28T08:00:00Z")
	if r := te.sweep(); r.Notified != 1 || r.Ended != 1 { // the helper of Legal is told; hr (until 12-20) is over
		t.Fatalf("sweep three days before = %+v", r)
	}
	for who, tok := range map[string]string{"leader": ana, "admin": beto, "owner": own} {
		var mine map[string]any
		for _, n := range te.helperNotices(tok) {
			if n["agent_id"] == id {
				mine = n
			}
		}
		if mine == nil || !contains(mine["detail"].(string), "31 de diciembre") || mine["urgency"] != "normal" {
			t.Fatalf("%s is not told: %+v", who, te.helperNotices(tok))
		}
	}
	if n := te.helperNotices(ana); len(n) != 1 { // the leader of Legal is told about hers only
		t.Fatalf("leader notices = %+v", n)
	}
	if n := te.helperNotices(te.viewer); len(n) != 0 {
		t.Fatalf("a viewer is not told: %+v", n)
	}
	hrNotice := false // carla leads the private department (and is an admin): she is told about hers, which already ended
	for _, n := range te.helperNotices(carla) {
		hrNotice = hrNotice || n["agent_id"] == "hr" && n["params"].(map[string]any)["status"] == "ended"
	}
	if !hrNotice {
		t.Fatalf("the leader of the private department is not told: %+v", te.helperNotices(carla))
	}
	if te.sweep().Notified != 0 {
		t.Fatal("the notice is sent once")
	}
	if te.stay(ana, id)["status"] != "ending" {
		t.Fatalf("status = %v", te.stay(ana, id))
	}

	// The last day it still works; the day after it stops taking new work and finishes what it has.
	te.at("2026-12-31T23:30:00Z")
	te.sweep()
	if v := te.h.ctl.Admit(context.Background(), te.org, id); !v.Allowed {
		t.Fatalf("on its last day it works: %+v", v)
	}
	te.at("2027-01-01T00:10:00Z")
	if r := te.sweep(); r.Ended != 1 {
		t.Fatalf("sweep after the end = %+v", r)
	}
	v := te.h.ctl.Admit(context.Background(), te.org, id)
	if v.Allowed || v.Code != controls.CodeAgentPaused {
		t.Fatalf("an ended helper takes new work: %+v", v)
	}
	st := te.stay(ana, id)
	if st["status"] != "ended" || st["ended_at"] == nil {
		t.Fatalf("after the end: %+v", st)
	}
	if !containsID(te.e.agentIDs(own), id) {
		t.Fatal("ending must not remove the agent: its files and history stay in the department")
	}
	if n := te.helperNotices(ana); len(n) != 1 || n[0]["params"].(map[string]any)["status"] != "ended" {
		t.Fatalf("after the end the leader may still extend it: %+v", n)
	}

	// Extending brings it back: working again, a new end date, a new notice later.
	st = te.e.json("PUT", api1+"/agents/"+id+"/temporary", ana, map[string]any{"days": 10}, 200)
	if st["status"] != "active" || st["ends_on"] != "2027-01-10" || st["extensions"].(float64) != 1 {
		t.Fatalf("extended = %+v", st)
	}
	if v := te.h.ctl.Admit(context.Background(), te.org, id); !v.Allowed {
		t.Fatalf("an extended helper does not work: %+v", v)
	}

	// Letting it end now: the leader may, a viewer may not.
	if s := te.e.status("POST", api1+"/agents/"+id+"/temporary/end", te.viewer, map[string]any{}); s != 403 {
		t.Fatalf("a viewer ending it = %d", s)
	}
	st = te.e.json("POST", api1+"/agents/"+id+"/temporary/end", ana, map[string]any{}, 200)
	if st["status"] != "ended" || st["ends_on"] != "2027-01-01" {
		t.Fatalf("ended now = %+v", st)
	}
	if v := te.h.ctl.Admit(context.Background(), te.org, id); v.Allowed {
		t.Fatal("a helper that was let go still takes work")
	}

	// A person who paused it by hand keeps it paused when the stay is extended.
	te.e.json("PUT", api1+"/agents/"+id+"/temporary", ana, map[string]any{"days": 3}, 200)
	if _, err := te.h.ctl.PauseAgent(context.Background(), te.org, id, controls.DrainGraceful, "revisión", "ana"); err != nil {
		t.Fatal(err)
	}
	te.e.json("PUT", api1+"/agents/"+id+"/temporary", ana, map[string]any{"days": 4}, 200)
	if v := te.h.ctl.Admit(context.Background(), te.org, id); v.Allowed {
		t.Fatal("extending a stay must not undo a pause a person set")
	}

	// Everything is audited.
	for _, act := range []string{"agent.temporary_set", "agent.temporary_notice", "agent.temporary_ended", "agent.temporary_extended"} {
		_, raw := te.e.do("GET", api1+"/audit?type="+act, own, nil, nil)
		if !contains(string(raw), act) {
			t.Fatalf("the audit trail has no %s: %s", act, raw)
		}
	}
}

func containsID(ids []string, id string) bool {
	for _, x := range ids {
		if x == id {
			return true
		}
	}
	return false
}

// A copy from the catalog says where it came from, on its card and in its configuration; the original is untouched.
func TestCatalogCopyRemembersItsOrigin(t *testing.T) {
	c := newCatalogEnv(t)
	own, ana, beto := c.owner.AccessToken, c.ana, c.beto
	c.run("legal", 3, 0, 0)
	p := c.propose("legal", ana, 201)
	c.e.json("POST", api1+"/agent-catalog/"+p["id"].(string)+"/approve", beto, map[string]any{}, 200)
	fin, legal := "", ""
	for _, o := range c.e.json("GET", api1+"/offices", own, nil, 200)["offices"].([]any) {
		switch m := o.(map[string]any); m["name"] {
		case "Finanzas":
			fin = m["id"].(string)
		case "Legal":
			legal = m["id"].(string)
		}
	}
	_ = legal
	used := c.e.json("POST", api1+"/agent-catalog/"+p["id"].(string)+"/use", beto, map[string]any{"office_id": fin}, 201)
	copyID := used["agent"].(map[string]any)["id"].(string)
	if copyID == "legal" {
		t.Fatal("the original must not be moved")
	}
	find := func(tok, id string) map[string]any {
		resp, raw := c.e.do("GET", api1+"/agents/directory", tok, nil, nil)
		var out struct {
			Agents []map[string]any `json:"agents"`
		}
		if resp.StatusCode != 200 || json.Unmarshal(raw, &out) != nil {
			t.Fatalf("directory = %d %s", resp.StatusCode, raw)
		}
		for _, a := range out.Agents {
			if a["id"] == id {
				return a
			}
		}
		return nil
	}
	cp := find(own, copyID)
	from, _ := cp["copied_from"].(map[string]any)
	if from == nil || from["name"] == "" || from["office_name"] != "Legal" || from["catalog_id"] != p["id"] {
		t.Fatalf("the copy does not say where it came from: %+v", cp)
	}
	if o := find(own, "legal"); o["copied_from"] != nil {
		t.Fatalf("the original is not a copy: %+v", o)
	}
	// the same line in the access view the configuration screen reads
	av := c.e.json("GET", api1+"/agents/"+copyID+"/access", own, nil, 200)
	if f, _ := av["copied_from"].(map[string]any); f == nil || f["office_name"] != "Legal" {
		t.Fatalf("access view = %+v", av)
	}
	// and it is audited
	_, raw := c.e.do("GET", api1+"/audit?type=agent.copied_from_catalog", own, nil, nil)
	if !contains(string(raw), "agent.copied_from_catalog") {
		t.Fatalf("the audit trail has no copy entry: %s", raw)
	}
}
