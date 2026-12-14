package api

import (
	"context"
	"errors"
	"net/http"
	"net/url"
	"strconv"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/needsyou"
	"aiworkforce/backend/internal/pilots"
)

// Bounded pilots (internal/pilots): a sponsor, named people, departments, success criteria, dates and a budget; a dashboard of
// progress against the criteria; reminders; extend, convert or end at the decision date.
//
//	GET  /pilots                              the pilots the viewer sees (direction: all; a sponsor: theirs)
//	POST /pilots                              create one (Dirección de negocio)
//	GET  /pilots/{id}                         the pilot and its dashboard (sponsor and direction)
//	PUT  /pilots/{id}                         {participants, offices, budget_usd, note, data_handling, keep_days} (sponsor, direction)
//	PUT  /pilots/{id}/criteria/{cid}/value    {value, note} the value of a criterion a person judges (sponsor, direction)
//	GET  /pilots/{id}/end-preview             what ending it would do with the data, per the contract (nothing is done)
//	POST /pilots/{id}/decision                {outcome: extend|convert|end, note, new_decision_date} (convert: Finanzas)
//
// While a pilot is open and restricts access, a person who is not named (and is not the owner or an administrator) answers 403
// «pilot_access» on every route: nobody else ever had access.

func (s *server) mountPilots(r chi.Router) {
	if s.Pilots == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/pilots", s.listPilots)
	r.With(read).Post("/pilots", s.createPilot)
	r.With(read).Get("/pilots/{id}", s.getPilot)
	r.With(read).Put("/pilots/{id}", s.updatePilot)
	r.With(read).Put("/pilots/{id}/criteria/{cid}/value", s.pilotManualValue)
	r.With(read).Get("/pilots/{id}/end-preview", s.pilotEndPreview)
	r.With(read).Post("/pilots/{id}/decision", s.decidePilot)
}

// pilotGate keeps everybody who is not named out of a company that is in a pilot (see pilots.Service.Allowed).
//
// It is NOT applied when authentication is disabled, and that is the safe choice rather than an omission: without accounts
// nobody has an identity, so «named» has no meaning and the only possible rules are to lock everybody out (a pilot would brick
// the demo or the development server, with nobody able to end it) or to let everybody in. The product already treats that mode
// as one open workspace where every request is the owner's (see viewer() in offices.go: Admin=true), and the gate always lets
// owners and administrators through, so applying it would change nothing. A real customer always signs in. Instead of
// pretending, the API reports gate_enforced=false in GET /pilots and the screen warns that the restriction is not applied.
func (s *server) pilotGate(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if s.Pilots == nil || !s.AuthEnabled {
			next.ServeHTTP(w, r)
			return
		}
		p, ok := auth.PrincipalFrom(r.Context())
		if !ok {
			next.ServeHTTP(w, r)
			return
		}
		admin := p.Role == auth.RoleOwner || p.Role == auth.RoleAdmin
		if !s.Pilots.Allowed(r.Context(), p.OrgID, p.UserID, admin) {
			codeErr(w, http.StatusForbidden, "pilot_access", "your company is running a pilot and your access is not part of it")
			return
		}
		next.ServeHTTP(w, r)
	})
}

// nyPilot: «Te necesitan» for the sponsor and the direction when a pilot is 14 days or less from its decision date, or past it.
func (s *server) nyPilot(r *http.Request, v nyViewer) needsyou.Source {
	if s.Pilots == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindPilot, Collect: func(ctx context.Context, _ bool) ([]needsyou.Item, error) {
		ps, err := s.Pilots.Attention(ctx, s.org(r))
		if err != nil {
			return nil, err
		}
		dir := s.pilotDirection(r)
		lang := s.orgLocaleCode(ctx)
		now := s.Pilots.NowUTC()
		var out []needsyou.Item
		for _, p := range ps {
			if !dir && p.SponsorID != v.uid {
				continue
			}
			left := p.DaysLeft(now)
			out = append(out, needsyou.Item{ID: p.ID, Title: p.Name, Detail: pilotDueText(lang, left), CreatedAt: p.UpdatedAt, Target: "/direccion?tab=pilotos&pilot=" + url.QueryEscape(p.ID),
				Urgency: pilotUrgency(left), Params: map[string]string{"days_left": strconv.Itoa(left), "decision_date": p.DecisionDate}})
		}
		return out, nil
	}}
}

