package api_test

import (
	"context"
	"encoding/json"
	"net/url"
	"strings"
	"sync"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/xreq"
)

// xrScope is application.OfficeScope over the offices model (the server's own adapter lives in package main).
type xrScope struct{ svc *offices.Service }

func (a xrScope) WorksFor(ctx context.Context, org, agentID, office string) (bool, error) {
	m, err := a.svc.Model(ctx, org)
	if err != nil {
		return false, err
	}
	return m.WorksFor(agentID, office), nil
}

func (a xrScope) Effective(ctx context.Context, org, agentID string) (string, string, error) {
	m, err := a.svc.Model(ctx, org)
	if err != nil {
		return "", "", err
	}
	return m.WorkOffice(agentID, application.RequestOfficeFrom(ctx)), m.Agent(agentID).OfficeID, nil
}

// xrRuntime records what the planner and the agents are given, and plans the first agent that is not the assistant.
type xrRuntime struct {
	mu    sync.Mutex
	plans []application.PlanRequest
	runs  []application.RunTaskRequest
}

func (r *xrRuntime) Plan(_ context.Context, in application.PlanRequest) (application.PlanResponse, error) {
	r.mu.Lock()
	r.plans = append(r.plans, in)
	r.mu.Unlock()
	agent := "assistant"
	for _, a := range in.Agents {
		if a.ID != "assistant" {
			agent = a.ID
			break
		}
	}
	return application.PlanResponse{Tasks: []application.PlannedTask{{Key: "a", Title: "Revisar", AgentID: agent}}}, nil
}
func (r *xrRuntime) RunTask(_ context.Context, in application.RunTaskRequest) (application.RunTaskResponse, error) {
	r.mu.Lock()
	r.runs = append(r.runs, in)
	r.mu.Unlock()
	return application.RunTaskResponse{Output: domain.StructuredOutput{Summary: "ok", Confidence: 0.9},
		Usage: application.Usage{Model: "x", InputTokens: 100, OutputTokens: 50, CostUSD: 0.02}}, nil
}
func (r *xrRuntime) Consult(context.Context, application.ConsultRequest) (application.ConsultResponse, error) {
	return application.ConsultResponse{Answer: "x"}, nil
}
func (r *xrRuntime) Synthesize(context.Context, application.SynthesizeRequest) (application.SynthesizeResponse, error) {
	return application.SynthesizeResponse{Title: "Revisión del contrato", Summary: "Todo en orden con el contrato.",
		Sections: []domain.Section{{Heading: "Hallazgos", Body: "Sin riesgos graves."}}}, nil
}
func (r *xrRuntime) Health(context.Context) (string, error) { return "simulation", nil }

// planTexts are the request texts the planner received.
func (r *xrRuntime) planTexts() []string {
	r.mu.Lock()
	defer r.mu.Unlock()
	var out []string
	for _, p := range r.plans {
		out = append(out, p.RequestText)
	}
	return out
}

type xrWorld struct {
	*officeDrive            // upload helper; owner is the direction, ana leads Ventas
	rt                      *xrRuntime
	dr                      *drive.Service
	marta, emp, luis        string // Legal's leader, a member of Ventas, somebody with no department
	anaID, martaID, empID   string
	ventasOff, legalOff     string
	svc                     *xreq.Service
	typeContract, typeQuick string
}

