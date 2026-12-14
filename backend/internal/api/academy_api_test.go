package api_test

import (
	"context"
	"encoding/json"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/academy"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
)

// academyEnv mounts the training centre over the small sample bank of internal/academy/testdata (an `empleado` bank;
// the other two certifications have none and must say so), with a clock the test moves.
type academyEnv struct {
	*env
	st    academy.Store
	owner *auth.Session
	mu    sync.Mutex
	now   time.Time
}

func (a *academyEnv) advance(d time.Duration) { a.mu.Lock(); a.now = a.now.Add(d); a.mu.Unlock() }
func (a *academyEnv) clock() time.Time        { a.mu.Lock(); defer a.mu.Unlock(); return a.now }

func newAcademyEnv(t *testing.T, authOn bool, extra func(d *api.Deps)) *academyEnv {
	t.Helper()
	raw, err := os.ReadFile("../academy/testdata/units.json")
	if err != nil {
		t.Fatal(err)
	}
	var units []string
	if err := json.Unmarshal(raw, &units); err != nil {
		t.Fatal(err)
	}
	cat := academy.LoadDir("../academy/testdata", units, 30)
	if len(cat.Problems) > 0 {
		t.Fatal(cat.Problems)
	}
	a := &academyEnv{st: academy.NewMemStore(), now: time.Date(2026, 12, 7, 9, 0, 0, 0, time.UTC)}
	a.env = newEnv(t, opts{auth: authOn, orgchart: authOn, deps: func(d *api.Deps) {
		if extra != nil {
			extra(d)
		}
		d.Academy = academy.New(academy.Config{Store: a.st, Catalog: cat, Now: a.clock,
			People: func(ctx context.Context, org string) ([]academy.Person, error) {
				if a.owner == nil {
					return nil, nil
				}
				ms, err := d.Auth.ListMembers(ctx, auth.Principal{UserID: a.owner.User.ID, OrgID: org, Role: auth.RoleOwner})
				out := []academy.Person{}
				for _, m := range ms {
					out = append(out, academy.Person{UserID: m.UserID, Name: m.Name, Email: m.Email})
				}
				return out, err
			}})
	}})
	return a
}

const ac = api1 + "/academy"

// rightAnswers reads the right option of each question of an exam out of the store (the browser cannot).
func (a *academyEnv) answers(id string, right int) []any {
	a.t.Helper()
	e, err := a.st.GetExam(context.Background(), a.owner.OrgID, id)
	if err != nil {
		a.t.Fatal(err)
	}
	out := make([]any, len(e.Items))
	for i, it := range e.Items {
		if i < right {
			out[i] = it.Correct
		} else {
			out[i] = (it.Correct + 1) % len(it.Options)
		}
	}
	return out
}

func TestAcademyCatalogIsPublicAndMarksMissingBanks(t *testing.T) {
	a := newAcademyEnv(t, true, nil)
	resp, raw := a.do("GET", ac+"/certifications", "", nil, nil)
	if resp.StatusCode != 200 {
		t.Fatalf("catalogue = %d %s", resp.StatusCode, raw)
	}
	var certs []map[string]any
	_ = json.Unmarshal(raw, &certs)
	if len(certs) != 3 || certs[0]["id"] != "empleado" || certs[0]["level"] != "fundamentos" || certs[0]["questions"].(float64) != 30 ||
		certs[0]["minutes"].(float64) != 60 || certs[0]["pass"].(float64) != 24 || certs[0]["available"] != true ||
		certs[1]["id"] != "lider" || certs[1]["available"] != false || certs[2]["id"] != "direccion" || certs[2]["level"] != "experto" {
		t.Fatalf("catalogue: %s", raw)
	}
	a.owner = a.register("owner-ac0@example.com", "AC0")
	tok := a.owner.AccessToken
	a.json("POST", ac+"/exams", tok, map[string]any{"cert": "lider"}, 409)
	a.json("POST", ac+"/exams", tok, map[string]any{"cert": "otra"}, 400)
	for _, p := range []string{"/me", "/team"} {
		if c := a.status("GET", ac+p, "", nil); c != 401 {
			t.Errorf("GET %s without a session = %d", p, c)
		}
	}
	if c := a.status("POST", ac+"/exams", "", map[string]any{"cert": "empleado"}); c != 401 {
		t.Errorf("starting an exam without a session = %d", c)
	}
}

