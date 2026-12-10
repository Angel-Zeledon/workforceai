package api

import (
	"context"
	"errors"
	"net/http"
	"sort"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/extagents"
	"aiworkforce/backend/internal/intake"
	"aiworkforce/backend/internal/offices"
)

// External agents (internal/extagents): the agents a corporation built on other platforms, registered in a department so
// they are governed, audited and paid for here («todos sus agentes pasan por nosotros»).
//
//	GET  /external-agents                       the ones the viewer sees (?office_id= narrows to one department)
//	POST /external-agents/discover              {url} read an A2A agent card and return the draft of the registration
//	POST /external-agents                       register one in a department (the leader of it, or the direction)
//	GET  /external-agents/{id}                  the detail: ficha, calls, cost of the month
//	PUT  /external-agents/{id}                  change it (a change of data, actions or endpoint re-opens the review)
//	POST /external-agents/{id}/decision         {approve, note} the ficha (low: leader or direction; medium and high: direction)
//	POST /external-agents/{id}/pause            {paused} pause or resume
//	POST /external-agents/{id}/kill             the kill switch (the leader or the direction)
//	POST /external-agents/{id}/revive           bring a stopped agent back (the direction only)
//	POST /external-agents/{id}/call             {input, skill} a person calls it through us
//	GET  /external-agents/calls/pending         the calls waiting for a person the viewer may decide
//	POST /external-agents/calls/{call}/decision {approve, note}
//
// A department the viewer cannot enter answers 404. The cost per call is set by finance or the direction; a leader may
// only lower the monthly cap. The server decides every right; the screen only presents them. Every change is audited by
// the service.

func (s *server) mountExternalAgents(r chi.Router) {
	if s.ExtAgents == nil {
		return
	}
	read := s.can(auth.PermAgentsRead) // every role holds it; each handler checks who may do what
	r.With(read).Get("/external-agents", s.listExt)
	r.With(read).Post("/external-agents/discover", s.discoverExt)
	r.With(read).Post("/external-agents", s.registerExt)
	r.With(read).Get("/external-agents/calls/pending", s.pendingExtCalls)
	r.With(read).Post("/external-agents/calls/{call}/decision", s.decideExtCall)
	r.With(read).Get("/external-agents/{id}", s.getExt)
	r.With(read).Put("/external-agents/{id}", s.updateExt)
	r.With(read).Post("/external-agents/{id}/decision", s.decideExt)
	r.With(read).Post("/external-agents/{id}/pause", s.pauseExt)
	r.With(read).Post("/external-agents/{id}/kill", s.killExt)
	r.With(read).Post("/external-agents/{id}/revive", s.reviveExt)
	r.With(read).Post("/external-agents/{id}/call", s.callExt)
	s.mountExternalNet(r)
}

func (s *server) extAgentFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, extagents.ErrUnavailable):
		codeErr(w, http.StatusServiceUnavailable, "unavailable", "the secrets vault is not configured")
	default:
		s.intakeFail(w, err) // the errors of extagents are the errors of intake
	}
}