func newXrWorld(t *testing.T, extra ...func(*api.Deps)) *xrWorld {
	t.Helper()
	rt := &xrRuntime{}
	w := &xrWorld{rt: rt}
	var ownerP auth.Principal
	e := newEnv(t, opts{auth: true, orgchart: true, drive: true, ws: true, v2: true, runtime: rt, deps: func(d *api.Deps) {
		withOfficesAs(d, func() auth.Principal { return ownerP }) // the work runs with no person: the people are read as the owner
		d.Drive.SetPeople(officeDriveAccess{svc: d.Offices})
		d.Drive.SetShareOffices(officeDriveAccess{svc: d.Offices})
		w.dr = d.Drive
		d.Orch.SetOfficeScope(xrScope{svc: d.Offices}) // as cmd/server does: the office a request is asked from scopes its agents
		w.svc = &xreq.Service{Store: xreq.NewMemStore(), Runner: &xreq.OrchRunner{Orch: d.Orch, Store: d.Store}, Filer: &xreq.DriveFiler{Drive: d.Drive}}
		d.Xreq = w.svc
		for _, f := range extra {
			f(d)
		}
	}})
	owner := e.register("owner-xr@example.com", "OwnerXR")
	ownerP = auth.Principal{UserID: owner.User.ID, OrgID: owner.OrgID, Role: auth.RoleOwner}
	ana := e.member(owner, "ana-xr@example.com", auth.RoleMember)
	w.marta = e.member(owner, "marta-xr@example.com", auth.RoleMember)
	w.emp = e.member(owner, "emp-xr@example.com", auth.RoleMember)
	w.luis = e.member(owner, "luis-xr@example.com", auth.RoleMember)
	w.anaID, w.martaID, w.empID = e.userID(ana), e.userID(w.marta), e.userID(w.emp)
	w.officeDrive = &officeDrive{e: e, owner: owner, ana: ana}
	mk := func(name, vis, head string) string {
		dep := e.json("POST", api1+"/org/departments", owner.AccessToken, map[string]any{"name": name, "head": map[string]any{"kind": "person", "id": head}}, 201)
		id := dep["id"].(string)
		e.json("POST", api1+"/offices", owner.AccessToken, map[string]any{"department_id": id, "visibility": vis}, 201)
		if _, err := w.dr.EnsureOfficeFolder(application.WithOrg(context.Background(), owner.OrgID), id, name, nil); err != nil {
			t.Fatal(err)
		}
		return id
	}
	w.ventasOff, w.legalOff = mk("Ventas", "open", w.anaID), mk("Legal", "private", w.martaID)
	e.json("PUT", api1+"/offices/"+w.ventasOff+"/members/"+w.empID, owner.AccessToken, map[string]any{"role": "member"}, 200)
	e.json("PUT", api1+"/agents/legal/job", owner.AccessToken, map[string]any{"department_id": w.legalOff}, 200)
	e.json("PUT", api1+"/agents/sales/job", owner.AccessToken, map[string]any{"department_id": w.ventasOff}, 200)
	return w
}

func (w *xrWorld) post(token, path string, body any, want int) map[string]any {
	w.e.t.Helper()
	return w.e.json("POST", api1+path, token, body, want)
}

func (w *xrWorld) types() {
	w.e.t.Helper()
	c := w.post(w.marta, "/xrequests/types", map[string]any{"office_id": w.legalOff, "title": "Revisión de contrato",
		"description": "Revisamos cláusulas y riesgos", "allow_attachments": true, "needs_approval": true, "turnaround_days": 3,
		"fields": []map[string]any{{"label": "Contraparte", "kind": "text", "required": true}, {"label": "Fecha límite", "kind": "date"}}}, 201)
	w.typeContract = c["id"].(string)
	q := w.post(w.marta, "/xrequests/types", map[string]any{"office_id": w.legalOff, "title": "Consulta rápida", "needs_approval": false,
		"fields": []map[string]any{{"label": "Pregunta", "kind": "longtext", "required": true}}}, 201)
	w.typeQuick = q["id"].(string)
}

func (w *xrWorld) submit(token, typeID, from, title string, values map[string]any, atts []string, want int) map[string]any {
	w.e.t.Helper()
	return w.post(token, "/xrequests", map[string]any{"type_id": typeID, "from_office_id": from, "title": title, "values": values, "attachments": atts}, want)
}

func (w *xrWorld) listIDs(token string) map[string]bool {
	w.e.t.Helper()
	out := map[string]bool{}
	for _, x := range w.e.list(api1+"/xrequests", token) {
		out[x["id"].(string)] = true
	}
	return out
}

func (w *xrWorld) eventuallyStatus(token, id, want string) map[string]any {
	w.e.t.Helper()
	var got map[string]any
	w.e.eventually("the request becomes "+want, func() bool {
		got = w.e.json("GET", api1+"/xrequests/"+id, token, nil, 200)
		if got["status"] == "failed" {
			ts, _ := w.e.store.ListTasks(context.Background(), w.owner.OrgID, "", "")
			for _, tk := range ts {
				w.e.t.Logf("task %s agent=%s status=%s out=%+v", tk.ID, tk.AgentID, tk.Status, tk.Output)
			}
			w.e.t.Fatalf("failed: %v", got["reason"])
		}
		return got["status"] == want
	})
	return got
}