func pilotUrgency(left int) string {
	if left <= 3 {
		return needsyou.UrgencyHigh
	}
	return needsyou.UrgencyNormal
}

func pilotDueText(lang string, left int) string {
	if lang == "pt" {
		switch {
		case left < 0:
			return "A data de decisão passou: prorrogue, converta ou encerre o piloto."
		case left == 0:
			return "A decisão é hoje: prorrogue, converta ou encerre o piloto."
		case left == 1:
			return "Falta 1 dia para decidir: prorrogue, converta ou encerre o piloto."
		}
		return "Faltam " + strconv.Itoa(left) + " dias para decidir: prorrogue, converta ou encerre o piloto."
	}
	if lang == "en" {
		switch {
		case left < 0:
			return "The decision date passed: extend, convert or end the pilot."
		case left == 0:
			return "The decision is today: extend, convert or end the pilot."
		}
		return strconv.Itoa(left) + " days to decide: extend, convert or end the pilot."
	}
	switch {
	case left < 0:
		return "Pasó la fecha de decisión: amplía, convierte o termina el piloto."
	case left == 0:
		return "La decisión es hoy: amplía, convierte o termina el piloto."
	case left == 1:
		return "Falta 1 día para decidir: amplía, convierte o termina el piloto."
	}
	return "Faltan " + strconv.Itoa(left) + " días para decidir: amplía, convierte o termina el piloto."
}

// pilotRights: direction (business or finance function), finance (the contract), and the sponsor of one pilot.
func (s *server) pilotDirection(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasAnyFunction(auth.FuncBusiness, auth.FuncFinance)
}

func (s *server) pilotFinance(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasFunction(auth.FuncFinance)
}

func (s *server) pilotBusiness(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasFunction(auth.FuncBusiness)
}

func (s *server) pilotSponsor(r *http.Request, p pilots.Pilot) bool {
	if !s.AuthEnabled {
		return true
	}
	pr, ok := auth.PrincipalFrom(r.Context())
	return ok && pr.UserID == p.SponsorID
}

type pilotOut struct {
	pilots.Pilot
	Phase    string `json:"phase"`
	DaysLeft int    `json:"days_left"`
}

func (s *server) pilotOutOf(p pilots.Pilot) pilotOut {
	now := s.Pilots.NowUTC()
	return pilotOut{Pilot: p, Phase: p.Phase(now), DaysLeft: p.DaysLeft(now)}
}

func (s *server) listPilots(w http.ResponseWriter, r *http.Request) {
	ps, err := s.Pilots.List(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	dir := s.pilotDirection(r)
	out := []pilotOut{}
	for _, p := range ps {
		if dir || s.pilotSponsor(r, p) {
			out = append(out, s.pilotOutOf(p))
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"pilots": out, "can_create": s.pilotBusiness(r), "gate_enforced": s.AuthEnabled})
}

type pilotBody struct {
	Name         string   `json:"name"`
	SponsorID    string   `json:"sponsor_id"`
	StartDate    string   `json:"start_date"`
	DecisionDate string   `json:"decision_date"`
	BudgetUSD    float64  `json:"budget_usd"`
	Offices      []string `json:"offices"`
	Participants []string `json:"participants"`
	Criteria     []struct {
		Name      string  `json:"name"`
		Metric    string  `json:"metric"`
		Direction string  `json:"direction"`
		Target    float64 `json:"target"`
	} `json:"criteria"`
	RestrictAccess *bool  `json:"restrict_access"`
	DataHandling   string `json:"data_handling"`
	KeepDays       int    `json:"keep_days"`
	Note           string `json:"note"`
}

func (s *server) createPilot(w http.ResponseWriter, r *http.Request) {
	if !s.pilotBusiness(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the business direction can create a pilot")
		return
	}
	var in pilotBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	crit := make([]pilots.CriterionInput, 0, len(in.Criteria))
	for _, c := range in.Criteria {
		crit = append(crit, pilots.CriterionInput{Name: c.Name, Metric: c.Metric, Direction: c.Direction, Target: c.Target})
	}
	p, err := s.Pilots.Create(r.Context(), s.org(r), s.actor(r), pilots.Input{Name: in.Name, SponsorID: in.SponsorID, StartDate: in.StartDate,
		DecisionDate: in.DecisionDate, BudgetUSD: in.BudgetUSD, Offices: in.Offices, Participants: in.Participants, Criteria: crit, Restrict: in.RestrictAccess,
		DataHandling: in.DataHandling, KeepDays: in.KeepDays, Note: in.Note})
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, s.pilotOutOf(p))
}