func TestAcademyProgress(t *testing.T) {
	a := newAcademyEnv(t, true, nil)
	a.owner = a.register("owner-ac1@example.com", "AC1")
	eve := a.member(a.owner, "eve-ac1@example.com", auth.RoleViewer) // any role studies
	a.json("PUT", ac+"/progress", eve, map[string]any{"unit": "empleado/tu-agente/u1", "done": true}, 204)
	a.json("PUT", ac+"/progress", eve, map[string]any{"unit": "empleado/tu-agente/nope", "done": true}, 400)
	a.json("PUT", ac+"/progress", eve, map[string]any{"unit": "", "done": true}, 400)
	me := a.json("GET", ac+"/me", eve, nil, 200)
	if got := mustJSON(t, me["progress"]); got != `["empleado/tu-agente/u1"]` {
		t.Fatalf("progress = %s", got)
	}
	if got := mustJSON(t, a.json("GET", ac+"/me", a.owner.AccessToken, nil, 200)["progress"]); got != `[]` {
		t.Fatalf("progress of somebody else = %s", got)
	}
	a.json("PUT", ac+"/progress", eve, map[string]any{"unit": "empleado/tu-agente/u1", "done": false}, 204)
	if got := mustJSON(t, a.json("GET", ac+"/me", eve, nil, 200)["progress"]); got != `[]` {
		t.Fatalf("progress after unmarking = %s", got)
	}
	certs := a.json("GET", ac+"/me", eve, nil, 200)["certs"].([]any)
	if len(certs) != 3 || certs[0].(map[string]any)["status"] != "none" {
		t.Fatalf("certs = %v", certs)
	}
}

