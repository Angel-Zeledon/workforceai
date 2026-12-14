package api

import (
	"context"
	"encoding/csv"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"sort"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/intake"
	"aiworkforce/backend/internal/needsyou"
	"aiworkforce/backend/internal/offices"
)

// The ficha of the agent (internal/intake; docs/auditoria-negocio/modelo-de-trabajo.md, errors 4 and 5):
//
//	GET  /agents/{id}/intake            the ficha: purpose, data, systems and outside actions (derived), level of risk with its reasons
//	PUT  /agents/{id}/intake            {purpose, data[]} write it; sends it to review (a new agent stays in test until approved)
//	POST /agents/{id}/intake/decision   {approve, note} approve it or send it back (low risk: the leader of the department or the
//	                                    direction; medium and high: the direction)
//	GET  /intake                        the fichas the viewer manages (the direction: all), with the pending ones counted
//	GET  /intake/export.csv             the inventory of AI systems with every ficha (the direction only)
//
// An agent the viewer may not see answers 404. Every change is audited. Direction is, for now, the owner and the
// administrators: medium and high reviews and the inventory belong to «Cumplimiento» and «Dirección de negocio»
// (intakeMayDecide, intakeDirection).

func (s *server) mountAgentIntake(r chi.Router) {
	if s.Intake == nil {
		return
	}
	read := s.can(auth.PermAgentsRead) // every role holds it; each handler checks who may do what
	r.With(read).Get("/agents/{id}/intake", s.getIntake)
	r.With(read).Put("/agents/{id}/intake", s.putIntake)
	r.With(read).Post("/agents/{id}/intake/decision", s.decideIntake)
	r.With(read).Get("/intake", s.listIntake)
	r.With(read).Get("/intake/export.csv", s.exportIntake)
}

func (s *server) intakeFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, intake.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", err.Error())
	case errors.Is(err, intake.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "not found")
	case errors.Is(err, intake.ErrForbidden):
		codeErr(w, http.StatusForbidden, "forbidden", err.Error())
	default:
		s.fail(w, err)
	}
}

// intakeDirection: the person holds Cumplimiento or Dirección de negocio (the owner holds both). Without
// authentication (the open demo) everybody does.
func (s *server) intakeDirection(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasAnyFunction(auth.FuncCompliance, auth.FuncBusiness)
}

// intakeMayDecide: low risk is decided by the leader of the agent's department or by Cumplimiento / Dirección de
// negocio; medium and high only by them (an administrator of the platform who holds neither does not decide it).
func (s *server) intakeMayDecide(r *http.Request, m *offices.Model, v offices.Viewer, agentID, level string) bool {
	if s.intakeDirection(r) {
		return true
	}
	if m == nil || intake.RouteOf(level) != intake.RouteLeader {
		return false
	}
	return m.CanManage(v, m.Agent(agentID).OfficeID)
}

// intakeOpen: the ficha waits for somebody: a medium or high one in review, or a low one that went live by itself and the
// leader has not looked at yet (a registration).
func intakeOpen(v intake.View) bool {
	return v.Exists && (v.Status == intake.StatusReview || (v.Status == intake.StatusApproved && v.Registered))
}

// intakeSelf: the person who hired the agent or wrote its ficha does not approve a medium or high one.
func intakeSelf(actor string, v intake.View) bool {
	return v.Status == intake.StatusReview && actor != "" && (actor == v.CreatedBy || actor == v.SubmittedBy)
}

// intakeSole reports whether nobody but the caller could approve a medium or high ficha: no other person holds
// Cumplimiento or Dirección de negocio (the owner holds both; an administrator holds what the owner gave them). Same
// idea as offices.ApprovalPolicy.NoOtherApprover for approvals, with the function holders as the approvers. It fails
// closed: when the members cannot be read the exception does not apply.
func (s *server) intakeSole(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	if !ok || s.Auth == nil || !p.HasAnyFunction(auth.FuncCompliance, auth.FuncBusiness) {
		return false
	}
	members, err := s.Auth.ListMembers(r.Context(), p)
	if err != nil {
		return false
	}
	for _, m := range members {
		if m.UserID == p.UserID {
			continue
		}
		for _, f := range m.Functions {
			if f == auth.FuncCompliance || f == auth.FuncBusiness {
				return false
			}
		}
	}
	return true
}

