package api_test

import (
	"context"
	"encoding/json"
	"strings"
	"sync"
	"testing"
	"unicode"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/desk"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
)

// deskRuntime is a runtime with a chat: it answers a «Ventanilla» request from its first passage, or says «pass it on»
// when the question contains "escalar". It keeps every request it received to prove what the agent was handed.
type deskRuntime struct {
	fakeRuntime
	mu   sync.Mutex
	seen []application.ChatReplyRequest
}

func (d *deskRuntime) Route(context.Context, application.RouteRequest) (application.RouteResponse, error) {
	return application.RouteResponse{}, nil
}

func (d *deskRuntime) ChatReply(_ context.Context, in application.ChatReplyRequest) (application.ChatReplyResponse, error) {
	d.mu.Lock()
	d.seen = append(d.seen, in)
	d.mu.Unlock()
	if in.Desk == nil || len(in.Desk.Passages) == 0 || strings.Contains(in.Text, "escalar") {
		return application.ChatReplyResponse{Escalate: true, Usage: application.Usage{Model: "test"}}, nil
	}
	// like a careful model: it answers only from a passage that shares a real word with the question
	var p application.DeskPassage
	for _, c := range in.Desk.Passages {
		for _, w := range strings.FieldsFunc(strings.ToLower(in.Text), func(r rune) bool { return !unicode.IsLetter(r) }) {
			if len([]rune(w)) >= 6 && p.Doc == "" && strings.Contains(" "+strings.ToLower(strings.NewReplacer(".", " ", ",", " ").Replace(c.Text))+" ", " "+w+" ") {
				p = c
			}
		}
	}
	if p.Doc == "" {
		return application.ChatReplyResponse{Escalate: true, Usage: application.Usage{Model: "test"}}, nil
	}
	return application.ChatReplyResponse{Text: "Según el documento: " + p.Text[:20], Cites: []string{p.Doc, "Documento inventado.pdf"}, Usage: application.Usage{Model: "test"}}, nil
}

func deskItems(e *env, tok string) []map[string]any {
	var out []map[string]any
	for _, x := range e.json("GET", api1+"/needs-you", tok, nil, 200)["items"].([]any) {
		if it := x.(map[string]any); it["kind"] == "desk" {
			out = append(out, it)
		}
	}
	return out
}