func TestAcademyExamPassedEndToEnd(t *testing.T) {
	a := newAcademyEnv(t, true, nil)
	a.owner = a.register("owner-ac2@example.com", "AC2")
	eve := a.member(a.owner, "eve-ac2@example.com", auth.RoleMember)
	other := a.member(a.owner, "otto-ac2@example.com", auth.RoleMember)

	resp, raw := a.do("POST", ac+"/exams", eve, map[string]any{"cert": "empleado"}, nil)
	if resp.StatusCode != 200 {
		t.Fatalf("start = %d %s", resp.StatusCode, raw)
	}
	// what travels: the questions and their options, never which one is right, the module, the explanation or an id
	for _, leak := range []string{`"correct"`, `"why"`, `"module"`, `"Correcta`, `"id":"e-`} {
		if leak == `"Correcta` {
			continue // the sample bank writes the right option as "Correcta N": it is the data, not a flag
		}
		if strings.Contains(string(raw), leak) {
			t.Fatalf("the exam leaks %s: %s", leak, raw)
		}
	}
	var ex struct {
		ID        string `json:"id"`
		Cert      string `json:"cert"`
		EndsAt    string `json:"ends_at"`
		Questions []struct {
			Q       string   `json:"q"`
			Options []string `json:"options"`
		} `json:"questions"`
		Answers []any `json:"answers"`
	}
	_ = json.Unmarshal(raw, &ex)
	if len(ex.Questions) != 30 || len(ex.Answers) != 30 || ex.Cert != "empleado" || ex.EndsAt != a.clock().Add(time.Hour).Format(time.RFC3339Nano) {
		t.Fatalf("exam = %+v", ex)
	}
	var generic map[string]any
	_ = json.Unmarshal(raw, &generic)
	for _, q := range generic["questions"].([]any) {
		if len(q.(map[string]any)) != 2 {
			t.Fatalf("a question carries more than q and options: %v", q)
		}
	}
	// the same exam is returned while it is open; nobody else can touch it
	if again := a.json("POST", ac+"/exams", eve, map[string]any{"cert": "empleado"}, 200); again["id"] != ex.ID {
		t.Fatalf("a second start gave %v", again["id"])
	}
	a.json("PUT", ac+"/exams/"+ex.ID+"/answers", other, map[string]any{"answers": a.answers(ex.ID, 30)}, 404)
	a.json("POST", ac+"/exams/"+ex.ID+"/submit", other, map[string]any{}, 404)

	// continuous saving: the saved answers come back when the exam is opened again
	a.advance(5 * time.Minute)
	part := a.answers(ex.ID, 3)
	for i := 3; i < len(part); i++ {
		part[i] = nil
	}
	a.json("PUT", ac+"/exams/"+ex.ID+"/answers", eve, map[string]any{"answers": part}, 204)
	if saved := a.json("POST", ac+"/exams", eve, map[string]any{"cert": "empleado"}, 200)["answers"].([]any); saved[0] == nil || saved[3] != nil {
		t.Fatalf("saved answers = %v", saved)
	}
	a.json("PUT", ac+"/exams/"+ex.ID+"/answers", eve, map[string]any{"answers": []any{1, 2}}, 400)
	bad := a.answers(ex.ID, 30)
	bad[0] = 99
	a.json("PUT", ac+"/exams/"+ex.ID+"/answers", eve, map[string]any{"answers": bad}, 400)
	if me := a.json("GET", ac+"/me", eve, nil, 200)["certs"].([]any)[0].(map[string]any); me["status"] != "open" || me["exam_id"] != ex.ID {
		t.Fatalf("me while open = %v", me)
	}

	res := a.json("POST", ac+"/exams/"+ex.ID+"/submit", eve, map[string]any{"answers": a.answers(ex.ID, 27)}, 200)
	code, _ := res["code"].(string)
	if res["passed"] != true || res["score"].(float64) != 27 || res["total"].(float64) != 30 || res["pass"].(float64) != 24 ||
		!strings.HasPrefix(code, "WFA-") || len(res["by_module"].([]any)) != 3 || res["retry_at"] != nil {
		t.Fatalf("result = %v", res)
	}
	if again := a.json("POST", ac+"/exams/"+ex.ID+"/submit", eve, nil, 200); again["code"] != code || again["score"].(float64) != 27 {
		t.Fatalf("submitting twice = %v", again)
	}
	a.json("PUT", ac+"/exams/"+ex.ID+"/answers", eve, map[string]any{"answers": a.answers(ex.ID, 30)}, 409)
	a.json("POST", ac+"/exams", eve, map[string]any{"cert": "empleado"}, 409)

	me := a.json("GET", ac+"/me", eve, nil, 200)["certs"].([]any)[0].(map[string]any)
	if me["status"] != "passed" || me["code"] != code || me["best"].(float64) != 27 || me["issued_at"] == nil {
		t.Fatalf("me after passing = %v", me)
	}

	// the verification is public, tolerant to how the code is typed, and says nothing of the e-mail or the company
	ver := a.json("GET", ac+"/certificates/"+strings.ToLower(strings.ReplaceAll(code, "-", "")), "", nil, 200)
	if ver["code"] != code || ver["full_name"] != "Test" || ver["cert"] != "empleado" || ver["title"] != "Usuario certificado de mymlflow Oficinas" ||
		ver["level"] != "fundamentos" || ver["valid"] != true || ver["issued_at"] == nil || len(ver) != 7 {
		t.Fatalf("verification = %v", ver)
	}
	_, vraw := a.do("GET", ac+"/certificates/"+code, "", nil, nil)
	if strings.Contains(string(vraw), "example.com") || strings.Contains(string(vraw), "Inc") {
		t.Fatalf("the verification leaks private data: %s", vraw)
	}
	a.json("GET", ac+"/certificates/WFA-0000-0000", "", nil, 404)
	a.json("GET", ac+"/certificates/nonsense", "", nil, 404)
}

