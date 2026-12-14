package api_test

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/feedback"
)

func feedbackEnv(t *testing.T) (*officeApprovals, feedback.Store, string) {
	t.Helper()
	fb := feedback.NewMemStore()
	p := newOfficeApprovals(t, func(o *opts) {
		o.rehearsal = true
		o.deps = func(d *api.Deps) {
			employeeTestDeps(fakeRuntime{})(d)
			d.Feedback = fb
		}
	})
	listing := p.e.json("GET", api1+"/offices", p.owner.AccessToken, nil, 200)
	var legalID string
	for _, x := range listing["offices"].([]any) {
		if o := x.(map[string]any); o["name"] == "Legal" {
			legalID = o["id"].(string)
		}
	}
	if legalID == "" {
		t.Fatal("no Legal office")
	}
	return p, fb, legalID
}

// say writes to an agent and returns the id of the agent's answer and of the question it answers.
func (p *officeApprovals) say(token, agent, text string) (answer, question string) {
	p.e.t.Helper()
	conv := "agent:" + agent
	n := len(p.e.convMessages(token, conv))
	if c := p.e.status("POST", api1+"/messages", token, map[string]string{"conversation": conv, "text": text}); c != 202 {
		p.e.t.Fatalf("post = %d", c)
	}
	waitFor(p.e.t, func() bool { return len(p.e.convMessages(token, conv)) >= n+2 })
	ms := p.e.convMessages(token, conv)
	for i := len(ms) - 1; i >= 0; i-- {
		if ms[i].From == agent {
			answer = ms[i].ID
		}
		if ms[i].From == "user" && ms[i].Text == text {
			question = ms[i].ID
		}
	}
	if answer == "" || question == "" {
		p.e.t.Fatalf("no answer to %q: %+v", text, ms)
	}
	return answer, question
}

func fbPath(conv, msg string) string {
	return api1 + "/conversations/" + conv + "/messages/" + msg + "/feedback"
}

func TestFeedbackVoteChangeRemoveAndPrivacy(t *testing.T) {
	p, _, _ := feedbackEnv(t)
	e := p.e
	luis := e.member(p.owner, "luis-fb@example.com", auth.RoleMember)
	ans, question := p.say(p.ana, "legal", "¿Qué dice la cláusula 4?")

	// up, then down with a reason (the same vote changes), then it is mine and only mine
	up := e.json("PUT", fbPath("agent:legal", ans), p.ana, map[string]string{"value": "up"}, 200)
	down := e.json("PUT", fbPath("agent:legal", ans), p.ana, map[string]string{"value": "down", "reason": "incorrect", "comment": "  citó\n otro artículo "}, 200)
	if down["id"] != up["id"] || down["value"] != "down" || down["comment"] != "citó otro artículo" {
		t.Fatalf("a second vote must change the first: %v -> %v", up, down)
	}
	mine := e.json("GET", api1+"/conversations/agent:legal/feedback", p.ana, nil, 200)["votes"].([]any)
	if len(mine) != 1 || mine[0].(map[string]any)["value"] != "down" || mine[0].(map[string]any)["reason"] != "incorrect" {
		t.Fatalf("mine: %v", mine)
	}
	if other := e.json("GET", api1+"/conversations/agent:legal/feedback", luis, nil, 200)["votes"].([]any); len(other) != 0 {
		t.Fatalf("somebody else's votes leaked: %v", other)
	}
	// somebody else's thread has no such message: 404, never a vote on what one cannot read
	if c := e.status("PUT", fbPath("agent:legal", ans), luis, map[string]string{"value": "up"}); c != 404 {
		t.Fatalf("luis votes on ana's answer = %d", c)
	}
	// bad requests
	if c := e.status("PUT", fbPath("agent:legal", ans), p.ana, map[string]string{"value": "meh"}); c != 400 {
		t.Fatalf("bad value = %d", c)
	}
	if c := e.status("PUT", fbPath("agent:legal", ans), p.ana, map[string]string{"value": "down", "reason": "porque sí"}); c != 400 {
		t.Fatalf("unknown reason = %d", c)
	}
	if c := e.status("PUT", fbPath("agent:legal", question), p.ana, map[string]string{"value": "up"}); c != 400 {
		t.Fatalf("a vote on one's own question = %d", c)
	}
	if c := e.status("PUT", fbPath("agent:legal", "nope"), p.ana, map[string]string{"value": "up"}); c != 404 {
		t.Fatalf("a missing message = %d", c)
	}
	// a private office: its agents' chats answer 404 to those outside, admins included
	for name, tok := range map[string]string{"ana": p.ana, "beto": p.beto, "owner": p.owner.AccessToken} {
		if c := e.status("PUT", fbPath("agent:hr", "m1"), tok, map[string]string{"value": "up"}); c != 404 && name != "owner" {
			t.Fatalf("%s votes in the private office's chat = %d", name, c)
		}
	}
	// removing is idempotent
	if c := e.status("DELETE", fbPath("agent:legal", ans), p.ana, nil); c != 204 {
		t.Fatalf("delete = %d", c)
	}
	if c := e.status("DELETE", fbPath("agent:legal", ans), p.ana, nil); c != 204 {
		t.Fatalf("second delete = %d", c)
	}
	if mine := e.json("GET", api1+"/conversations/agent:legal/feedback", p.ana, nil, 200)["votes"].([]any); len(mine) != 0 {
		t.Fatalf("after delete: %v", mine)
	}
}