// extModel returns the model of the offices (nil without offices) and the viewer.
func (s *server) extModel(r *http.Request) (*offices.Model, offices.Viewer, error) {
	v := s.viewer(r)
	if s.Offices == nil {
		return nil, v, nil
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	return m, v, err
}

func extSee(m *offices.Model, v offices.Viewer, office string) bool {
	return m == nil || m.CanEnter(v, office) || m.CanAdminister(v, office)
}

func extManage(m *offices.Model, v offices.Viewer, office string) bool {
	if m == nil {
		return v.Admin
	}
	return m.CanManage(v, office)
}

// extFinance: who may set what a call costs: finance, the platform administration and the direction.
func (s *server) extFinance(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasAnyFunction(auth.FuncFinance, auth.FuncPlatform, auth.FuncCompliance, auth.FuncBusiness)
}

// extMayDecide: a registration of a low risk is looked at by the leader of the department or the direction; medium and high
// only by the direction (Cumplimiento / Dirección de negocio).
func (s *server) extMayDecide(r *http.Request, m *offices.Model, v offices.Viewer, a extagents.Agent) bool {
	if s.intakeDirection(r) {
		return true
	}
	return a.Route == intake.RouteLeader && extManage(m, v, a.OfficeID)
}

func extSelf(actor string, a extagents.Agent) bool {
	return a.Status == intake.StatusReview && actor != "" && (actor == a.CreatedBy || actor == a.SubmittedBy)
}

type extOut struct {
	extagents.Agent
	External     bool     `json:"external"`
	OfficeName   string   `json:"office_name"`
	HasSecret    bool     `json:"has_secret"`
	Reasons      []string `json:"reasons"`
	Held         bool     `json:"held"` // it does not take calls right now
	MonthSpend   float64  `json:"month_spend_usd"`
	MonthCalls   int      `json:"month_calls"`
	CanManage    bool     `json:"can_manage"`
	CanDecide    bool     `json:"can_decide"`
	CanRevive    bool     `json:"can_revive"`
	CanSetCost   bool     `json:"can_set_cost"`
	SoleApprove  bool     `json:"sole_approver"`
	PendingCalls int      `json:"pending_calls"`
}

func (s *server) extOutOf(r *http.Request, m *offices.Model, v offices.Viewer, a extagents.Agent, pending int) extOut {
	_, reasons := intake.Assess(a.Data, a.Actions)
	o := extOut{Agent: a, External: true, HasSecret: len(a.Secret) > 0, Reasons: reasons, Held: !a.Working(), PendingCalls: pending}
	if m != nil {
		if of, ok := m.Office(a.OfficeID); ok {
			o.OfficeName = of.Name
		}
	}
	owner := a.OwnerID != "" && a.OwnerID == v.UserID
	o.CanManage = extManage(m, v, a.OfficeID) || owner
	open := extagents.Open(a)
	blocked := extSelf(s.actor(r), a) && !s.intakeSole(r)
	o.CanDecide = open && !blocked && s.extMayDecide(r, m, v, a)
	o.SoleApprove = o.CanDecide && extSelf(s.actor(r), a)
	o.CanRevive = s.intakeDirection(r)
	o.CanSetCost = s.extFinance(r)
	if sp, err := s.ExtAgents.Spend(r.Context(), s.org(r), a.ID, ""); err == nil {
		o.MonthSpend = sp
	}
	return o
}

// extVisible lists the agents the viewer sees, with the number of calls waiting for each.
func (s *server) extVisible(r *http.Request, m *offices.Model, v offices.Viewer, office string) ([]extOut, error) {
	list, err := s.ExtAgents.List(r.Context(), s.org(r))
	if err != nil {
		return nil, err
	}
	pend, err := s.ExtAgents.Pending(r.Context(), s.org(r))
	if err != nil {
		return nil, err
	}
	waiting := map[string]int{}
	for _, c := range pend {
		waiting[c.ExtID]++
	}
	out := []extOut{}
	for _, a := range list {
		if (office != "" && a.OfficeID != office) || !extSee(m, v, a.OfficeID) {
			continue
		}
		out = append(out, s.extOutOf(r, m, v, a, waiting[a.ID]))
	}
	return out, nil
}

func (s *server) listExt(w http.ResponseWriter, r *http.Request) {
	m, v, err := s.extModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	office := r.URL.Query().Get("office_id")
	if office != "" && !extSee(m, v, office) {
		s.fail(w, errNotFoundExt())
		return
	}
	rows, err := s.extVisible(r, m, v, office)
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	counts := map[string]int{}
	for _, x := range rows {
		counts[x.Status]++
	}
	manage := []string{}
	if m != nil {
		for _, of := range m.Offices() {
			if m.CanManage(v, of.ID) {
				manage = append(manage, of.ID)
			}
		}
	}
	sort.Strings(manage)
	writeJSON(w, http.StatusOK, map[string]any{"agents": rows, "counts": counts, "can_register": len(manage) > 0 || m == nil && v.Admin,
		"manage_offices": manage, "can_export": s.intakeDirection(r)})
}

func errNotFoundExt() error { return extagents.ErrNotFound }

// extAgent loads the agent and checks the viewer sees its department (404 otherwise).
func (s *server) extAgent(w http.ResponseWriter, r *http.Request) (*offices.Model, offices.Viewer, extagents.Agent, bool) {
	m, v, err := s.extModel(r)
	if err != nil {
		s.fail(w, err)
		return nil, v, extagents.Agent{}, false
	}
	a, err := s.ExtAgents.Get(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil || !extSee(m, v, a.OfficeID) {
		s.extAgentFail(w, extagents.ErrNotFound)
		return nil, v, a, false
	}
	return m, v, a, true
}

func (s *server) getExt(w http.ResponseWriter, r *http.Request) {
	m, v, a, ok := s.extAgent(w, r)
	if !ok {
		return
	}
	pend, _ := s.ExtAgents.Pending(r.Context(), s.org(r))
	n := 0
	for _, c := range pend {
		if c.ExtID == a.ID {
			n++
		}
	}
	calls, err := s.ExtAgents.Calls(r.Context(), s.org(r), a.ID, 50)
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	st, _ := s.ExtAgents.StatsOf(r.Context(), s.org(r), a.ID)
	writeJSON(w, http.StatusOK, map[string]any{"agent": s.extOutOf(r, m, v, a, n), "calls": s.extCallsOut(r, m, v, calls),
		"stats": map[string]any{"calls": st.Calls, "ok": st.OK, "failed": st.Failed, "denied": st.Denied, "pending": st.Pending,
			"spend_usd": st.SpendUSD, "median_ms": st.MedianMS}})
}

// extCallOut is a call as a screen reads it. Who asked is hidden from people who do not manage the department.
type extCallOut struct {
	extagents.Call
	ReasonsList []string `json:"reasons"`
	AgentName   string   `json:"agent_name,omitempty"`
	CallerName  string   `json:"caller_name"`
	CanDecide   bool     `json:"can_decide"`
}

func (s *server) extCallsOut(r *http.Request, m *offices.Model, v offices.Viewer, calls []extagents.Call) []extCallOut {
	out := make([]extCallOut, 0, len(calls))
	names := map[string]string{}
	if list, err := s.ExtAgents.List(r.Context(), s.org(r)); err == nil {
		for _, a := range list {
			names[a.ID] = a.Name
		}
	}
	for _, c := range calls {
		if !extManage(m, v, c.OfficeID) && c.Caller != s.actor(r) {
			continue // a person sees their own calls; the leader and the direction see the department's
		}
		o := extCallOut{Call: c, ReasonsList: c.Reasons(), AgentName: names[c.ExtID], CallerName: c.Caller}
		if m != nil && c.CallerKind == "person" {
			if p, ok := m.Person(c.Caller); ok {
				o.CallerName = p.Name
			}
		}
		out = append(out, o)
	}
	return out
}

type extBody struct {
	OfficeID     string  `json:"office_id"`
	Name         *string `json:"name"`
	Platform     *string `json:"platform"`
	OwnerID      *string `json:"owner_id"`
	Purpose      *string `json:"purpose"`
	EndpointType *string `json:"endpoint_type"`
	EndpointURL  *string `json:"endpoint_url"`
	CardURL      string  `json:"card_url"`
	Tool         *string `json:"tool"`
	Auth         *struct {
		Kind   string `json:"kind"`
		Header string `json:"header"`
		Secret string `json:"secret"`
	} `json:"auth"`
	Data           *[]string          `json:"data"`
	Actions        *[]string          `json:"actions"`
	Skills         *[]extagents.Skill `json:"skills"`
	CostPerCallUSD *float64           `json:"cost_per_call_usd"`
	MonthlyCapUSD  *float64           `json:"monthly_cap_usd"`
	CapMode        *string            `json:"cap_mode"`
}

func deref[T any](p *T) T {
	var z T
	if p == nil {
		return z
	}
	return *p
}

// ownerName resolves the person who answers for the agent (must be a person of the organization when there are offices).
func extOwner(m *offices.Model, id string) (string, bool) {
	if m == nil {
		return "", true
	}
	p, ok := m.Person(id)
	return p.Name, ok
}

func (s *server) discoverExt(w http.ResponseWriter, r *http.Request) {
	var in struct {
		URL string `json:"url"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, err := s.extModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !s.extCanRegisterAnywhere(m, v) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the leader of a department or the direction can register an external agent")
		return
	}
	d, err := s.ExtAgents.DiscoverFor(r.Context(), s.org(r), in.URL)
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, d)
}

func (s *server) extCanRegisterAnywhere(m *offices.Model, v offices.Viewer) bool {
	if m == nil {
		return v.Admin
	}
	for _, of := range m.Offices() {
		if m.CanManage(v, of.ID) {
			return true
		}
	}
	return false
}

// extCapStricter: a leader may only make the cap stricter (a lower amount, a stricter mode).
func extCapStricter(cur extagents.Agent, capUSD *float64, mode *string) bool {
	rank := map[string]int{extagents.CapWarn: 1, extagents.CapApprove: 2, extagents.CapStop: 3}
	if capUSD != nil && *capUSD != cur.MonthlyCapUSD {
		if *capUSD <= 0 || (cur.MonthlyCapUSD > 0 && *capUSD > cur.MonthlyCapUSD) {
			return false
		}
	}
	if mode != nil && rank[*mode] < rank[cur.CapMode] {
		return false
	}
	return true
}

func (s *server) registerExt(w http.ResponseWriter, r *http.Request) {
	var in extBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, err := s.extModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	if m != nil {
		if _, ok := m.Office(in.OfficeID); !ok || !extSee(m, v, in.OfficeID) {
			s.extAgentFail(w, extagents.ErrNotFound)
			return
		}
	}
	if !extManage(m, v, in.OfficeID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the leader of the department or the direction can register an external agent")
		return
	}
	if in.CostPerCallUSD != nil && *in.CostPerCallUSD != 0 && !s.extFinance(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "only finance or the direction sets what a call costs")
		return
	}
	owner := deref(in.OwnerID)
	name, ok := extOwner(m, owner)
	if !ok {
		s.extAgentFail(w, errors.Join(extagents.ErrInvalid, errors.New("the person who answers for it is not in the company")))
		return
	}
	ri := extagents.RegisterInput{OfficeID: in.OfficeID, Name: deref(in.Name), Platform: deref(in.Platform), OwnerID: owner, OwnerName: name,
		Purpose: deref(in.Purpose), EndpointType: deref(in.EndpointType), EndpointURL: deref(in.EndpointURL), CardURL: in.CardURL, Tool: deref(in.Tool),
		Data: deref(in.Data), Actions: deref(in.Actions), Skills: deref(in.Skills), CostPerCallUSD: deref(in.CostPerCallUSD),
		MonthlyCapUSD: deref(in.MonthlyCapUSD), CapMode: deref(in.CapMode)}
	if in.Auth != nil {
		ri.AuthKind, ri.AuthHeader, ri.Secret = in.Auth.Kind, in.Auth.Header, in.Auth.Secret
	}
	a, err := s.ExtAgents.Register(r.Context(), s.org(r), s.actor(r), ri)
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, s.extOutOf(r, m, v, a, 0))
}

func (s *server) updateExt(w http.ResponseWriter, r *http.Request) {
	var in extBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, a, ok := s.extAgent(w, r)
	if !ok {
		return
	}
	if !extManage(m, v, a.OfficeID) && !(a.OwnerID != "" && a.OwnerID == v.UserID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the leader of the department, the direction or the person who answers for it can change it")
		return
	}
	if !s.extFinance(r) {
		if in.CostPerCallUSD != nil && *in.CostPerCallUSD != a.CostPerCallUSD {
			codeErr(w, http.StatusForbidden, "forbidden", "only finance or the direction sets what a call costs")
			return
		}
		if !extCapStricter(a, in.MonthlyCapUSD, in.CapMode) {
			codeErr(w, http.StatusForbidden, "forbidden", "the leader of the department can only lower the cap or make it stricter")
			return
		}
	}
	ui := extagents.UpdateInput{Name: in.Name, Platform: in.Platform, Purpose: in.Purpose, EndpointType: in.EndpointType, EndpointURL: in.EndpointURL,
		Tool: in.Tool, Data: in.Data, Actions: in.Actions, Skills: in.Skills, CostPerCallUSD: in.CostPerCallUSD, MonthlyCapUSD: in.MonthlyCapUSD, CapMode: in.CapMode}
	if in.OwnerID != nil {
		name, okp := extOwner(m, *in.OwnerID)
		if !okp {
			s.extAgentFail(w, errors.Join(extagents.ErrInvalid, errors.New("the person who answers for it is not in the company")))
			return
		}
		ui.OwnerID, ui.OwnerName = in.OwnerID, &name
	}
	if in.Auth != nil {
		k, h, sec := in.Auth.Kind, in.Auth.Header, in.Auth.Secret
		ui.AuthKind, ui.AuthHeader, ui.Secret = &k, &h, &sec
	}
	upd, err := s.ExtAgents.Update(r.Context(), s.org(r), a.ID, s.actor(r), ui)
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.extOutOf(r, m, v, upd, 0))
}

func (s *server) decideExt(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Approve bool   `json:"approve"`
		Note    string `json:"note"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, a, ok := s.extAgent(w, r)
	if !ok {
		return
	}
	if !extagents.Open(a) {
		s.extAgentFail(w, errors.Join(extagents.ErrInvalid, errors.New("this ficha is not waiting for a decision")))
		return
	}
	if !s.extMayDecide(r, m, v, a) {
		codeErr(w, http.StatusForbidden, "forbidden", "this risk level is decided by the direction")
		return
	}
	upd, err := s.ExtAgents.Decide(r.Context(), s.org(r), a.ID, s.actor(r), in.Approve, in.Note, s.intakeSole(r))
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.extOutOf(r, m, v, upd, 0))
}

func (s *server) pauseExt(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Paused bool `json:"paused"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, a, ok := s.extAgent(w, r)
	if !ok {
		return
	}
	if !extManage(m, v, a.OfficeID) && !(a.OwnerID != "" && a.OwnerID == v.UserID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the leader of the department, the direction or the person who answers for it can pause it")
		return
	}
	upd, err := s.ExtAgents.SetPaused(r.Context(), s.org(r), a.ID, s.actor(r), in.Paused)
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.extOutOf(r, m, v, upd, 0))
}

func (s *server) killExt(w http.ResponseWriter, r *http.Request) {
	m, v, a, ok := s.extAgent(w, r)
	if !ok {
		return
	}
	if !extManage(m, v, a.OfficeID) && !s.intakeDirection(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the leader of the department or the direction can stop an external agent")
		return
	}
	upd, err := s.ExtAgents.Kill(r.Context(), s.org(r), a.ID, s.actor(r))
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.extOutOf(r, m, v, upd, 0))
}

func (s *server) reviveExt(w http.ResponseWriter, r *http.Request) {
	m, v, a, ok := s.extAgent(w, r)
	if !ok {
		return
	}
	if !s.intakeDirection(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the direction can bring back an agent that was stopped")
		return
	}
	upd, err := s.ExtAgents.Revive(r.Context(), s.org(r), a.ID, s.actor(r))
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.extOutOf(r, m, v, upd, 0))
}

func (s *server) callExt(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Input string `json:"input"`
		Skill string `json:"skill"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	_, _, a, ok := s.extAgent(w, r)
	if !ok {
		return
	}
	res, err := s.ExtAgents.Call(r.Context(), s.org(r), extagents.Request{ExtID: a.ID, Skill: in.Skill, Input: in.Input, Caller: s.actor(r), CallerKind: "person",
		CallerOffice: a.OfficeID})
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, res)
}

// extMayDecideCall: a call waits for the leader of the department of the agent or the direction; an agent whose level is
// high is only the direction's.
func (s *server) extMayDecideCall(r *http.Request, m *offices.Model, v offices.Viewer, c extagents.Call, a extagents.Agent) bool {
	if s.intakeDirection(r) {
		return true
	}
	return a.Level != intake.RiskHigh && extManage(m, v, c.OfficeID)
}

func (s *server) pendingExtCalls(w http.ResponseWriter, r *http.Request) {
	m, v, err := s.extModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	pend, err := s.ExtAgents.Pending(r.Context(), s.org(r))
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	agents := map[string]extagents.Agent{}
	list, _ := s.ExtAgents.List(r.Context(), s.org(r))
	for _, a := range list {
		agents[a.ID] = a
	}
	keep := []extagents.Call{}
	for _, c := range pend {
		if a, ok := agents[c.ExtID]; ok && extSee(m, v, c.OfficeID) && (s.extMayDecideCall(r, m, v, c, a) || c.Caller == s.actor(r)) {
			keep = append(keep, c)
		}
	}
	rows := s.extCallsOut(r, m, v, keep)
	for i := range rows {
		a := agents[rows[i].ExtID]
		rows[i].CanDecide = s.extMayDecideCall(r, m, v, rows[i].Call, a)
	}
	writeJSON(w, http.StatusOK, map[string]any{"calls": rows})
}

func (s *server) decideExtCall(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Approve bool   `json:"approve"`
		Note    string `json:"note"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, err := s.extModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	ctx := r.Context()
	c, err := s.ExtAgents.GetCall(ctx, s.org(r), chi.URLParam(r, "call"))
	if err != nil || !extSee(m, v, c.OfficeID) {
		s.extAgentFail(w, extagents.ErrNotFound)
		return
	}
	a, err := s.ExtAgents.Get(ctx, s.org(r), c.ExtID)
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	if !s.extMayDecideCall(r, m, v, c, a) {
		codeErr(w, http.StatusForbidden, "forbidden", "this request is decided by the leader of the department or the direction")
		return
	}
	res, err := s.ExtAgents.DecideCall(ctx, s.org(r), c.ID, s.actor(r), in.Approve, in.Note, s.intakeSole(r))
	if err != nil {
		s.extAgentFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, res)
}

// extForInventory lists every external agent of the organization with the names the inventory CSV needs.
func (s *server) extForInventory(ctx context.Context, org string) []extagents.Agent {
	if s.ExtAgents == nil {
		return nil
	}
	list, err := s.ExtAgents.List(ctx, org)
	if err != nil {
		return nil
	}
	return list
}