// intakeBlocked: the ficha waits for a person other than the viewer: they wrote it or hired the agent and somebody else
// could approve it.
func (s *server) intakeBlocked(r *http.Request, v intake.View) bool {
	return intakeSelf(s.actor(r), v) && !s.intakeSole(r)
}

type intakeOut struct {
	intake.View
	AgentID    string `json:"agent_id"`
	AgentName  string `json:"agent_name"`
	OfficeID   string `json:"office_id"`
	OfficeName string `json:"office_name"`
	// Responsible is the person who answers for the agent ("" when nobody).
	Responsible string `json:"responsible"`
	CanEdit     bool   `json:"can_edit"`
	CanDecide   bool   `json:"can_decide"`
	// SoleApprover: the viewer approves their own ficha because nobody else could; they must say why.
	SoleApprover bool `json:"sole_approver"`
}

func (s *server) intakeOutOf(r *http.Request, m *offices.Model, v offices.Viewer, a domain.Agent, view intake.View) intakeOut {
	o := intakeOut{View: view, AgentID: a.ID, AgentName: a.Name}
	if m == nil {
		o.CanEdit = v.Admin
		o.CanDecide = s.intakeDirection(r) && intakeOpen(view) && !s.intakeBlocked(r, view)
		o.SoleApprover = o.CanDecide && intakeSelf(s.actor(r), view)
		return o
	}
	ea := m.Agent(a.ID)
	o.OfficeID = ea.OfficeID
	if of, ok := m.Office(ea.OfficeID); ok {
		o.OfficeName = of.Name
	}
	if rs := m.ResponsibleOf(a.ID); !rs.Missing {
		if p, ok := m.Person(rs.UserID); ok {
			o.Responsible = p.Name
		}
	}
	o.CanEdit = s.mayManageStay(m, v, a.ID)
	o.CanDecide = intakeOpen(view) && !s.intakeBlocked(r, view) && s.intakeMayDecide(r, m, v, a.ID, view.Level)
	o.SoleApprover = o.CanDecide && intakeSelf(s.actor(r), view)
	return o
}

// intakeAgent checks the agent exists and the viewer sees it (404 otherwise).
func (s *server) intakeAgent(w http.ResponseWriter, r *http.Request) (*offices.Model, offices.Viewer, domain.Agent, bool) {
	id := chi.URLParam(r, "id")
	a, err := s.Store.GetAgent(r.Context(), s.org(r), id)
	if err != nil {
		s.fail(w, fmt.Errorf("%w: agent %s", domain.ErrNotFound, id))
		return nil, offices.Viewer{}, a, false
	}
	v := s.viewer(r)
	if s.Offices == nil {
		return nil, v, a, true
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return nil, v, a, false
	}
	if !m.Rights(v, id).See {
		s.fail(w, fmt.Errorf("%w: agent %s", domain.ErrNotFound, id))
		return nil, v, a, false
	}
	return m, v, a, true
}

func (s *server) getIntake(w http.ResponseWriter, r *http.Request) {
	m, v, a, ok := s.intakeAgent(w, r)
	if !ok {
		return
	}
	view, err := s.Intake.Get(r.Context(), s.org(r), a.ID)
	if err != nil {
		s.intakeFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.intakeOutOf(r, m, v, a, view))
}