func TestFeedbackUtilityForLeadAndDirectionWithCase(t *testing.T) {
	p, fb, legalID := feedbackEnv(t)
	e := p.e
	luis := e.member(p.owner, "luis2-fb@example.com", auth.RoleMember)
	a1, _ := p.say(p.ana, "legal", "Resume el contrato de alquiler")
	a2, _ := p.say(p.beto, "legal", "¿Plazo del preaviso?")
	e.json("PUT", fbPath("agent:legal", a1), p.ana, map[string]string{"value": "down", "reason": "incomplete", "comment": "faltó la fianza"}, 200)
	e.json("PUT", fbPath("agent:legal", a2), p.beto, map[string]string{"value": "up"}, 200)
	// a vote in the private office, seeded: only its numbers may travel
	privID := ""
	for _, x := range e.json("GET", api1+"/offices", p.owner.AccessToken, nil, 200)["offices"].([]any) {
		if o := x.(map[string]any); o["name"] == "Privada" {
			privID = o["id"].(string)
		}
	}
	now := time.Now().UTC()
	if _, err := fb.Put(context.Background(), p.org, feedback.Vote{ID: "fb_priv", MessageID: "mx", ConversationID: "agent:hr", AgentID: "hr", OfficeID: privID,
		UserID: "somebody", Value: feedback.Down, Reason: feedback.ReasonOther, Comment: "secreto de RR. HH.", Prompt: "pregunta privada", CreatedAt: now, UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}

	// the agent's utility: its lead (Ana, a plain member) and direction; a colleague is refused
	u := e.json("GET", api1+"/agents/legal/feedback", p.ana, nil, 200)
	ut := u["utility"].(map[string]any)
	if ut["votes"].(float64) != 2 || ut["up"].(float64) != 1 || ut["down"].(float64) != 1 || ut["useful_pct"].(float64) != 50 {
		t.Fatalf("utility: %v", ut)
	}
	if rs := ut["reasons"].([]any); len(rs) != 1 || rs[0].(map[string]any)["reason"] != "incomplete" {
		t.Fatalf("reasons: %v", rs)
	}
	items := u["items"].([]any)
	if len(items) != 1 || items[0].(map[string]any)["comment"] != "faltó la fianza" || items[0].(map[string]any)["convertible"] != true {
		t.Fatalf("items: %v", items)
	}
	if c := e.status("GET", api1+"/agents/legal/feedback", luis, nil); c != 403 {
		t.Fatalf("a colleague reads the utility = %d", c)
	}
	if e.json("GET", api1+"/agents/legal/feedback", p.beto, nil, 200)["can_see_comments"] != true {
		t.Fatal("direction must read the comments of an open office")
	}
	// the private office: its lead reads comments, an admin outside does not even see the agent
	if c := e.status("GET", api1+"/agents/hr/feedback", p.beto, nil); c != 404 {
		t.Fatalf("admin outside a private office = %d", c)
	}
	hr := e.json("GET", api1+"/agents/hr/feedback", p.carla, nil, 200)
	if len(hr["items"].([]any)) != 1 || hr["can_see_comments"] != true {
		t.Fatalf("the private office's lead: %v", hr)
	}

	// per department: a lead sees hers, a plain member none, direction all with the numbers of the private one too
	deps := func(token string) map[string]map[string]any {
		out := map[string]map[string]any{}
		for _, x := range e.json("GET", api1+"/feedback/departments", token, nil, 200)["departments"].([]any) {
			d := x.(map[string]any)
			out[d["office_id"].(string)] = d
		}
		return out
	}
	if d := deps(p.ana); len(d) != 1 || d[legalID]["votes"].(float64) != 2 {
		t.Fatalf("ana's departments: %v", d)
	}
	if d := deps(luis); len(d) != 0 {
		t.Fatalf("a plain member sees departments: %v", d)
	}
	all := deps(p.owner.AccessToken)
	if all[privID]["votes"].(float64) != 1 || all[privID]["useful_pct"].(float64) != 0 || len(all) < 4 {
		t.Fatalf("direction: %v", all)
	}
	// the direction panel carries it as one more figure, still without any comment
	resp, raw := e.do("GET", api1+"/direction/departments", p.owner.AccessToken, nil, nil)
	if resp.StatusCode != 200 || !strings.Contains(string(raw), `"utility"`) || strings.Contains(string(raw), "secreto de RR. HH.") || strings.Contains(string(raw), "faltó la fianza") {
		t.Fatalf("direction panel = %d %s", resp.StatusCode, raw)
	}

	// a down vote with a reason becomes a case of the employee test, once, by the lead only
	itemID := items[0].(map[string]any)["id"].(string)
	base := api1 + "/agents/legal/feedback/" + itemID + "/case"
	if c := e.status("POST", base, luis, nil); c != 403 {
		t.Fatalf("a colleague converts = %d", c)
	}
	c := e.json("POST", base, p.ana, nil, 201)
	if c["prompt"] != "Resume el contrato de alquiler" || c["must_not"] != "faltó la fianza" {
		t.Fatalf("case: %v", c)
	}
	if got := e.json("GET", api1+"/agents/legal/employee-test", p.ana, nil, 200)["cases"].([]any); len(got) != 1 {
		t.Fatalf("cases of the agent: %v", got)
	}
	if s := e.status("POST", base, p.ana, nil); s != 409 {
		t.Fatalf("converting twice = %d", s)
	}
	if it := e.json("GET", api1+"/agents/legal/feedback", p.ana, nil, 200)["items"].([]any)[0].(map[string]any); it["convertible"] != false || it["case_id"] == "" {
		t.Fatalf("item after converting: %v", it)
	}
	// the other office's vote cannot be converted through an agent of this one
	if s := e.status("POST", api1+"/agents/legal/feedback/fb_priv/case", p.ana, nil); s != 404 {
		t.Fatalf("a vote of another agent = %d", s)
	}
}