// workRequests are the orchestrator requests asked from an office.
func (w *xrWorld) workRequests(office string) []domain.Request {
	w.e.t.Helper()
	all, err := w.e.store.ListRequests(context.Background(), w.owner.OrgID)
	if err != nil {
		w.e.t.Fatal(err)
	}
	var out []domain.Request
	for _, r := range all {
		if r.OfficeID == office {
			out = append(out, r)
		}
	}
	return out
}

// Requests to another department: a department publishes what it can be asked, Ventas asks Legal (a private
// department that opted in) for a contract review, Legal's leader answers, the work runs with Legal's agents and goes
// back as a delivered result. The requester never sees Legal's private work.
func TestXreqRejectAndPrivacy(t *testing.T) {
	w := newXrWorld(t)
	e, owner := w.e, w.owner.AccessToken

	// a private department publishes nothing until its own leader says so: nobody lists it, nobody else edits it
	if got := e.list(api1+"/xrequests/directory", w.emp); len(got) != 0 {
		t.Fatalf("nothing published yet: %v", got)
	}
	body := map[string]any{"office_id": w.legalOff, "title": "x", "needs_approval": true}
	for name, tok := range map[string]string{"outsider": w.luis, "leader of another department": w.ana, "the direction (not in the private office)": owner} {
		if c := e.status("POST", api1+"/xrequests/types", tok, body); c != 404 {
			t.Fatalf("%s publishing for a private department = %d, want 404", name, c)
		}
	}
	w.types()
	e.json("POST", api1+"/xrequests/types", w.marta, map[string]any{"office_id": w.legalOff, "title": ""}, 400)
	e.json("POST", api1+"/xrequests/types", w.marta, map[string]any{"office_id": w.legalOff, "title": "t", "fields": []map[string]any{{"label": "", "kind": "text"}}}, 400)
	e.json("POST", api1+"/xrequests/types", w.marta, map[string]any{"office_id": w.legalOff, "title": "t", "turnaround_days": 1000}, 400)

	// published: the department is listed for everybody (with only what it published), the management view for its leader only
	for _, tok := range []string{w.emp, w.luis, w.ana} {
		dir := e.list(api1+"/xrequests/directory", tok)
		if len(dir) != 1 || dir[0]["office_id"] != w.legalOff || len(dir[0]["types"].([]any)) != 2 {
			t.Fatalf("directory = %v", dir)
		}
	}
	if c := e.status("GET", api1+"/xrequests/types?office_id="+w.legalOff, w.luis, nil); c != 404 {
		t.Fatalf("an outsider lists a private department's types = %d", c)
	}
	if n := len(e.list(api1+"/xrequests/types?office_id="+w.legalOff, w.marta)); n != 2 {
		t.Fatalf("leader's types = %d", n)
	}
	// Ventas (open) is read by everybody, but only its leader changes it
	if c := e.status("POST", api1+"/xrequests/types", w.emp, map[string]any{"office_id": w.ventasOff, "title": "x"}); c != 403 {
		t.Fatalf("a member of an open department publishing = %d, want 403", c)
	}

	// a form with a required field and attachments from the own department only
	e.json("POST", api1+"/xrequests", w.emp, map[string]any{"type_id": w.typeContract, "from_office_id": w.ventasOff, "title": "Contrato ACME", "values": map[string]any{}}, 400)
	w.upload(w.ana, "/Offices/Ventas/contrato.md", "CLAUSULA-UNO penalidad del 10 por ciento")
	w.upload(w.marta, "/Offices/Legal/secreto.md", "SECRETO-LEGAL")
	w.upload(owner, "/Shared/politica.md", "texto de toda la empresa")
	vals := map[string]any{"contraparte": "ACME"}
	_ = vals
	fields := func() map[string]any { // the keys the server gave to the fields
		out := map[string]any{}
		for _, x := range e.list(api1+"/xrequests/types?office_id="+w.legalOff, w.marta) {
			if x["id"] == w.typeContract {
				fs := x["fields"].([]any)
				out[fs[0].(map[string]any)["key"].(string)] = "ACME"
			}
		}
		return out
	}()
	// a file of another department is not found; a company file is not "yours" from a department
	w.submit(w.emp, w.typeContract, w.ventasOff, "Contrato ACME", fields, []string{"/Offices/Legal/secreto.md"}, 404)
	if got := w.submit(w.emp, w.typeContract, w.ventasOff, "Contrato ACME", fields, []string{"/Shared/politica.md"}, 400); got["code"] != "xreq_attachment_other_office" {
		t.Fatalf("a file outside the department: %v", got)
	}
	w.submit(w.emp, w.typeQuick, w.ventasOff, "Duda", map[string]any{}, []string{"/Offices/Ventas/contrato.md"}, 400) // that type takes no files
	w.submit(w.luis, w.typeContract, w.ventasOff, "No soy de Ventas", fields, nil, 404)                               // not their department
	w.submit(w.marta, w.typeContract, w.legalOff, "A mí mismo", fields, nil, 400)                                     // the same department
	before := len(w.workRequests(w.legalOff))

	sent := w.submit(w.emp, w.typeContract, w.ventasOff, "Contrato ACME", fields, []string{"/Offices/Ventas/contrato.md"}, 201)
	id := sent["id"].(string)
	if sent["status"] != "sent" || sent["as_requester"] != true || sent["from_office_name"] != "Ventas" || sent["to_office_name"] != "Legal" || sent["due_at"] == nil {
		t.Fatalf("sent = %v", sent)
	}
	if atts := sent["attachments"].([]any); len(atts) != 1 || atts[0].(map[string]any)["name"] != "contrato.md" {
		t.Fatalf("attachments listed by name only: %v", sent["attachments"])
	}
	if strings.Contains(xrJSON(sent), "CLAUSULA-UNO") || strings.Contains(xrJSON(sent), "/Offices/Ventas") {
		t.Fatalf("a listing never carries the attachment's text nor its path: %v", sent)
	}
	if n := len(w.workRequests(w.legalOff)); n != before {
		t.Fatalf("nothing runs before the leader accepts: %d -> %d", before, n)
	}

	// who sees it: the two sides only; an outsider reads "not found" everywhere
	if ids := w.listIDs(w.luis); len(ids) != 0 {
		t.Fatalf("an outsider lists %v", ids)
	}
	for _, p := range []string{"/xrequests/" + id, "/xrequests/" + id + "/attachments/0"} {
		if c := e.status("GET", api1+p, w.luis, nil); c != 404 {
			t.Fatalf("outsider GET %s = %d", p, c)
		}
	}
	if c := e.status("POST", api1+"/xrequests/"+id+"/decision", w.luis, map[string]any{"decision": "approve"}); c != 404 {
		t.Fatalf("outsider deciding = %d", c)
	}
	rec := e.json("GET", api1+"/xrequests/"+id, w.marta, nil, 200)
	if rec["as_receiver"] != true || rec["can_decide"] != true || rec["requested_by_name"] == "" || rec["result_path"] != nil {
		t.Fatalf("what the receiving leader sees: %v", rec)
	}
	if got := e.json("GET", api1+"/xrequests/"+id+"/attachments/0", w.marta, nil, 200); !strings.Contains(got["text"].(string), "CLAUSULA-UNO") {
		t.Fatalf("the receiving side reads the attachment: %v", got)
	}
	e.json("GET", api1+"/xrequests/"+id+"/attachments/7", w.marta, nil, 404)
	// the leader of Ventas sees what their people asked, but is not the one who answers
	if v := e.json("GET", api1+"/xrequests/"+id, w.ana, nil, 200); v["can_decide"] != false || v["as_requester"] != true {
		t.Fatalf("leader of the asking department: %v", v)
	}
	for _, tok := range []string{w.emp, w.ana, owner} {
		if c := e.status("POST", api1+"/xrequests/"+id+"/decision", tok, map[string]any{"decision": "approve"}); c != 403 && c != 404 {
			t.Fatalf("only Legal's leader answers: %d", c)
		}
	}
	// it waits in Legal's "Te necesitan", and only there
	if n := len(xreqItems(e, w.marta)); n != 1 {
		t.Fatalf("Legal's leader is asked: %d", n)
	}
	if n := len(xreqItems(e, w.ana)) + len(xreqItems(e, w.emp)) + len(xreqItems(e, w.luis)) + len(xreqItems(e, owner)); n != 0 {
		t.Fatalf("nobody else is asked: %d", n)
	}

	// a rejection needs its reason, tells the requester, and starts nothing
	e.json("POST", api1+"/xrequests/"+id+"/decision", w.marta, map[string]any{"decision": "reject"}, 400)
	e.json("POST", api1+"/xrequests/"+id+"/decision", w.marta, map[string]any{"decision": "maybe"}, 400)
	got := e.json("POST", api1+"/xrequests/"+id+"/decision", w.marta, map[string]any{"decision": "reject", "reason": "Ya lo revisó una firma externa"}, 200)
	if got["status"] != "rejected" || got["reason"] != "Ya lo revisó una firma externa" {
		t.Fatalf("rejected = %v", got)
	}
	if v := e.json("GET", api1+"/xrequests/"+id, w.emp, nil, 200); v["status"] != "rejected" || v["reason"] == "" {
		t.Fatalf("the requester reads the reason: %v", v)
	}
	e.json("POST", api1+"/xrequests/"+id+"/decision", w.marta, map[string]any{"decision": "approve"}, 409)
	e.json("POST", api1+"/xrequests/"+id+"/cancel", w.emp, nil, 409)
	if n := len(w.workRequests(w.legalOff)); n != before {
		t.Fatalf("a rejection runs nothing: %d", n)
	}
	if n := len(xreqItems(e, w.marta)); n != 0 {
		t.Fatalf("answered: %d", n)
	}

	// withdrawing: only who asked, only while nobody accepted
	again := w.submit(w.emp, w.typeContract, w.ventasOff, "Otro contrato", fields, nil, 201)["id"].(string)
	e.json("POST", api1+"/xrequests/"+again+"/cancel", w.ana, nil, 403)
	e.json("POST", api1+"/xrequests/"+again+"/cancel", w.luis, nil, 404)
	if v := e.json("POST", api1+"/xrequests/"+again+"/cancel", w.emp, nil, 200); v["status"] != "cancelled" {
		t.Fatalf("cancel = %v", v)
	}
	e.json("POST", api1+"/xrequests/"+again+"/decision", w.marta, map[string]any{"decision": "approve"}, 409)

	// a type switched off cannot be asked any more, and only its leader switches it
	e.json("PUT", api1+"/xrequests/types/"+w.typeContract, w.ana, map[string]any{"title": "x", "active": false}, 404)
	e.json("PUT", api1+"/xrequests/types/"+w.typeContract, w.marta, map[string]any{"title": "Revisión de contrato", "active": false}, 200)
	w.submit(w.emp, w.typeContract, w.ventasOff, "Contrato", fields, nil, 404)
	if dir := e.list(api1+"/xrequests/directory", w.emp); len(dir) != 1 || len(dir[0]["types"].([]any)) != 1 {
		t.Fatalf("directory after switching a type off: %v", dir)
	}

	// everything left a trace in the audit log (metadata only)
	for _, act := range []string{"xreq.type_created", "xreq.sent", "xreq.rejected", "xreq.cancelled", "xreq.type_updated"} {
		_, raw := e.do("GET", api1+"/audit?type="+url.QueryEscape(act), owner, nil, nil)
		if !strings.Contains(string(raw), act) {
			t.Fatalf("audit lacks %s: %.300s", act, raw)
		}
	}
}