func (s *server) putIntake(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Purpose string   `json:"purpose"`
		Data    []string `json:"data"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, a, ok := s.intakeAgent(w, r)
	if !ok {
		return
	}
	if !s.mayManageStay(m, v, a.ID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the direction, the leader of the department or the person who answers for the agent can write its ficha")
		return
	}
	view, err := s.Intake.Save(r.Context(), s.org(r), a.ID, s.actor(r), in.Purpose, in.Data)
	if err != nil {
		s.intakeFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.intakeOutOf(r, m, v, a, view))
}

func (s *server) decideIntake(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Approve bool   `json:"approve"`
		Note    string `json:"note"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, a, ok := s.intakeAgent(w, r)
	if !ok {
		return
	}
	cur, err := s.Intake.Get(r.Context(), s.org(r), a.ID)
	if err != nil {
		s.intakeFail(w, err)
		return
	}
	if !intakeOpen(cur) {
		s.intakeFail(w, fmt.Errorf("%w: this ficha is not waiting for a decision", intake.ErrInvalid))
		return
	}
	if !s.intakeMayDecide(r, m, v, a.ID, cur.Level) {
		codeErr(w, http.StatusForbidden, "forbidden", "this risk level is decided by the direction")
		return
	}
	view, err := s.Intake.DecideSole(r.Context(), s.org(r), a.ID, s.actor(r), in.Approve, in.Note, s.intakeSole(r))
	if err != nil {
		s.intakeFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.intakeOutOf(r, m, v, a, view))
}

// intakePrefill gives the agents the platform sets up by itself (the assistant at sign-up, the starting team of an
// industry) the ficha of their template, registered without a notice: they work from the first minute.
func (s *server) intakePrefill(ctx context.Context, org string, agents ...domain.Agent) {
	if s.Intake == nil {
		return
	}
	for _, a := range agents {
		if err := s.Intake.Prefill(ctx, org, a); err != nil && s.Log != nil {
			s.Log.Warn("intake: the ficha of a starter agent could not be opened", "agent", a.ID, "err", err)
		}
	}
}

// intakeRecheck sends an approved agent to review again when what it can do outside changed (a connection grant).
func (s *server) intakeRecheck(r *http.Request, agentID string) {
	if s.Intake == nil || agentID == "" {
		return
	}
	if err := s.Intake.Recheck(r.Context(), s.org(r), agentID); err != nil && s.Log != nil {
		s.Log.Warn("intake: recheck failed", "agent", agentID, "err", err)
	}
}

// intakeRow is a line of GET /intake.
type intakeRow struct {
	AgentID    string `json:"agent_id"`
	AgentName  string `json:"agent_name"`
	OfficeID   string `json:"office_id"`
	OfficeName string `json:"office_name"`
	Status     string `json:"status"` // pending | review | returned | approved
	Exists     bool   `json:"exists"`
	Held       bool   `json:"held"`
	Level      string `json:"level"`
	CanDecide  bool   `json:"can_decide"`
}

func (s *server) intakeRows(ctx context.Context, r *http.Request, m *offices.Model, v offices.Viewer) ([]intakeRow, error) {
	agents, err := s.Store.ListAgents(ctx, s.org(r))
	if err != nil {
		return nil, err
	}
	views, err := s.Intake.List(ctx, s.org(r))
	if err != nil {
		return nil, err
	}
	byAgent := map[string]intake.View{}
	for _, x := range views {
		byAgent[x.AgentID] = x
	}
	out := []intakeRow{}
	for _, a := range agents {
		if m != nil && !m.CanAdministerAgent(v, a.ID) {
			continue
		}
		x, has := byAgent[a.ID]
		row := intakeRow{AgentID: a.ID, AgentName: a.Name, Status: intake.StatusPending, Exists: has}
		if has {
			row.Status, row.Held, row.Level = x.Status, x.Held, x.Level
			row.CanDecide = intakeOpen(x) && !s.intakeBlocked(r, x) && s.intakeMayDecide(r, m, v, a.ID, x.Level)
		}
		if m != nil {
			ea := m.Agent(a.ID)
			row.OfficeID = ea.OfficeID
			if of, ok := m.Office(ea.OfficeID); ok {
				row.OfficeName = of.Name
			}
		}
		out = append(out, row)
	}
	return out, nil
}