// pilotFor loads a pilot the viewer may see (direction or its sponsor); anyone else gets 404.
func (s *server) pilotFor(w http.ResponseWriter, r *http.Request) (pilots.Pilot, bool) {
	p, err := s.Pilots.Get(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return p, false
	}
	if !s.pilotDirection(r) && !s.pilotSponsor(r, p) {
		s.fail(w, pilots.ErrNotFound)
		return p, false
	}
	return p, true
}

func (s *server) getPilot(w http.ResponseWriter, r *http.Request) {
	p, ok := s.pilotFor(w, r)
	if !ok {
		return
	}
	d, err := s.Pilots.Dashboard(r.Context(), s.org(r), p.ID)
	if err != nil {
		s.fail(w, err)
		return
	}
	mayDecide := p.Open() && (s.pilotBusiness(r) || s.pilotSponsor(r, p))
	writeJSON(w, http.StatusOK, map[string]any{"pilot": s.pilotOutOf(p), "dashboard": d, "can_decide": mayDecide,
		"can_convert": p.Open() && s.pilotFinance(r), "can_edit": mayDecide})
}

func (s *server) updatePilot(w http.ResponseWriter, r *http.Request) {
	p, ok := s.pilotFor(w, r)
	if !ok {
		return
	}
	if !s.pilotBusiness(r) && !s.pilotSponsor(r, p) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the sponsor and the business direction can change a pilot")
		return
	}
	var in struct {
		Participants *[]string `json:"participants"`
		Offices      *[]string `json:"offices"`
		BudgetUSD    *float64  `json:"budget_usd"`
		Note         *string   `json:"note"`
		DataHandling *string   `json:"data_handling"`
		KeepDays     *int      `json:"keep_days"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	np, err := s.Pilots.Update(r.Context(), s.org(r), s.actor(r), p.ID, pilots.Update{Participants: in.Participants, Offices: in.Offices, BudgetUSD: in.BudgetUSD,
		Note: in.Note, DataHandling: in.DataHandling, KeepDays: in.KeepDays})
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.pilotOutOf(np))
}

func (s *server) pilotManualValue(w http.ResponseWriter, r *http.Request) {
	p, ok := s.pilotFor(w, r)
	if !ok {
		return
	}
	if !s.pilotBusiness(r) && !s.pilotSponsor(r, p) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the sponsor and the business direction can enter a value")
		return
	}
	var in struct {
		Value float64 `json:"value"`
		Note  string  `json:"note"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	np, err := s.Pilots.RecordManual(r.Context(), s.org(r), s.actor(r), p.ID, chi.URLParam(r, "cid"), in.Value, in.Note)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.pilotOutOf(np))
}

// pilotEndPreview shows what ending the pilot would do with the data (the contract's data handling): who can still download the
// export, when the deletion would happen, and whether a legal hold would stop it. Nothing is done.
func (s *server) pilotEndPreview(w http.ResponseWriter, r *http.Request) {
	p, ok := s.pilotFor(w, r)
	if !ok {
		return
	}
	if !s.pilotBusiness(r) && !s.pilotSponsor(r, p) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the sponsor and the business direction can see this")
		return
	}
	pl, err := s.Pilots.EndPreview(r.Context(), s.org(r), p.ID)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, pl)
}

// pilotOwner: only the owner of the company may end a pilot whose data is deleted. Without accounts the one workspace is the
// owner's (as in viewer()).
func (s *server) pilotOwner(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.Role == auth.RoleOwner
}

// pilotDecideFail explains in plain words why a pilot could not be ended with deletion.
func (s *server) pilotDecideFail(w http.ResponseWriter, r *http.Request, err error) {
	var be *pilots.BlockedError
	switch {
	case errors.Is(err, pilots.ErrOwnerOnly):
		codeMsg(w, http.StatusForbidden, "pilot_owner_only", pilotMsg(s.orgLocaleCode(r.Context()), "owner", nil))
	case errors.Is(err, pilots.ErrNameMismatch):
		codeMsg(w, http.StatusBadRequest, "pilot_confirm_name", pilotMsg(s.orgLocaleCode(r.Context()), "name", nil))
	case errors.As(err, &be):
		codeMsg(w, http.StatusConflict, "pilot_delete_blocked", pilotMsg(s.orgLocaleCode(r.Context()), "blocked", be.Reasons))
	default:
		s.fail(w, err)
	}
}