// The work runs with the RECEIVING department's agents, memory and budget, as nobody's person; the attachments reach
// only the work of their own request; the result goes back to the requester's department.
func TestXreqRunsInTheReceivingDepartment(t *testing.T) {
	w := newXrWorld(t)
	e := w.e
	w.types()
	w.upload(w.ana, "/Offices/Ventas/contrato.md", "CLAUSULA-UNO penalidad del 10 por ciento")
	w.upload(w.ana, "/Offices/Ventas/otro.md", "CLAUSULA-DOS exclusividad")
	keys := map[string]any{}
	for _, x := range e.list(api1+"/xrequests/types?office_id="+w.legalOff, w.marta) {
		if x["id"] == w.typeContract {
			keys[x["fields"].([]any)[0].(map[string]any)["key"].(string)] = "ACME Corp"
		}
	}

	one := w.submit(w.emp, w.typeContract, w.ventasOff, "Revisar el contrato de ACME", keys, []string{"/Offices/Ventas/contrato.md"}, 201)["id"].(string)
	two := w.submit(w.ana, w.typeContract, w.ventasOff, "Revisar el otro contrato", keys, []string{"/Offices/Ventas/otro.md"}, 201)["id"].(string)
	if got := w.post(w.marta, "/xrequests/"+one+"/decision", map[string]any{"decision": "approve"}, 200); got["status"] != "running" {
		t.Fatalf("approved starts the work: %v", got)
	}
	delivered := w.eventuallyStatus(w.emp, one, "delivered")
	if !strings.Contains(delivered["result_text"].(string), "Todo en orden") {
		t.Fatalf("result = %v", delivered["result_text"])
	}
	path, _ := delivered["result_path"].(string)
	if !strings.HasPrefix(path, "/Offices/Ventas/Respuestas de otros departamentos/") {
		t.Fatalf("the result is a file of the requester's department: %q", path)
	}
	if f, err := w.dr.FileByPath(application.WithOrg(context.Background(), w.owner.OrgID), path); err != nil || f.Size == 0 {
		t.Fatalf("the delivered file exists: %v", err)
	}
	if rec := e.json("GET", api1+"/xrequests/"+one, w.marta, nil, 200); rec["result_path"] != nil {
		t.Fatalf("the receiving side is not given a path of the requester's department: %v", rec)
	}

	// the work belongs to Legal: its office, its agent (never Ventas'), no person behind it
	work := w.workRequests(w.legalOff)
	if len(work) != 1 {
		t.Fatalf("one work request asked from Legal: %d", len(work))
	}
	if n := len(w.workRequests(w.ventasOff)); n != 0 {
		t.Fatalf("nothing was asked from Ventas: %d", n)
	}
	w.rt.mu.Lock()
	plan, runs := w.rt.plans[0], append([]application.RunTaskRequest(nil), w.rt.runs...)
	w.rt.mu.Unlock()
	var ids []string
	for _, a := range plan.Agents {
		ids = append(ids, a.ID)
	}
	if !xrHas(ids, "legal") || xrHas(ids, "sales") {
		t.Fatalf("the planner is offered Legal's agents only: %v", ids)
	}
	if len(runs) != 1 || runs[0].Agent.ID != "legal" {
		t.Fatalf("Legal's agent did the work: %+v", runs)
	}
	text := plan.RequestText
	if !strings.Contains(text, "Revisar el contrato de ACME") || !strings.Contains(text, "ACME Corp") || !strings.Contains(text, "CLAUSULA-UNO") || !strings.Contains(text, "Ventas") {
		t.Fatalf("the work is the form plus this request's attachment: %s", text)
	}
	if strings.Contains(text, "CLAUSULA-DOS") {
		t.Fatalf("another request's attachment reached this work: %s", text)
	}
	// the budget and the audit follow the receiving department; no person is charged
	usage, _ := e.store.ListUsage(context.Background(), w.owner.OrgID)
	charged := 0
	for _, u := range usage {
		if u.OfficeID == w.legalOff {
			charged++
		}
		if u.UserID != "" && u.OfficeID == w.legalOff {
			t.Fatalf("a person was charged for the department's work: %+v", u)
		}
		if u.OfficeID == w.ventasOff {
			t.Fatalf("the requester's department was charged: %+v", u)
		}
	}
	if charged == 0 {
		t.Fatalf("the receiving department is charged: %+v", usage)
	}
	_, raw := e.do("GET", api1+"/audit?type=request.created", w.owner.AccessToken, nil, nil)
	if !strings.Contains(string(raw), "xreq:"+one) {
		t.Fatalf("the work is attributed to the request, not a person: %.400s", raw)
	}

	// the requester never sees Legal's work, only the delivered result
	if c := e.status("GET", api1+"/requests/"+work[0].ID, w.emp, nil); c != 404 {
		t.Fatalf("the requester reads the receiving department's work: %d", c)
	}
	for _, tok := range []string{w.emp, w.luis} {
		_, raw := e.do("GET", api1+"/requests", tok, nil, nil)
		if strings.Contains(string(raw), work[0].ID) || strings.Contains(string(raw), "ACME Corp") {
			t.Fatalf("the list of work leaks the other department: %.400s", raw)
		}
	}
	if raw := xrJSON(e.json("GET", api1+"/xrequests/"+one, w.emp, nil, 200)); strings.Contains(raw, work[0].ID) || strings.Contains(raw, "work_request") {
		t.Fatalf("the requester's view carries the receiving work: %s", raw)
	}
	// the attachment became no file of Legal: its folder holds nothing of Ventas'
	_, raw = e.do("GET", api1+"/drive/list?path="+url.QueryEscape("/Offices/Legal"), w.marta, nil, nil)
	if strings.Contains(string(raw), "contrato.md") || strings.Contains(string(raw), "otro.md") {
		t.Fatalf("an attachment landed in the receiving department's files: %s", raw)
	}
	// only this request's two sides read its attachments
	e.json("GET", api1+"/xrequests/"+two+"/attachments/0", w.marta, nil, 200)
	e.json("GET", api1+"/xrequests/"+one+"/attachments/0", w.emp, nil, 200)
	e.json("GET", api1+"/xrequests/"+two+"/attachments/0", w.emp, nil, 404) // somebody else's request in Ventas? emp is not its requester nor a leader

	// the second one is answered later: its work gets its own attachment only
	w.post(w.marta, "/xrequests/"+two+"/decision", map[string]any{"decision": "approve"}, 200)
	w.eventuallyStatus(w.ana, two, "delivered")
	texts := w.rt.planTexts()
	if len(texts) != 2 || !strings.Contains(texts[1], "CLAUSULA-DOS") || strings.Contains(texts[1], "CLAUSULA-UNO") {
		t.Fatalf("each work reads only its own attachments: %v", texts)
	}

	// a type that needs no approval starts at once; a restart in between is picked up by the next look
	quick := w.submit(w.emp, w.typeQuick, w.ventasOff, "¿Podemos pedir firma electrónica?", map[string]any{keyOf(e, w, w.typeQuick): "¿Vale la firma electrónica?"}, nil, 201)
	if quick["status"] != "running" && quick["status"] != "delivered" {
		t.Fatalf("no approval needed: %v", quick)
	}
	w.eventuallyStatus(w.emp, quick["id"].(string), "delivered")
	if len(xreqItems(e, w.marta)) != 0 {
		t.Fatalf("a request that needs no approval never waits in the queue")
	}
	for _, act := range []string{"xreq.accepted", "xreq.started", "xreq.delivered"} {
		_, raw := e.do("GET", api1+"/audit?type="+url.QueryEscape(act), w.owner.AccessToken, nil, nil)
		if !strings.Contains(string(raw), act) {
			t.Fatalf("audit lacks %s: %.300s", act, raw)
		}
	}
}