func (s *server) listIntake(w http.ResponseWriter, r *http.Request) {
	var m *offices.Model
	v := s.viewer(r)
	if s.Offices != nil {
		mm, err := s.Offices.Model(r.Context(), s.org(r))
		if err != nil {
			s.fail(w, err)
			return
		}
		m = mm
	}
	rows, err := s.intakeRows(r.Context(), r, m, v)
	if err != nil {
		s.fail(w, err)
		return
	}
	counts := map[string]int{}
	for _, x := range rows {
		counts[x.Status]++
	}
	writeJSON(w, http.StatusOK, map[string]any{"agents": rows, "counts": counts, "can_export": s.intakeDirection(r)})
}

// ---- the inventory of AI systems (CSV) ----

var intakeWords = map[string]map[string]string{
	"es": {
		"h.agent": "Agente", "h.specialty": "Especialidad", "h.office": "Departamento", "h.responsible": "Responsable", "h.purpose": "Propósito",
		"h.data": "Datos que usa", "h.systems": "Sistemas y conexiones", "h.actions": "Acciones con efecto fuera", "h.level": "Nivel de riesgo",
		"h.why": "Motivo del nivel", "h.status": "Estado de la ficha", "h.approver": "Quién la aprueba", "h.decidedBy": "Decidida por",
		"h.decidedAt": "Fecha de la decisión", "h.working": "Trabaja", "work.real": "Trabajo real", "work.test": "Solo en prueba", "work.legacy": "Trabajo real (agente anterior a la ficha)",
		"personal_employees": "Datos personales de empleados", "personal_customers": "Datos personales de clientes", "financial": "Datos financieros",
		"confidential": "Datos confidenciales", "public": "Datos públicos", "people_decisions": "Decisiones sobre personas (empleo, crédito, desempeño, disciplina)",
		"send": "Enviar mensajes o contenido", "pay": "Pagar", "sign": "Firmar", "change_records": "Cambiar registros",
		"low": "Bajo", "medium": "Medio", "high": "Alto",
		"pending": "Ficha pendiente", "review": "En revisión", "returned": "Devuelta para corregir", "approved": "Aprobada",
		"leader": "Líder del departamento", "direction": "Dirección",
		"action_pay": "puede pagar", "action_sign": "puede firmar", "action_send": "puede enviar mensajes o contenido fuera", "action_change_records": "puede cambiar registros en otros sistemas",
		"data_personal": "usa datos personales", "data_financial": "usa datos financieros", "data_confidential": "usa datos confidenciales", "decides_about_people": "prepara decisiones sobre personas",
		"personal_with_outside": "datos personales junto con acciones fuera", "sensitive_with_send": "datos sensibles junto con envíos fuera", "low_only_public": "solo datos públicos y sin efectos fuera",
	},
	"en": {
		"h.agent": "Agent", "h.specialty": "Specialty", "h.office": "Department", "h.responsible": "Responsible", "h.purpose": "Purpose",
		"h.data": "Data it uses", "h.systems": "Systems and connections", "h.actions": "Actions with outside effect", "h.level": "Risk level",
		"h.why": "Reason for the level", "h.status": "Ficha status", "h.approver": "Who approves it", "h.decidedBy": "Decided by",
		"h.decidedAt": "Decision date", "h.working": "Works", "work.real": "Real work", "work.test": "Test only", "work.legacy": "Real work (agent from before the ficha)",
		"personal_employees": "Employee personal data", "personal_customers": "Customer personal data", "financial": "Financial data",
		"confidential": "Confidential data", "public": "Public data", "people_decisions": "Decisions about people (employment, credit, performance, discipline)",
		"send": "Send messages or content", "pay": "Pay", "sign": "Sign", "change_records": "Change records",
		"low": "Low", "medium": "Medium", "high": "High",
		"pending": "Ficha pending", "review": "In review", "returned": "Returned to fix", "approved": "Approved",
		"leader": "Department leader", "direction": "Direction",
		"action_pay": "can pay", "action_sign": "can sign", "action_send": "can send messages or content outside", "action_change_records": "can change records in other systems",
		"data_personal": "uses personal data", "data_financial": "uses financial data", "data_confidential": "uses confidential data", "decides_about_people": "prepares decisions about people",
		"personal_with_outside": "personal data together with outside actions", "sensitive_with_send": "sensitive data together with outside sending", "low_only_public": "only public data and no outside effects",
	},
}