func codeMsg(w http.ResponseWriter, status int, code, msg string) {
	writeJSON(w, status, map[string]string{"error": msg, "code": code, "message": msg})
}

var pilotBlockText = map[string]map[string]string{
	"es": {pilots.BlockConverted: "un piloto ya se convirtió en contrato", pilots.BlockOtherPilot: "hay otro piloto abierto", pilots.BlockPaidPlan: "la empresa tiene un plan de pago",
		pilots.BlockDepartments: "hay departamentos fuera del piloto que se usan", pilots.BlockUnverified: "no se pudo comprobar si la empresa se usa fuera del piloto"},
	"en": {pilots.BlockConverted: "a pilot already became a contract", pilots.BlockOtherPilot: "another pilot is open", pilots.BlockPaidPlan: "the company has a paid plan",
		pilots.BlockDepartments: "departments outside the pilot are in use", pilots.BlockUnverified: "it could not be checked whether the company is used outside the pilot"},
	"pt": {pilots.BlockConverted: "um piloto já virou contrato", pilots.BlockOtherPilot: "há outro piloto aberto", pilots.BlockPaidPlan: "a empresa tem um plano pago",
		pilots.BlockDepartments: "há departamentos fora do piloto que estão em uso", pilots.BlockUnverified: "não foi possível verificar se a empresa é usada fora do piloto"},
}

func pilotMsg(lang, kind string, reasons []string) string {
	if lang != "en" && lang != "pt" {
		lang = "es"
	}
	if lang == "pt" {
		switch kind {
		case "owner":
			return "Somente o dono da empresa pode encerrar um piloto cujos dados são apagados. Peça a ele que faça isso."
		case "name":
			return "Para encerrar um piloto cujos dados são apagados, digite o nome exato da empresa."
		}
		parts := make([]string, 0, len(reasons))
		for _, r := range reasons {
			parts = append(parts, pilotBlockText[lang][r])
		}
		return "Não é possível apagar as informações da empresa porque ela é usada fora do piloto: " + strings.Join(parts, "; ") + ". Altere o tratamento dos dados para conservá-los ou resolva isso primeiro."
	}
	es := lang == "es"
	switch kind {
	case "owner":
		if es {
			return "Solo el dueño de la empresa puede terminar un piloto cuyos datos se borran. Pídele que lo haga."
		}
		return "Only the owner of the company can end a pilot whose data is deleted. Ask them to do it."
	case "name":
		if es {
			return "Para terminar un piloto cuyos datos se borran, escribe el nombre exacto de la empresa."
		}
		return "To end a pilot whose data is deleted, type the exact name of the company."
	}
	var parts []string
	for _, r := range reasons {
		parts = append(parts, pilotBlockText[lang][r])
	}
	if es {
		return "No se puede borrar la información de la empresa porque se usa fuera del piloto: " + strings.Join(parts, "; ") + ". Cambia el tratamiento de los datos a conservarlos o resuelve eso primero."
	}
	return "The company's data cannot be deleted because it is used outside the pilot: " + strings.Join(parts, "; ") + ". Change the data handling to keep it, or resolve that first."
}

func (s *server) decidePilot(w http.ResponseWriter, r *http.Request) {
	p, ok := s.pilotFor(w, r)
	if !ok {
		return
	}
	var in struct {
		Outcome         string `json:"outcome"`
		Note            string `json:"note"`
		NewDecisionDate string `json:"new_decision_date"`
		ConfirmOrgName  string `json:"confirm_org_name"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	switch in.Outcome {
	case pilots.DecideConvert:
		if !s.pilotFinance(r) { // the contract is finance's
			codeErr(w, http.StatusForbidden, "forbidden", "only finance can turn a pilot into the contract")
			return
		}
	default:
		if !s.pilotBusiness(r) && !s.pilotSponsor(r, p) {
			codeErr(w, http.StatusForbidden, "forbidden", "only the sponsor and the business direction decide on a pilot")
			return
		}
	}
	np, err := s.Pilots.Decide(r.Context(), s.org(r), s.actor(r), p.ID, pilots.DecideInput{Outcome: in.Outcome, Note: in.Note, NewDecisionDate: in.NewDecisionDate,
		ByOwner: s.pilotOwner(r), ConfirmName: in.ConfirmOrgName})
	if err != nil {
		s.pilotDecideFail(w, r, err)
		return
	}
	writeJSON(w, http.StatusOK, s.pilotOutOf(np))
}