func TestAcademyExamFailedRetryAndExpiry(t *testing.T) {
	a := newAcademyEnv(t, true, nil)
	a.owner = a.register("owner-ac3@example.com", "AC3")
	eve := a.member(a.owner, "eve-ac3@example.com", auth.RoleMember)

	ex := a.json("POST", ac+"/exams", eve, map[string]any{"cert": "empleado"}, 200)
	id := ex["id"].(string)
	a.advance(30 * time.Minute)
	res := a.json("POST", ac+"/exams/"+id+"/submit", eve, map[string]any{"answers": a.answers(id, 23)}, 200)
	retry, _ := res["retry_at"].(string)
	if res["passed"] != false || res["score"].(float64) != 23 || res["code"] != nil || retry != a.clock().Add(24*time.Hour).Format(time.RFC3339Nano) {
		t.Fatalf("a failed result = %v", res)
	}
	// 429 with retry_at until 24 hours have passed
	a.advance(23 * time.Hour)
	resp, raw := a.do("POST", ac+"/exams", eve, map[string]any{"cert": "empleado"}, nil)
	var body map[string]any
	_ = json.Unmarshal(raw, &body)
	if resp.StatusCode != 429 || body["retry_at"] != retry {
		t.Fatalf("early retry = %d %s", resp.StatusCode, raw)
	}
	me := a.json("GET", ac+"/me", eve, nil, 200)["certs"].([]any)[0].(map[string]any)
	if me["status"] != "failed" || me["retry_at"] != retry || me["best"].(float64) != 23 {
		t.Fatalf("me after a fail = %v", me)
	}
	a.advance(61 * time.Minute)
	second := a.json("POST", ac+"/exams", eve, map[string]any{"cert": "empleado"}, 200)
	id2 := second["id"].(string)
	if id2 == id {
		t.Fatal("the retry reuses the old exam")
	}

	// the clock is the server's: saved answers count, and an exam that ran out is graded with them, by /me alone
	a.json("PUT", ac+"/exams/"+id2+"/answers", eve, map[string]any{"answers": a.answers(id2, 25)}, 204)
	a.advance(time.Hour + 30*time.Second)
	a.json("PUT", ac+"/exams/"+id2+"/answers", eve, map[string]any{"answers": a.answers(id2, 26)}, 204) // inside the margin
	a.advance(time.Minute)
	a.json("PUT", ac+"/exams/"+id2+"/answers", eve, map[string]any{"answers": a.answers(id2, 30)}, 409)
	me = a.json("GET", ac+"/me", eve, nil, 200)["certs"].([]any)[0].(map[string]any)
	if me["status"] != "passed" || me["best"].(float64) != 26 || me["code"] == nil {
		t.Fatalf("me after the exam ran out = %v", me)
	}
	if res := a.json("POST", ac+"/exams/"+id2+"/submit", eve, map[string]any{"answers": a.answers(id2, 30)}, 200); res["score"].(float64) != 26 {
		t.Fatalf("submitting after it was graded = %v", res)
	}

	// submit after the margin ignores what is sent
	b := a.member(a.owner, "bea-ac3@example.com", auth.RoleMember)
	exB := a.json("POST", ac+"/exams", b, map[string]any{"cert": "empleado"}, 200)["id"].(string)
	a.json("PUT", ac+"/exams/"+exB+"/answers", b, map[string]any{"answers": a.answers(exB, 5)}, 204)
	a.advance(time.Hour + 61*time.Second)
	late := a.json("POST", ac+"/exams/"+exB+"/submit", b, map[string]any{"answers": a.answers(exB, 30)}, 200)
	if late["passed"] != false || late["score"].(float64) != 5 {
		t.Fatalf("late submit = %v", late)
	}
}

func TestAcademyWorksWithoutAuthentication(t *testing.T) {
	a := newAcademyEnv(t, false, nil)
	a.owner = &auth.Session{OrgID: "demo"}
	a.json("GET", ac+"/me", "", nil, 200)
	ex := a.json("POST", ac+"/exams", "", map[string]any{"cert": "empleado"}, 200)
	if len(ex["questions"].([]any)) != 30 {
		t.Fatal("no exam without authentication")
	}
}