func init() {
	intakeWords["pt"] = map[string]string{
		"h.agent": "Agente", "h.specialty": "Especialidade", "h.office": "Departamento", "h.responsible": "Responsável", "h.purpose": "Finalidade",
		"h.data": "Dados que usa", "h.systems": "Sistemas e conexões", "h.actions": "Ações com efeito externo", "h.level": "Nível de risco",
		"h.why": "Motivo do nível", "h.status": "Situação da ficha", "h.approver": "Quem aprova", "h.decidedBy": "Decidida por",
		"h.decidedAt": "Data da decisão", "h.working": "Trabalha", "work.real": "Trabalho real", "work.test": "Somente em teste", "work.legacy": "Trabalho real (agente anterior à ficha)",
		"personal_employees": "Dados pessoais de funcionários", "personal_customers": "Dados pessoais de clientes", "financial": "Dados financeiros",
		"confidential": "Dados confidenciais", "public": "Dados públicos", "people_decisions": "Decisões sobre pessoas (emprego, crédito, desempenho, disciplina)",
		"send": "Enviar mensagens ou conteúdo", "pay": "Pagar", "sign": "Assinar", "change_records": "Alterar registros",
		"low": "Baixo", "medium": "Médio", "high": "Alto",
		"pending": "Ficha pendente", "review": "Em revisão", "returned": "Devolvida para correção", "approved": "Aprovada",
		"leader": "Líder do departamento", "direction": "Diretoria",
		"action_pay": "pode pagar", "action_sign": "pode assinar", "action_send": "pode enviar mensagens ou conteúdo para fora", "action_change_records": "pode alterar registros em outros sistemas",
		"data_personal": "usa dados pessoais", "data_financial": "usa dados financeiros", "data_confidential": "usa dados confidenciais", "decides_about_people": "prepara decisões sobre pessoas",
		"personal_with_outside": "dados pessoais junto com ações externas", "sensitive_with_send": "dados sensíveis junto com envios externos", "low_only_public": "somente dados públicos e sem efeitos externos",
	}
}

// csvCell neutralizes what a spreadsheet would run as a formula.
func csvCell(x string) string {
	if x != "" && strings.ContainsRune("=+-@\t\r", rune(x[0])) {
		return "'" + x
	}
	return x
}

