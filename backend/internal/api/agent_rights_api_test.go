package api_test

import (
	"testing"

	"aiworkforce/backend/internal/auth"
)

// P11: the single-agent write routes follow the same rule as GET /agents/{id}/config and the bulk change. The
// direction edits everything; the leader of the agent's department edits tone, instructions and skills, and only
// LOWERS the autonomy level and the monthly spend; a leader of another department and an employee never.
func TestAgentWriteRoutesFollowTheLeaderRule(t *testing.T) {
	b := newBulkEnv(t)
	owner, ana, beto := b.owner.AccessToken, b.ana, b.beto
	employee := b.e.member(b.owner, "emp-rights@example.com", auth.RoleMember)
	// an analyst in Legal (ana leads it): its ceiling is above the seed agents', so raising is possible
	hired := b.e.json("POST", api1+"/agents/from-template", owner, map[string]any{"template_id": "analyst", "office_id": b.legal}, 201)["agent"].(map[string]any)["id"].(string)
	b.bulk(owner, []string{hired}, map[string]any{"level": "ask_all"}, false)
	ag := api1 + "/agents/" + hired
	other := api1 + "/agents/accounting" // Finanzas: ana does not lead it

	// tone, instructions: the leader of the department yes
	b.e.json("PUT", ag+"/tone", ana, map[string]string{"tone": "ar"}, 200)
	eq(t, "tone", b.tone(hired), "ar")
	b.e.json("PUT", ag+"/profile", ana, map[string]any{"instructions": "Cita siempre la cláusula."}, 200)
	// skills: assign and remove a starter skill
	sk := b.starterSkills(owner)
	if len(sk) == 0 {
		t.Fatal("no starter skills")
	}
	b.e.json("PUT", ag+"/skills/"+sk[0], ana, nil, 200)
	b.e.json("DELETE", ag+"/skills/"+sk[0], ana, nil, 200)

	// level and spend: down yes, up or remove no (403 lower_only)
	b.e.json("PUT", ag+"/permissions/level", ana, map[string]string{"level": "suggest"}, 200)
	eq(t, "lowered", b.level(hired, owner), "suggest")
	if got := b.e.json("PUT", ag+"/permissions/level", ana, map[string]string{"level": "important"}, 403); got["code"] != "lower_only" {
		t.Fatalf("raise level: %v", got)
	}
	eq(t, "still lowered", b.level(hired, owner), "suggest")
	b.e.json("PUT", ag+"/budget", ana, map[string]any{"monthly_budget_usd": 50}, 200)
	eq(t, "cap set where there was none", b.cap(hired), 50.0)
	b.e.json("PUT", ag+"/budget", ana, map[string]any{"monthly_budget_usd": 30}, 200)
	eq(t, "cap lowered", b.cap(hired), 30.0)
	if got := b.e.json("PUT", ag+"/budget", ana, map[string]any{"monthly_budget_usd": 80}, 403); got["code"] != "lower_only" {
		t.Fatalf("raise cap: %v", got)
	}
	if got := b.e.json("PUT", ag+"/budget", ana, map[string]any{"monthly_budget_usd": 0}, 403); got["code"] != "lower_only" {
		t.Fatalf("remove cap: %v", got)
	}
	eq(t, "cap kept", b.cap(hired), 30.0)

	// the leader of another department: no
	for _, c := range []struct {
		method, path string
		body         any
	}{
		{"PUT", other + "/tone", map[string]string{"tone": "ar"}},
		{"PUT", other + "/profile", map[string]any{"instructions": "x"}},
		{"PUT", other + "/permissions/level", map[string]string{"level": "suggest"}},
		{"PUT", other + "/budget", map[string]any{"monthly_budget_usd": 5}},
		{"PUT", other + "/skills/" + sk[0], nil},
	} {
		if code := b.e.status(c.method, c.path, ana, c.body); code != 403 && code != 404 {
			t.Fatalf("leader of another department %s %s = %d", c.method, c.path, code)
		}
	}
	// an employee: no, anywhere
	for _, c := range []struct {
		method, path string
		body         any
	}{
		{"PUT", ag + "/tone", map[string]string{"tone": "ar"}},
		{"PUT", ag + "/profile", map[string]any{"instructions": "x"}},
		{"PUT", ag + "/permissions/level", map[string]string{"level": "suggest"}},
		{"PUT", ag + "/budget", map[string]any{"monthly_budget_usd": 5}},
		{"PUT", ag + "/skills/" + sk[0], nil},
	} {
		if code := b.e.status(c.method, c.path, employee, c.body); code != 403 && code != 404 {
			t.Fatalf("employee %s %s = %d", c.method, c.path, code)
		}
	}
	eq(t, "tone untouched by the employee", b.tone(hired), "ar")

	// the direction does everything: raise the level, raise and remove the cap
	b.e.json("PUT", ag+"/permissions/level", owner, map[string]string{"level": "important"}, 200)
	eq(t, "raised by the direction", b.level(hired, owner), "important")
	b.e.json("PUT", ag+"/budget", owner, map[string]any{"monthly_budget_usd": 90}, 200)
	eq(t, "cap raised by the direction", b.cap(hired), 90.0)
	b.e.json("PUT", ag+"/budget", beto, map[string]any{"monthly_budget_usd": 0}, 200)
	eq(t, "cap removed by an administrator", b.cap(hired), 0.0)
}
