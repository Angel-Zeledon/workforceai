package api_test

import (
	"context"
	"sync"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/evalcenter"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/promotion"
)

// ---- fakes of the runtime side of the evaluation center ----

type almOrch struct {
	mu        sync.Mutex
	rehearsal []bool
	prompts   []string
	reqs      map[string]domain.Request
	tasks     map[string][]domain.Task
	answer    func(string) string
}

func (f *almOrch) SubmitPlan(ctx context.Context, text string, plan application.PlanResponse) (string, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	id := "almreq-" + string(rune('a'+len(f.reqs)))
	f.rehearsal = append(f.rehearsal, application.RehearsalFrom(ctx))
	f.prompts = append(f.prompts, plan.Tasks[0].Description)
	f.reqs[id] = domain.Request{ID: id, Text: text, Status: domain.RequestDone}
	f.tasks[id] = []domain.Task{{ID: "t" + id, RequestID: id, AgentID: plan.Tasks[0].AgentID, Status: domain.TaskDone,
		Output: &domain.StructuredOutput{Summary: f.answer(plan.Tasks[0].Description)}}}
	return id, nil
}

func (f *almOrch) detail(_ context.Context, id string) (domain.Request, []domain.Task, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.reqs[id], f.tasks[id], nil
}

type almRehearsal struct{}

func (almRehearsal) List(context.Context, domain.RehearsalQuery) ([]domain.RehearsalAction, error) {
	return nil, nil
}

type almRuntime struct{}

func (almRuntime) RunTask(context.Context, application.RunTaskRequest) (application.RunTaskResponse, error) {
	return application.RunTaskResponse{Output: domain.StructuredOutput{Summary: "PASS: bien."}}, nil
}

type almEnv struct {
	*histEnv
	orch  *almOrch
	evals *evalcenter.Service
	prom  *promotion.Service
}

func newALMEnv(t *testing.T) *almEnv {
	t.Helper()
	a := &almEnv{orch: &almOrch{reqs: map[string]domain.Request{}, tasks: map[string][]domain.Task{}, answer: func(string) string { return "El plazo es de 30 días." }}}
	a.histEnv = newHistEnv(t, func(d *api.Deps) {
		off := d.Offices
		d.Permissions.IsTeamLead = func(ctx context.Context, org, user, agent string) bool {
			m, err := off.Model(ctx, org)
			id := m.Agent(agent).OfficeID
			return err == nil && id != offices.GeneralID && m.IsLead(user, id)
		}
		scope := api.ALMScope(*d)
		versions := api.ALMVersions(d.History)
		es, ps := evalcenter.NewMemStore(), promotion.NewMemStore()
		a.prom = promotion.New(promotion.Config{Store: ps, Evals: es, Versions: versions, Scope: scope, OfficeChain: api.ALMOfficeChain(*d),
			ConnectionOffice: api.ALMConnectionOffice(*d), OrgID: d.Cfg.OrgID})
		a.evals = evalcenter.New(evalcenter.Config{Store: es, Orch: a.orch, Rehearsal: almRehearsal{}, Runtime: almRuntime{}, Detail: a.orch.detail, OrgID: d.Cfg.OrgID,
			Agent: func(ctx context.Context, org, id string) (domain.Agent, error) { return d.Store.GetAgent(ctx, org, id) },
			Scope: scope,
			Snapshot: func(ctx context.Context, org, id, actor string) (int, string, error) {
				v, err := versions.Current(ctx, org, id, actor)
				return v.Version, v.Hash, err
			},
			LiveHash: versions.Live, Reader: api.ALMReader, Referenced: a.prom.SetRequired})
		d.EvalCenter, d.Promotion = a.evals, a.prom
	})
	return a
}

func (a *almEnv) office(name string) string {
	for _, x := range a.e.json("GET", api1+"/offices", a.owner.AccessToken, nil, 200)["offices"].([]any) {
		if o := x.(map[string]any); o["name"] == name {
			return o["id"].(string)
		}
	}
	a.e.t.Fatalf("office %q not found", name)
	return ""
}

func (a *almEnv) wait() { a.evals.Wait() }

func set(office string, facts ...string) map[string]any {
	return map[string]any{"office_id": office, "name": "Plazos", "cases": []map[string]any{{"title": "plazo", "prompt": "¿Cuál es el plazo de pago?", "facts": facts}}}
}

func code(m map[string]any) string { s, _ := m["code"].(string); return s }