func (s *server) exportIntake(w http.ResponseWriter, r *http.Request) {
	if !s.intakeDirection(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "only Cumplimiento or the business direction can export the inventory of AI systems")
		return
	}
	ctx, org := r.Context(), s.org(r)
	agents, err := s.Store.ListAgents(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	var m *offices.Model
	if s.Offices != nil {
		if m, err = s.Offices.Model(ctx, org); err != nil {
			s.fail(w, err)
			return
		}
	}
	lang := s.orgLocaleCode(ctx)
	words := intakeWords[lang]
	list := func(codes []string) string {
		out := make([]string, 0, len(codes))
		for _, c := range codes {
			out = append(out, words[c])
		}
		return strings.Join(out, "; ")
	}
	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	name := "inventario-de-agentes.csv"
	switch lang {
	case "en":
		name = "ai-systems-inventory.csv"
	case "pt":
		name = "inventario-de-agentes.csv"
	}
	w.Header().Set("Content-Disposition", `attachment; filename="`+name+`"`)
	_, _ = w.Write([]byte("\xef\xbb\xbf")) // Excel reads UTF-8 with it
	cw := csv.NewWriter(w)
	_ = cw.Write([]string{words["h.agent"], words["h.specialty"], words["h.office"], words["h.responsible"], words["h.purpose"], words["h.data"],
		words["h.systems"], words["h.actions"], words["h.level"], words["h.why"], words["h.status"], words["h.approver"], words["h.decidedBy"], words["h.decidedAt"], words["h.working"]})
	sort.Slice(agents, func(i, j int) bool { return strings.ToLower(agents[i].Name) < strings.ToLower(agents[j].Name) })
	for _, a := range agents {
		view, err := s.Intake.Get(ctx, org, a.ID)
		if err != nil {
			continue
		}
		office, resp := "", ""
		if m != nil {
			ea := m.Agent(a.ID)
			if of, ok := m.Office(ea.OfficeID); ok {
				office = of.Name
			}
			if rs := m.ResponsibleOf(a.ID); !rs.Missing {
				if p, ok := m.Person(rs.UserID); ok {
					resp = p.Name
				}
			}
		}
		systems := []string{}
		for _, x := range view.Systems {
			systems = append(systems, x.Label)
		}
		level, why, approver, decidedAt := "", "", "", ""
		if view.Exists && len(view.Data) > 0 {
			level, approver = words[view.Level], words[view.Route]
			reasons := []string{}
			for _, c := range view.Reasons {
				reasons = append(reasons, words[c])
			}
			why = strings.Join(reasons, "; ")
		}
		if !view.DecidedAt.IsZero() {
			decidedAt = view.DecidedAt.UTC().Format(time.DateOnly)
		}
		work := words["work.real"]
		switch {
		case !view.Exists || view.Legacy:
			work = words["work.legacy"]
		case view.Held:
			work = words["work.test"]
		}
		_ = cw.Write([]string{csvCell(a.Name), csvCell(a.Title), csvCell(office), csvCell(resp), csvCell(view.Purpose), list(view.Data),
			csvCell(strings.Join(systems, "; ")), list(view.Actions), level, why, words[view.Status], approver, csvCell(view.DecidedBy), decidedAt, work})
	}
	s.writeExtInventory(ctx, org, cw, words, m) // the external agents of other platforms are in the same inventory (external_agents.go)
	cw.Flush()
	if s.Rec != nil {
		s.Rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: s.actor(r), Action: "agent.intake_exported", Entity: "organization", EntityID: org,
			Details: map[string]any{"agents": len(agents)}})
	}
}

// ---- "Te necesitan" ----

var intakeNoticeText = map[string]map[string]string{
	"es": {"review": "Ficha para aprobar · riesgo %s", "card": "Falta la ficha del agente: sin ella solo trabaja en prueba", "cardOld": "Ficha pendiente: complétala (el agente sigue trabajando)", "returned": "Ficha devuelta: corrígela y envíala de nuevo", "registered": "Agente nuevo registrado (riesgo bajo): ya trabaja; revísalo y, si no te convence, devuélvelo",
		"low": "bajo", "medium": "medio", "high": "alto"},
	"en": {"review": "Ficha to approve · %s risk", "card": "The agent's ficha is missing: until it is filled in it works only in test", "cardOld": "Ficha pending: fill it in (the agent keeps working)", "returned": "Ficha returned: fix it and send it again", "registered": "New agent registered (low risk): it already works; look at it and send it back if you disagree",
		"low": "low", "medium": "medium", "high": "high"},
}

func init() {
	intakeNoticeText["pt"] = map[string]string{"review": "Ficha para aprovar · risco %s", "card": "Falta a ficha do agente: sem ela ele só trabalha em teste", "cardOld": "Ficha pendente: preencha-a (o agente continua trabalhando)", "returned": "Ficha devolvida: corrija e envie de novo", "registered": "Novo agente registrado (risco baixo): já trabalha; revise e, se não concordar, devolva",
		"low": "baixo", "medium": "médio", "high": "alto"}
}