// The department help desk: an outsider asks and gets an answer that cites only published documents; what the
// department did not publish never reaches the agent; a question the documents do not answer (or a sensitive one)
// waits for a person of the department in «Te necesitan», and the person's answer reaches the asker; a private
// department answers 404 to outsiders and a desk that is off is not listed.
func TestDeskFlow(t *testing.T) {
	rt := &deskRuntime{}
	var dr *drive.Service
	var audited []string
	p := newPrivateWork(t, func(o *opts) {
		o.drive, o.runtime = true, rt
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			dr = d.Drive
			lib := api.NewDeskLibrary(d.Drive)
			d.Desk = &desk.Service{Store: desk.NewMemStore(), Library: lib, Answerer: api.NewDeskAnswerer(d.Orch),
				Audit: func(c context.Context, org, actor, action, entity, id string, det map[string]any) {
					audited = append(audited, action)
					d.Rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: entity, EntityID: id, Details: det})
				}}
			d.DeskLibrary = lib
		}
	})
	e, owner := p.e, p.owner.AccessToken
	ana, beto := p.ana, p.beto // ana leads Legal; beto is an admin outside the private department
	emp := e.member(p.owner, "emp-desk@example.com", auth.RoleMember)
	other := e.member(p.owner, "other-desk@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(other), owner, map[string]any{"role": "member"}, 200)
	dep := api1 + "/offices/" + p.dep + "/desk"

	// the drive of the department: one published folder with a policy, one private folder with a case file
	ctx := application.WithOrg(context.Background(), p.owner.OrgID)
	root, err := dr.OfficeFolder(ctx, p.dep)
	if err != nil {
		t.Fatal(err)
	}
	put := func(path, text string) {
		t.Helper()
		if _, err := dr.Mkdir(ctx, drive.System(), path[:strings.LastIndex(path, "/")]); err != nil && !strings.Contains(err.Error(), "exist") {
			t.Fatal(err)
		}
		if _, err := dr.Write(ctx, drive.System(), drive.WriteInput{Path: path, Data: []byte(text), Source: "test"}); err != nil {
			t.Fatal(err)
		}
	}
	put(root.Path+"/"+desk.PublishedFolder+"/Guia de NDA.txt", "Guia de NDA. Un acuerdo de confidencialidad mutuo estandar puede firmarse sin revision de Legal si dura menos de dos anios.")
	put(root.Path+"/Casos/Demanda confidencial.txt", "Caso Perez: la demanda confidencial reclama un millon. Estrategia secreta del despacho.")

	// the desk is off: nobody sees a door, asking answers like a department that has none
	if got := e.list(api1+"/desk/departments", emp); len(got) != 0 {
		t.Fatalf("a desk that is off is not listed: %v", got)
	}
	e.json("POST", api1+"/desk/questions", emp, map[string]any{"office_id": p.dep, "text": "¿puedo firmar un NDA?"}, 404)
	e.json("GET", dep, emp, nil, 404)  // a private department answers like a missing one
	e.json("PUT", dep, emp, map[string]any{"enabled": true, "agent_id": "legal"}, 404)
	e.json("GET", api1+"/offices/"+p.dep+"/desk/questions", emp, nil, 404)

	// who configures: the responsible and the direction; an agent of another department cannot answer
	e.json("PUT", dep, ana, map[string]any{"enabled": true, "agent_id": "sales"}, 400)
	e.json("PUT", dep, ana, map[string]any{"enabled": true}, 400)
	e.json("PUT", dep, ana, map[string]any{"enabled": true, "agent_id": "legal", "paths": []string{"/Offices/Otro/x.txt"}}, 400)
	got := e.json("PUT", dep, ana, map[string]any{"enabled": true, "agent_id": "legal"}, 200)
	if got["enabled"] != true || got["agent_id"] != "legal" {
		t.Fatalf("settings: %v", got)
	}
	if v := e.json("GET", dep, beto, nil, 200); v["can_manage"] != true || v["can_answer"] != false {
		t.Fatalf("the direction manages a private desk but does not work its questions: %v", v)
	}
	doors := e.list(api1+"/desk/departments", emp)
	if len(doors) != 1 || doors[0]["office_id"] != p.dep || len(doors[0]) > 3 {
		t.Fatalf("one door, nothing of what is inside: %v", doors)
	}

	// an outsider asks: the answer cites the published document only (the invented citation is dropped)
	q := e.json("POST", api1+"/desk/questions", emp, map[string]any{"office_id": p.dep, "text": "¿Puedo firmar este acuerdo de confidencialidad NDA mutuo?"}, 200)
	if q["status"] != desk.StatusAnsweredAgent || q["answer"] == "" {
		t.Fatalf("answer: %v", q)
	}
	if c := q["cites"].([]any); len(c) != 1 || c[0] != "Guia de NDA.txt" {
		t.Fatalf("cites: %v", c)
	}
	for _, k := range []string{"asker_id", "asker_name", "agent_id", "path"} {
		if _, has := q[k]; has {
			t.Fatalf("the asker must not receive %q: %v", k, q)
		}
	}
	// what the agent received: only the published passages, no history, no memory, no roster
	rt.mu.Lock()
	in := rt.seen[len(rt.seen)-1]
	rt.mu.Unlock()
	raw, _ := json.Marshal(in)
	if in.Desk == nil || len(in.History) != 0 || len(in.Recalled) != 0 || len(in.Agents) != 0 || in.HouseRules != nil {
		t.Fatalf("the agent got more than the question and the passages: %s", raw)
	}
	for _, bad := range []string{"Demanda confidencial", "Estrategia secreta", "millon", "Perez"} {
		if strings.Contains(string(raw), bad) {
			t.Fatalf("an unpublished document reached the agent (%q): %s", bad, raw)
		}
	}

	// a question only the private file could answer: it is never used, the question goes to a person
	esc := e.json("POST", api1+"/desk/questions", emp, map[string]any{"office_id": p.dep, "text": "¿Qué estrategia tiene el caso Perez en la demanda confidencial?"}, 200)
	if esc["status"] != desk.StatusEscalated || esc["answer"] != nil {
		t.Fatalf("an unpublished document must not answer: %v", esc)
	}
	rt.mu.Lock()
	all, _ := json.Marshal(rt.seen)
	rt.mu.Unlock()
	for _, bad := range []string{"Demanda confidencial", "Estrategia secreta", "millon"} {
		if strings.Contains(string(all), bad) {
			t.Fatalf("an unpublished document reached the agent (%q)", bad)
		}
	}
	// published by selection it becomes usable; taking it back removes it again
	private := root.Path + "/Casos/Demanda confidencial.txt"
	e.json("PUT", dep, ana, map[string]any{"enabled": true, "agent_id": "legal", "paths": []string{private}}, 200)
	sel := e.json("POST", api1+"/desk/questions", emp, map[string]any{"office_id": p.dep, "text": "¿Cuánto reclama la demanda confidencial del caso Perez?"}, 200)
	if sel["status"] != desk.StatusAnsweredAgent || sel["cites"].([]any)[0] != "Demanda confidencial.txt" {
		t.Fatalf("published by selection: %v", sel)
	}
	e.json("PUT", dep, ana, map[string]any{"enabled": true, "agent_id": "legal", "paths": []string{}}, 200)

	// sensitive: the agent is not asked; it waits for a person
	calls := len(rt.seen)
	sens := e.json("POST", api1+"/desk/questions", emp, map[string]any{"office_id": p.dep, "text": "Quiero hacer una denuncia por acoso"}, 200)
	if sens["status"] != desk.StatusEscalated || sens["reason"] != desk.ReasonSensitive || len(rt.seen) != calls {
		t.Fatalf("sensitive: %v", sens)
	}

	// the agent does not know: passed to a person. It lands in the leader's list (and the direction's? no: the
	// department has a leader), not in the asker's or in other people's
	unk := e.json("POST", api1+"/desk/questions", other, map[string]any{"office_id": p.dep, "text": "¿Debemos escalar este NDA de tres años con firma electrónica?"}, 200)
	if unk["status"] != desk.StatusEscalated {
		t.Fatalf("escalated: %v", unk)
	}
	if n := len(deskItems(e, ana)); n != 3 { // the private-file question, the sensitive one and this one
		t.Fatalf("the leader's list: %d", n)
	}
	if n := len(deskItems(e, owner)) + len(deskItems(e, beto)) + len(deskItems(e, emp)); n != 0 {
		t.Fatalf("nobody else is asked: %d", n)
	}
	for _, it := range deskItems(e, ana) {
		if !strings.HasSuffix(it["target"].(string), "?tab=desk") || it["office_id"] != p.dep {
			t.Fatalf("item: %v", it)
		}
	}

	// the department sees the questions with who asked; the direction outside the private department does not
	qs := e.list(api1+"/offices/"+p.dep+"/desk/questions", ana)
	if len(qs) != 5 || qs[0]["asker_name"] == "" {
		t.Fatalf("questions with who asked: %v", qs)
	}
	e.json("GET", api1+"/offices/"+p.dep+"/desk/questions", beto, nil, 404)
	e.json("POST", api1+"/offices/"+p.dep+"/desk/questions/"+unk["id"].(string)+"/answer", beto, map[string]any{"text": "x"}, 404)
	e.json("POST", api1+"/offices/"+p.dep+"/desk/questions/"+unk["id"].(string)+"/answer", emp, map[string]any{"text": "x"}, 404)

	// a person of the department answers; the asker gets it; another asker's question is never in their list
	e.json("POST", api1+"/offices/"+p.dep+"/desk/questions/"+unk["id"].(string)+"/answer", ana, map[string]any{"text": ""}, 400)
	ans := e.json("POST", api1+"/offices/"+p.dep+"/desk/questions/"+unk["id"].(string)+"/answer", ana, map[string]any{"text": "Sí, pero pasa por Legal."}, 200)
	if ans["status"] != desk.StatusAnsweredPerson {
		t.Fatalf("answered: %v", ans)
	}
	e.json("POST", api1+"/offices/"+p.dep+"/desk/questions/"+unk["id"].(string)+"/answer", ana, map[string]any{"text": "otra vez"}, 400)
	mine := e.list(api1+"/desk/questions/mine", other)
	if len(mine) != 1 || mine[0]["status"] != desk.StatusAnsweredPerson || mine[0]["answer"] != "Sí, pero pasa por Legal." {
		t.Fatalf("the asker gets the person's answer: %v", mine)
	}
	if n := len(e.list(api1+"/desk/questions/mine", emp)); n != 4 {
		t.Fatalf("emp's own questions only: %d", n)
	}
	if n := len(deskItems(e, ana)); n != 2 {
		t.Fatalf("answered ones leave the list: %d", n)
	}

	// marking an answer as wrong (the leader), only the agent's answers
	e.json("POST", api1+"/offices/"+p.dep+"/desk/questions/"+q["id"].(string)+"/wrong", emp, map[string]any{"note": "x"}, 404)
	w := e.json("POST", api1+"/offices/"+p.dep+"/desk/questions/"+q["id"].(string)+"/wrong", ana, map[string]any{"note": "Hay que consultar a Legal siempre."}, 200)
	if w["wrong"] != true {
		t.Fatalf("wrong: %v", w)
	}
	e.json("POST", api1+"/offices/"+p.dep+"/desk/questions/"+unk["id"].(string)+"/wrong", ana, map[string]any{"note": "x"}, 400)

	// rate limit per person; another person is not affected
	var last map[string]any
	for i := 0; i < desk.PerHour; i++ {
		resp, raw := e.do("POST", api1+"/desk/questions", emp, map[string]any{"office_id": p.dep, "text": "¿Puedo firmar un NDA mutuo?"}, nil)
		if resp.StatusCode == 429 {
			_ = json.Unmarshal(raw, &last)
			break
		}
	}
	if last["code"] != "desk_rate_limited" {
		t.Fatalf("rate limit: %v", last)
	}
	e.json("POST", api1+"/desk/questions", other, map[string]any{"office_id": p.dep, "text": "¿Puedo firmar un NDA mutuo?"}, 200)

	// the audit trail: asked, answered by the agent, passed on, answered by a person, marked as wrong
	for _, want := range []string{"desk.settings_changed", "desk.question_asked", "desk.answered_by_agent", "desk.escalated", "desk.answered_by_person", "desk.marked_wrong"} {
		found := false
		for _, a := range audited {
			found = found || a == want
		}
		if !found {
			t.Fatalf("missing audit %q in %v", want, audited)
		}
	}

	// the same from the chat box: /ventanilla <departamento> <pregunta> (the usage hint asks nothing)
	cmd := func(text string) (int, string) {
		return p.cmdRaw(emp, map[string]any{"command": "desk", "args": map[string]any{"text": text}, "context": map[string]any{"surface": "office"}})
	}
	if code, body := cmd("Legal"); code != 200 || !strings.Contains(body, "Legal") {
		t.Fatalf("the usage hint lists the open desks: %d %s", code, body)
	}
	before := len(e.list(api1+"/desk/questions/mine", emp))
	if code, body := cmd("Legal ¿Puedo firmar este acuerdo de confidencialidad NDA mutuo?"); code != 200 && code != 429 {
		t.Fatalf("the command asks the desk: %d %s", code, body)
	} else if code == 200 && len(e.list(api1+"/desk/questions/mine", emp)) != before+1 {
		t.Fatalf("the command's question is among mine: %s", body)
	}

	// turning it off hides it again
	e.json("PUT", dep, ana, map[string]any{"enabled": false, "agent_id": "legal"}, 200)
	if got := e.list(api1+"/desk/departments", emp); len(got) != 0 {
		t.Fatalf("off again: %v", got)
	}
	e.json("POST", api1+"/desk/questions", emp, map[string]any{"office_id": p.dep, "text": "hola"}, 404)
	e.json("POST", api1+"/desk/questions", emp, map[string]any{"office_id": "no-such-office", "text": "hola"}, 404)
}