func TestAcademyTeam(t *testing.T) {
	a := newAcademyEnv(t, true, withOffices)
	owner := a.register("owner-ac4@example.com", "AC4")
	a.owner = owner
	ana := a.member(owner, "ana-ac4@example.com", auth.RoleMember)   // leads Ventas
	luis := a.member(owner, "luis-ac4@example.com", auth.RoleMember) // in Ventas
	marta := a.member(owner, "marta-ac4@example.com", auth.RoleMember)
	eve := a.member(owner, "eve-ac4@example.com", auth.RoleMember) // in no department
	anaID, luisID, martaID := a.userID(ana), a.userID(luis), a.userID(marta)
	ventas := a.json("POST", api1+"/org/departments", owner.AccessToken, map[string]any{"name": "Ventas", "head": map[string]any{"kind": "person", "id": anaID}}, 201)["id"].(string)
	legal := a.json("POST", api1+"/org/departments", owner.AccessToken, map[string]any{"name": "Legal", "head": map[string]any{"kind": "person", "id": martaID}}, 201)["id"].(string)
	a.json("PUT", api1+"/org/people/"+luisID, owner.AccessToken, map[string]any{"department_id": ventas}, 200)
	a.json("POST", api1+"/offices", owner.AccessToken, map[string]any{"department_id": ventas, "visibility": "open"}, 201)
	a.json("POST", api1+"/offices", owner.AccessToken, map[string]any{"department_id": legal, "visibility": "open"}, 201)

	// Luis studies and passes; Marta studies a bit and fails once
	a.json("PUT", ac+"/progress", luis, map[string]any{"unit": "empleado/tu-agente/u1", "done": true}, 204)
	a.json("PUT", ac+"/progress", luis, map[string]any{"unit": "empleado/tu-agente/u2", "done": true}, 204)
	a.json("PUT", ac+"/progress", marta, map[string]any{"unit": "empleado/aprobaciones/u3", "done": true}, 204)
	exL := a.json("POST", ac+"/exams", luis, map[string]any{"cert": "empleado"}, 200)["id"].(string)
	resL := a.json("POST", ac+"/exams/"+exL+"/submit", luis, map[string]any{"answers": a.answers(exL, 28)}, 200)
	exM := a.json("POST", ac+"/exams", marta, map[string]any{"cert": "empleado"}, 200)["id"].(string)
	a.json("POST", ac+"/exams/"+exM+"/submit", marta, map[string]any{"answers": a.answers(exM, 12)}, 200)

	rowsOf := func(token string) map[string]map[string]any {
		out := map[string]map[string]any{}
		for _, r := range a.json("GET", ac+"/team", token, nil, 200)["rows"].([]any) {
			m := r.(map[string]any)
			out[m["user_id"].(string)] = m
		}
		return out
	}
	// the owner sees the whole company
	all := rowsOf(owner.AccessToken)
	if len(all) != 5 {
		t.Fatalf("the owner sees %d people", len(all))
	}
	l := all[luisID]
	if l["email"] != "luis-ac4@example.com" || mustJSON(t, l["offices"]) != `["Ventas"]` || l["progress"].(map[string]any)["empleado"].(float64) != 2 ||
		l["progress"].(map[string]any)["lider"].(float64) != 0 || len(l["certs"].([]any)) != 1 ||
		l["certs"].([]any)[0].(map[string]any)["code"] != resL["code"] || l["last_attempt"].(map[string]any)["status"] != "passed" {
		t.Fatalf("luis = %v", l)
	}
	m := all[martaID]
	if len(m["certs"].([]any)) != 0 || m["last_attempt"].(map[string]any)["status"] != "failed" || m["last_attempt"].(map[string]any)["score"].(float64) != 12 {
		t.Fatalf("marta = %v", m)
	}
	if e := all[a.userID(eve)]; e["last_attempt"] != nil || mustJSON(t, e["offices"]) != `[]` {
		t.Fatalf("eve = %v", e)
	}
	// a lead sees the people of their departments, and only them
	mine := rowsOf(ana)
	if _, ok := mine[luisID]; !ok || len(mine) > 2 {
		t.Fatalf("ana sees %v", mine)
	}
	for id := range mine {
		if id == martaID || id == a.userID(eve) {
			t.Fatalf("ana sees somebody of another department: %v", mine[id])
		}
	}
	// everybody else: 403
	a.json("GET", ac+"/team", luis, nil, 403)
	a.json("GET", ac+"/team", eve, nil, 403)

	// CSV
	resp, raw := a.do("GET", ac+"/team?format=csv", owner.AccessToken, nil, nil)
	if resp.StatusCode != 200 || !strings.HasPrefix(resp.Header.Get("Content-Type"), "text/csv") || !strings.Contains(resp.Header.Get("Content-Disposition"), "attachment") ||
		!strings.HasPrefix(string(raw), "\xEF\xBB\xBFNombre,Correo,Departamentos,") || !strings.Contains(string(raw), "luis-ac4@example.com,Ventas,2,0,0,") {
		t.Fatalf("csv = %d %q", resp.StatusCode, raw)
	}
	if c := a.status("GET", ac+"/team?format=csv", luis, nil); c != 403 {
		t.Fatalf("csv for an employee = %d", c)
	}
	respA, rawA := a.do("GET", ac+"/team?format=csv", ana, nil, nil)
	if respA.StatusCode != 200 || strings.Contains(string(rawA), "marta-ac4") {
		t.Fatalf("csv of a lead = %d %q", respA.StatusCode, rawA)
	}
}