// nyIntakeReview: the fichas waiting for a decision that the viewer may take.
func (s *server) nyIntakeReview(r *http.Request, v nyViewer) needsyou.Source {
	if s.Intake == nil || s.Offices == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindIntake, Collect: func(ctx context.Context, full bool) ([]needsyou.Item, error) {
		m, err := s.Offices.Model(ctx, s.org(r))
		if err != nil {
			return nil, err
		}
		views, err := s.Intake.List(ctx, s.org(r))
		if err != nil {
			return nil, err
		}
		viewer := s.viewer(r)
		words := intakeNoticeText[s.orgLocaleCode(ctx)]
		var out []needsyou.Item
		for _, x := range views {
			if !intakeOpen(x) || s.intakeBlocked(r, x) || !m.Rights(viewer, x.AgentID).See || !s.intakeMayDecide(r, m, viewer, x.AgentID, x.Level) {
				continue
			}
			text := fmt.Sprintf(words["review"], words[x.Level])
			if x.Status == intake.StatusApproved {
				text = words["registered"]
			}
			a, err := s.Store.GetAgent(ctx, s.org(r), x.AgentID)
			if err != nil {
				continue
			}
			ea := m.Agent(x.AgentID)
			it := needsyou.Item{ID: x.AgentID, Title: a.Name, Detail: text, AgentID: x.AgentID, AgentName: a.Name,
				OfficeID: ea.OfficeID, Risk: x.Level, Target: "/agents/" + url.PathEscape(x.AgentID) + "?tab=intake", CreatedAt: x.SubmittedAt}
			if o, ok := m.Office(ea.OfficeID); ok {
				it.OfficeName = o.Name
			}
			out = append(out, it)
		}
		return out, nil
	}}
}

// nyIntakeCard: the ficha is missing or was returned. A new agent (held) is told to whoever manages it; an agent from
// before the ficha only to the person who answers for it (and keeps working).
func (s *server) nyIntakeCard(r *http.Request, v nyViewer) needsyou.Source {
	if s.Intake == nil || s.Offices == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindIntakeCard, Collect: func(ctx context.Context, full bool) ([]needsyou.Item, error) {
		m, err := s.Offices.Model(ctx, s.org(r))
		if err != nil {
			return nil, err
		}
		agents, err := s.Store.ListAgents(ctx, s.org(r))
		if err != nil {
			return nil, err
		}
		views, err := s.Intake.List(ctx, s.org(r))
		if err != nil {
			return nil, err
		}
		have := map[string]intake.View{}
		for _, x := range views {
			have[x.AgentID] = x
		}
		viewer := s.viewer(r)
		words := intakeNoticeText[s.orgLocaleCode(ctx)]
		var out []needsyou.Item
		for _, a := range agents {
			x, has := have[a.ID]
			if has && (x.Status == intake.StatusReview || x.Status == intake.StatusApproved) {
				continue
			}
			if !m.Rights(viewer, a.ID).See {
				continue
			}
			text := words["card"]
			switch {
			case has && x.Status == intake.StatusReturned:
				text = words["returned"]
			case !has || x.Legacy:
				rs := m.ResponsibleOf(a.ID)
				if rs.Missing || viewer.UserID == "" || rs.UserID != viewer.UserID {
					continue
				}
				text = words["cardOld"]
			default:
				if !s.mayManageStay(m, viewer, a.ID) {
					continue
				}
			}
			ea := m.Agent(a.ID)
			it := needsyou.Item{ID: a.ID, Title: a.Name, Detail: text, AgentID: a.ID, AgentName: a.Name, OfficeID: ea.OfficeID,
				Target: "/agents/" + url.PathEscape(a.ID) + "?tab=intake", CreatedAt: x.UpdatedAt}
			if o, ok := m.Office(ea.OfficeID); ok {
				it.OfficeName = o.Name
			}
			out = append(out, it)
		}
		return out, nil
	}}
}