// The employee's chat asks from their department; General can be asked too (its leaders are the direction).
func TestXreqGeneralAsksAndIsAsked(t *testing.T) {
	w := newXrWorld(t)
	e, owner := w.e, w.w()
	// the direction publishes for General: "Consulta a la dirección", approved by the direction
	t1 := w.post(owner, "/xrequests/types", map[string]any{"office_id": "general", "title": "Aprobar un viaje", "needs_approval": true}, 201)["id"].(string)
	if n := len(e.list(api1+"/xrequests/directory", w.emp)); n != 1 {
		t.Fatalf("General listed: %d", n)
	}
	id := w.submit(w.emp, t1, w.ventasOff, "Viaje a Lima", map[string]any{}, nil, 201)["id"].(string)
	if n := len(w.listIDs(w.emp)); n != 1 {
		t.Fatalf("the requester lists theirs: %d", n)
	}
	// General's queue is its leaders' (the direction), not every member of the company
	if ids := w.listIDs(w.luis); len(ids) != 0 {
		t.Fatalf("a member of the company sees General's queue: %v", ids)
	}
	if v := e.json("GET", api1+"/xrequests/"+id, owner, nil, 200); v["can_decide"] != true || v["as_receiver"] != true {
		t.Fatalf("the direction answers General: %v", v)
	}
	if n := len(xreqItems(e, owner)); n != 1 {
		t.Fatalf("the direction is asked: %d", n)
	}
	e.json("POST", api1+"/xrequests/"+id+"/decision", w.emp, map[string]any{"decision": "approve"}, 403)
}

func (w *xrWorld) w() string { return w.owner.AccessToken }

func keyOf(e *env, w *xrWorld, typeID string) string {
	for _, x := range e.list(api1+"/xrequests/types?office_id="+w.legalOff, w.marta) {
		if x["id"] == typeID {
			return x["fields"].([]any)[0].(map[string]any)["key"].(string)
		}
	}
	return ""
}

func xreqItems(e *env, tok string) []map[string]any {
	var out []map[string]any
	for _, x := range e.json("GET", api1+"/needs-you", tok, nil, 200)["items"].([]any) {
		if it := x.(map[string]any); it["kind"] == "xreq" {
			out = append(out, it)
		}
	}
	return out
}

func xrJSON(v any) string {
	b, _ := json.Marshal(v)
	return string(b)
}

func xrHas(xs []string, x string) bool {
	for _, y := range xs {
		if y == x {
			return true
		}
	}
	return false
}