func TestAcademyTrainingRecordAndExportByDepartment(t *testing.T) {
	a := newAcademyEnv(t, true, withOffices)
	owner := a.register("owner-ac5@example.com", "AC5")
	a.owner = owner
	ana := a.member(owner, "ana-ac5@example.com", auth.RoleMember)   // leads Ventas
	luis := a.member(owner, "luis-ac5@example.com", auth.RoleMember) // in Ventas
	marta := a.member(owner, "marta-ac5@example.com", auth.RoleMember)
	anaID, luisID, martaID := a.userID(ana), a.userID(luis), a.userID(marta)
	ventas := a.json("POST", api1+"/org/departments", owner.AccessToken, map[string]any{"name": "Ventas", "head": map[string]any{"kind": "person", "id": anaID}}, 201)["id"].(string)
	legal := a.json("POST", api1+"/org/departments", owner.AccessToken, map[string]any{"name": "Legal", "head": map[string]any{"kind": "person", "id": martaID}}, 201)["id"].(string)
	a.json("PUT", api1+"/org/people/"+luisID, owner.AccessToken, map[string]any{"department_id": ventas}, 200)
	a.json("POST", api1+"/offices", owner.AccessToken, map[string]any{"department_id": ventas, "visibility": "open"}, 201)
	a.json("POST", api1+"/offices", owner.AccessToken, map[string]any{"department_id": legal, "visibility": "open"}, 201)

	// without a session: 401; with units missing: 409
	if c := a.status("POST", ac+"/training/complete", "", map[string]any{}); c != 401 {
		t.Fatalf("anonymous = %d", c)
	}
	a.json("POST", ac+"/training/complete", luis, map[string]any{}, 409)
	me := a.json("GET", ac+"/me", luis, nil, 200)
	if tr := me["training"].(map[string]any); tr["status"] != "none" || tr["module"] != "empleado" || tr["version"].(float64) < 1 {
		t.Fatalf("training before: %v", tr)
	}
	for _, u := range []string{"primeros-pasos/u1", "primeros-pasos/u2", "primeros-pasos/u3", "tu-agente/u1", "tu-agente/u2", "tu-agente/u3", "aprobaciones/u1", "aprobaciones/u2", "aprobaciones/u3"} {
		a.json("PUT", ac+"/progress", luis, map[string]any{"unit": "empleado/" + u, "done": true}, 204)
	}
	done := a.json("POST", ac+"/training/complete", luis, map[string]any{}, 200)
	if done["status"] != "completed" || done["completed_at"] != a.clock().Format(time.RFC3339Nano) {
		t.Fatalf("complete: %v", done)
	}
	a.json("POST", ac+"/training/complete", luis, map[string]any{}, 200) // idempotent
	if tr := a.json("GET", ac+"/me", luis, nil, 200)["training"].(map[string]any); tr["status"] != "completed" {
		t.Fatalf("training after: %v", tr)
	}

	// the export: the owner sees everybody, a lead only their department, an employee gets 403
	csvOf := func(tok string) (int, string, string) {
		resp, raw := a.do("GET", ac+"/team/training.csv", tok, nil, nil)
		return resp.StatusCode, resp.Header.Get("Content-Disposition"), string(raw)
	}
	code, disp, all := csvOf(owner.AccessToken)
	if code != 200 || !strings.Contains(disp, "attachment") || !strings.HasPrefix(all, "\xEF\xBB\xBFDepartamento,Nombre,Correo,") ||
		!strings.Contains(all, "Ventas,") || !strings.Contains(all, "luis-ac5@example.com,empleado,") || !strings.Contains(all, "Formación completada") ||
		!strings.Contains(all, "marta-ac5@example.com") || !strings.Contains(all, "Sin completar") {
		t.Fatalf("owner csv = %d %q", code, all)
	}
	code, _, mine := csvOf(ana)
	if code != 200 || !strings.Contains(mine, "luis-ac5@example.com") || strings.Contains(mine, "marta-ac5@example.com") {
		t.Fatalf("lead csv = %d %q", code, mine)
	}
	if code, _, _ := csvOf(luis); code != 403 {
		t.Fatalf("employee csv = %d", code)
	}
	if code, _, _ := csvOf(""); code != 401 {
		t.Fatalf("anonymous csv = %d", code)
	}
	// the JSON of Mi equipo carries the record too
	for _, r := range a.json("GET", ac+"/team", owner.AccessToken, nil, 200)["rows"].([]any) {
		m := r.(map[string]any)
		if m["user_id"] == luisID && m["training"].(map[string]any)["status"] != "completed" {
			t.Fatalf("luis in Mi equipo: %v", m)
		}
	}
}
