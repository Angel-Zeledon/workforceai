package api

import (
	"io"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/contentops"
	"aiworkforce/backend/internal/directionops"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/projects"
)

// Marketing/Comunicación and Dirección/PMO (docs/auditoria-negocio/departamentos/marketing-y-direccion.md). The
// services decide who sees what (bizrec.Guard: a department's records to its members, a sealed board pack only to the
// people named, an embargoed piece only to its office); the routes only ask for the usual read or write permission.

func (s *server) bizActor(r *http.Request) bizrec.Actor {
	a := bizrec.Actor{ID: s.actor(r), Admin: true, Open: !s.AuthEnabled}
	if s.AuthEnabled {
		p, ok := auth.PrincipalFrom(r.Context())
		a.ID, a.Admin = p.UserID, ok && p.Role.Has(auth.PermOrgManage)
	}
	return a
}

func (s *server) mountContentOps(r chi.Router) {
	if s.Content == nil {
		return
	}
	read, write := s.can(auth.PermRequestsRead), s.can(auth.PermRequestsCreate)
	r.With(read).Get("/claims", s.listClaims)
	r.With(write).Post("/claims", s.createClaim)
	r.With(write).Patch("/claims/{id}", s.updateClaim)
	r.With(write).Post("/claims/{id}/approve", s.approveClaim)
	r.With(write).Post("/claims/{id}/withdraw", s.withdrawClaim)
	r.With(write).Post("/content/review", s.reviewContent)
	r.With(read).Get("/brand-voice", s.getVoice)
	r.With(write).Put("/brand-voice", s.putVoice)
	r.With(read).Get("/brand-voice/history", s.voiceHistory)
	r.With(write).Post("/brand-voice/{id}/restore", s.restoreVoice)
	r.With(write).Post("/brand-voice/test", s.testVoice)
	r.With(read).Get("/editorial", s.editorialCalendar)
	r.With(read).Get("/editorial/search", s.editorialSearch)
	r.With(read).Get("/editorial/market-dates", s.marketDates)
	r.With(write).Post("/editorial/market-dates", s.preloadMarketDates)
	r.With(write).Post("/editorial", s.createPiece)
	r.With(write).Patch("/editorial/{id}", s.updatePiece)
	r.With(write).Post("/editorial/{id}/move", s.movePiece)
	r.With(write).Post("/editorial/{id}/lift-embargo", s.liftEmbargo)
	r.With(write).Post("/editorial/{id}/confirm-dates", s.confirmDates)
	r.With(read).Get("/ai-content", s.aiRegister)
	r.With(read).Get("/ai-content/policy", s.aiPolicy)
	r.With(write).Put("/ai-content/policy", s.putAIPolicy)
	r.With(write).Post("/ai-content", s.registerAI)
	r.With(write).Post("/ai-content/{id}/review", s.reviewAI)
	r.With(write).Post("/comments/classify", s.classifyComments)
}

func (s *server) listClaims(w http.ResponseWriter, r *http.Request) {
	l, err := s.Content.ListClaims(r.Context(), s.org(r), s.bizActor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"claims": list(l)})
}

func (s *server) createClaim(w http.ResponseWriter, r *http.Request) {
	var in contentops.ClaimInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	c, err := s.Content.CreateClaim(r.Context(), s.org(r), s.bizActor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, c)
}

func (s *server) updateClaim(w http.ResponseWriter, r *http.Request) {
	var in contentops.ClaimInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	c, err := s.Content.UpdateClaim(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, c)
}

func (s *server) approveClaim(w http.ResponseWriter, r *http.Request) {
	c, err := s.Content.ApproveClaim(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, c)
}

func (s *server) withdrawClaim(w http.ResponseWriter, r *http.Request) {
	c, err := s.Content.WithdrawClaim(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, c)
}

// reviewContent is the single check of a piece: its claims against the library of the office and, when the office has
// a brand voice, the voice test for the channel. Nothing is published or changed.
func (s *server) reviewContent(w http.ResponseWriter, r *http.Request) {
	var in struct {
		contentops.CheckInput
		Channel string `json:"channel"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	a, org := s.bizActor(r), s.org(r)
	cl, err := s.Content.Check(r.Context(), org, a, in.CheckInput)
	if err != nil {
		s.fail(w, err)
		return
	}
	out := map[string]any{"claims": cl}
	if vo, ok, err := s.Content.ActiveVoice(r.Context(), org, a, in.OfficeID); err == nil && ok {
		out["voice"] = contentops.ScoreVoice(in.Text, in.Channel, vo)
	}
	writeJSON(w, 200, out)
}

func (s *server) getVoice(w http.ResponseWriter, r *http.Request) {
	v, ok, err := s.Content.ActiveVoice(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("office_id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	if !ok {
		writeJSON(w, 200, map[string]any{"voice": nil})
		return
	}
	writeJSON(w, 200, map[string]any{"voice": v})
}

func (s *server) putVoice(w http.ResponseWriter, r *http.Request) {
	var in contentops.VoiceInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.Content.SaveVoice(r.Context(), s.org(r), s.bizActor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, v)
}

func (s *server) voiceHistory(w http.ResponseWriter, r *http.Request) {
	h, err := s.Content.VoiceHistory(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("office_id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"versions": list(h)})
}

func (s *server) restoreVoice(w http.ResponseWriter, r *http.Request) {
	v, err := s.Content.RestoreVoice(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, v)
}

func (s *server) testVoice(w http.ResponseWriter, r *http.Request) {
	var in contentops.VoiceTestInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	sc, err := s.Content.VoiceTest(r.Context(), s.org(r), s.bizActor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, sc)
}

func bizDay(v string, def time.Time) time.Time {
	if t, err := time.Parse("2006-01-02", v); err == nil {
		return t
	}
	return def
}

func (s *server) editorialCalendar(w http.ResponseWriter, r *http.Request) {
	now := time.Now().UTC()
	from := bizDay(r.URL.Query().Get("from"), time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC))
	to := bizDay(r.URL.Query().Get("to"), from.AddDate(0, 1, -1))
	if to.Sub(from) > 400*24*time.Hour {
		s.fail(w, bizrec.Invalid("the range is too long"))
		return
	}
	l, err := s.Content.Calendar(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("office_id"), from, to)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"entries": list(l)})
}

func (s *server) editorialSearch(w http.ResponseWriter, r *http.Request) {
	l, err := s.Content.SearchItems(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("q"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"items": list(l)})
}

func (s *server) marketDates(w http.ResponseWriter, r *http.Request) {
	year, _ := strconv.Atoi(r.URL.Query().Get("year"))
	if year == 0 {
		year = time.Now().UTC().Year()
	}
	writeJSON(w, 200, map[string]any{"dates": list(contentops.MarketDates(r.URL.Query().Get("country"), year)), "confirm_dates": true})
}

func (s *server) preloadMarketDates(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string `json:"office_id"`
		Country  string `json:"country"`
		Year     int    `json:"year"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	made, err := s.Content.PreloadMarketDates(r.Context(), s.org(r), s.bizActor(r), in.OfficeID, in.Country, in.Year)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"items": list(made)})
}

func (s *server) createPiece(w http.ResponseWriter, r *http.Request) {
	var in contentops.ItemInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	it, err := s.Content.CreateItem(r.Context(), s.org(r), s.bizActor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, it)
}

func (s *server) updatePiece(w http.ResponseWriter, r *http.Request) {
	var in contentops.ItemInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	it, err := s.Content.UpdateItem(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, it)
}

func (s *server) movePiece(w http.ResponseWriter, r *http.Request) {
	var in struct {
		To   string `json:"to"`
		Note string `json:"note"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	it, err := s.Content.Move(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in.To, in.Note)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, it)
}

func (s *server) liftEmbargo(w http.ResponseWriter, r *http.Request) {
	it, err := s.Content.LiftEmbargo(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, it)
}

func (s *server) confirmDates(w http.ResponseWriter, r *http.Request) {
	var in struct {
		PublishAt string `json:"publish_at"`
	}
	_ = s.decode(w, r, &in)
	it, err := s.Content.ConfirmDates(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in.PublishAt)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, it)
}

func (s *server) aiRegister(w http.ResponseWriter, r *http.Request) {
	l, err := s.Content.AIRegister(r.Context(), s.org(r), s.bizActor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"entries": list(l)})
}

func (s *server) aiPolicy(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, 200, s.Content.LabelPolicyOf(r.Context(), s.org(r)))
}

func (s *server) putAIPolicy(w http.ResponseWriter, r *http.Request) {
	var in contentops.LabelPolicy
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	p, err := s.Content.SetLabelPolicy(r.Context(), s.org(r), s.bizActor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, p)
}

func (s *server) registerAI(w http.ResponseWriter, r *http.Request) {
	var in contentops.AIInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	res, err := s.Content.RegisterAI(r.Context(), s.org(r), s.bizActor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, res)
}

func (s *server) reviewAI(w http.ResponseWriter, r *http.Request) {
	e, err := s.Content.ReviewAI(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, e)
}

func (s *server) classifyComments(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Comments []string `json:"comments"`
		Text     string   `json:"text"` // one comment per line
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if len(in.Comments) == 0 && in.Text != "" {
		in.Comments = strings.Split(in.Text, "\n")
	}
	if len(in.Comments) == 0 {
		s.fail(w, bizrec.Invalid("write the comments to classify"))
		return
	}
	writeJSON(w, 200, contentops.ClassifyComments(in.Comments))
}

// ---- Dirección / PMO ----

func (s *server) mountDirectionOps(r chi.Router) {
	if s.Direction == nil {
		return
	}
	read, write := s.can(auth.PermRequestsRead), s.can(auth.PermRequestsCreate)
	r.With(write).Post("/agreements/capture", s.captureAgreements)
	r.With(read).Get("/agreements/pending", s.pendingAgreements)
	r.With(read).Get("/agreements/reminders", s.agreementReminders)
	r.With(write).Patch("/agreements/{id}", s.updateAgreement)
	r.With(read).Get("/okr", s.okrOverview)
	r.With(write).Post("/okr/objectives", s.createObjective)
	r.With(write).Post("/okr/objectives/{id}/close", s.closeObjective)
	r.With(write).Post("/okr/key-results", s.createKR)
	r.With(write).Post("/okr/key-results/{id}/checkin", s.checkinKR)
	r.With(read).Get("/okr/key-results/{id}/history", s.historyKR)
	r.With(read).Get("/portfolio", s.portfolio)
	r.With(read).Get("/portfolio/report", s.portfolioReport)
	r.With(write).Post("/portfolio/declare", s.declareStatus)
	r.With(write).Post("/plans/import", s.importPlan)
	r.With(read).Get("/board-packs", s.listPacksBoard)
	r.With(write).Post("/board-packs", s.createPackBoard)
	r.With(read).Get("/board-packs/{id}", s.getPackBoard)
	r.With(write).Patch("/board-packs/{id}", s.updatePackBoard)
	r.With(write).Post("/board-packs/{id}/release", s.releasePackBoard)
	r.With(write).Post("/board-packs/{id}/revise", s.revisePackBoard)
	r.With(read).Get("/budget/template", s.budgetTemplate)
	r.With(read).Get("/budget/consolidated", s.budgetConsolidated)
	r.With(read).Get("/budget/{office}/{year}", s.getBudgetSheet)
	r.With(write).Put("/budget/{office}/{year}", s.saveBudget)
	r.With(write).Post("/budget/{office}/{year}/import", s.importBudget)
	r.With(write).Post("/budget/{office}/{year}/submit", s.submitBudget)
}

func (s *server) captureAgreements(w http.ResponseWriter, r *http.Request) {
	var in directionops.CaptureInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	res, err := s.Direction.Capture(r.Context(), s.org(r), s.bizActor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, res)
}

func (s *server) pendingAgreements(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	l, err := s.Direction.Pending(r.Context(), s.org(r), s.bizActor(r), q.Get("office_id"), q.Get("series"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"agreements": list(l)})
}

func (s *server) agreementReminders(w http.ResponseWriter, r *http.Request) {
	days, _ := strconv.Atoi(r.URL.Query().Get("days"))
	l, err := s.Direction.Reminders(r.Context(), s.org(r), s.bizActor(r), days)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"reminders": list(l)})
}

func (s *server) updateAgreement(w http.ResponseWriter, r *http.Request) {
	var in directionops.AgreementPatch
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	a, err := s.Direction.UpdateAgreement(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, a)
}

func (s *server) okrOverview(w http.ResponseWriter, r *http.Request) {
	o, err := s.Direction.Overview(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("office_id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, o)
}

func (s *server) createObjective(w http.ResponseWriter, r *http.Request) {
	var in directionops.ObjectiveInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	o, err := s.Direction.CreateObjective(r.Context(), s.org(r), s.bizActor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, o)
}

func (s *server) closeObjective(w http.ResponseWriter, r *http.Request) {
	o, err := s.Direction.CloseObjective(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, o)
}

func (s *server) createKR(w http.ResponseWriter, r *http.Request) {
	var in directionops.KRInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	k, err := s.Direction.CreateKeyResult(r.Context(), s.org(r), s.bizActor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, k)
}

func (s *server) checkinKR(w http.ResponseWriter, r *http.Request) {
	var in directionops.CheckinInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	c, k, err := s.Direction.Checkin(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"checkin": c, "key_result": k})
}

func (s *server) historyKR(w http.ResponseWriter, r *http.Request) {
	h, err := s.Direction.History(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"checkins": list(h)})
}

// projectFacts lists the projects the person sees (D3 applies, like GET /projects) as the facts the weekly status needs.
func (s *server) projectFacts(r *http.Request) ([]directionops.ProjectFacts, error) {
	if s.Projects == nil {
		return []directionops.ProjectFacts{}, nil
	}
	ps, err := s.Projects.List(r.Context())
	if err != nil {
		return nil, err
	}
	ws := s.work(r)
	out := []directionops.ProjectFacts{}
	for _, p := range ps {
		ok, err := s.projectSeen(r, ws, p)
		if err != nil {
			return nil, err
		}
		if !ok || p.Status == projects.StatusDraft {
			continue
		}
		out = append(out, directionops.ProjectFacts{ID: p.ID, Name: p.Name, OfficeID: p.OfficeID, Status: p.Status, TasksDone: p.TasksDone, TasksTotal: p.TasksTotal, Failed: p.Failed,
			Awaiting: p.Awaiting, NeedsInput: p.NeedsInput, BudgetUSD: p.BudgetUSD, SpentUSD: p.SpentUSD, DeadlineAt: p.DeadlineAt, FinishedAt: p.FinishedAt})
	}
	return out, nil
}

func (s *server) portfolio(w http.ResponseWriter, r *http.Request) {
	facts, err := s.projectFacts(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	p, err := s.Direction.Portfolio(r.Context(), s.org(r), s.bizActor(r), facts)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, p)
}

func (s *server) portfolioReport(w http.ResponseWriter, r *http.Request) {
	facts, err := s.projectFacts(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	p, err := s.Direction.Portfolio(r.Context(), s.org(r), s.bizActor(r), facts)
	if err != nil {
		s.fail(w, err)
		return
	}
	w.Header().Set("Content-Type", "text/markdown; charset=utf-8")
	_, _ = io.WriteString(w, p.Render())
}

func (s *server) declareStatus(w http.ResponseWriter, r *http.Request) {
	var in directionops.DeclareInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	facts, err := s.projectFacts(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	computed := ""
	for _, f := range facts {
		if f.ID == in.ProjectID {
			computed, _ = directionops.ComputeRAG(f, time.Now().UTC())
			if in.OfficeID == "" {
				in.OfficeID = f.OfficeID // the office of the project decides who may report it
			}
		}
	}
	if computed == "" {
		s.fail(w, bizrec.NotFound("project"))
		return
	}
	if err := s.Direction.Declare(r.Context(), s.org(r), s.bizActor(r), in, computed); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]string{"status": "ok", "computed": computed})
}

// importPlan reads a plan sent as the raw body of an Excel (xlsx), CSV or MS Project (xml) file. With
// create_template=1 it also saves it as a project template the person starts a project from.
func (s *server) importPlan(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, 10<<20)
	data, err := io.ReadAll(r.Body)
	if err != nil {
		s.fail(w, errTooLarge)
		return
	}
	q := r.URL.Query()
	name := strings.TrimSpace(q.Get("name"))
	var plan directionops.ImportedPlan
	switch strings.ToLower(q.Get("format")) {
	case "xlsx":
		plan, err = directionops.ParsePlanXLSX(data, name)
	case "csv":
		plan, err = directionops.ParsePlanCSV(data, name)
	case "xml", "mspdi":
		plan, err = directionops.ParsePlanMSProjectXML(data)
		if name != "" {
			plan.Name = name
		}
	default:
		err = bizrec.Invalid("format is xlsx, csv or xml")
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	out := map[string]any{"plan": plan, "progress": plan.PlanProgress()}
	if q.Get("create_template") == "1" && s.Projects != nil {
		in := planTemplate(plan)
		t, err := s.Projects.CreateTemplate(r.Context(), in)
		if err != nil {
			s.fail(w, err)
			return
		}
		out["template"] = map[string]any{"id": t.ID, "name": t.Name}
	}
	writeJSON(w, 200, out)
}

// planTemplate turns an imported plan into a project template: each first-level task with sub-tasks is an objective,
// the others go to one; dependencies follow the predecessors of the file.
func planTemplate(p directionops.ImportedPlan) projects.TemplateInput {
	name := p.Name
	if name == "" {
		name = "Plan importado"
	}
	node := func(t directionops.PlanTask) projects.TemplateNode {
		n := projects.TemplateNode{Key: t.Key, Title: t.Name, Agent: "operations", Complexity: "M", Deps: t.Predecessors}
		if t.Milestone {
			n.Kind = projects.KindMilestone
			n.Agent, n.Complexity = "", ""
		}
		return n
	}
	var objs []projects.TemplateObjective
	cur := -1
	for i, t := range p.Tasks {
		parent := i+1 < len(p.Tasks) && p.Tasks[i+1].Level > t.Level
		if t.Level <= 1 && parent || cur < 0 {
			objs = append(objs, projects.TemplateObjective{Key: "o" + strconv.Itoa(len(objs)+1), Title: t.Name,
				Workflows: []projects.TemplateWorkflow{{Key: "w" + strconv.Itoa(len(objs)+1), Title: t.Name}}})
			cur = len(objs) - 1
			if parent {
				continue // a phase is the objective, not a task
			}
		}
		wf := &objs[cur].Workflows[0]
		wf.Nodes = append(wf.Nodes, node(t))
	}
	// dependencies must point to nodes that exist (a phase is not a node)
	have := map[string]bool{}
	for _, o := range objs {
		for _, n := range o.Workflows[0].Nodes {
			have[n.Key] = true
		}
	}
	for oi := range objs {
		ns := objs[oi].Workflows[0].Nodes
		for ni := range ns {
			var deps []string
			for _, d := range ns[ni].Deps {
				if have[d] {
					deps = append(deps, d)
				}
			}
			ns[ni].Deps = deps
		}
	}
	var keep []projects.TemplateObjective
	for _, o := range objs {
		if len(o.Workflows[0].Nodes) > 0 {
			keep = append(keep, o)
		}
	}
	return projects.TemplateInput{Name: name, Description: "Importado de un archivo de plan.", Objectives: keep}
}

// ---- board packs ----

func (s *server) listPacksBoard(w http.ResponseWriter, r *http.Request) {
	l, err := s.Direction.ListPacks(r.Context(), s.org(r), s.bizActor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"packs": list(l), "draft_retention_days": directionops.DraftRetentionDays})
}

func (s *server) createPackBoard(w http.ResponseWriter, r *http.Request) {
	var in directionops.PackInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	p, err := s.Direction.CreatePack(r.Context(), s.org(r), s.bizActor(r), in, 0)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, p)
}

func (s *server) getPackBoard(w http.ResponseWriter, r *http.Request) {
	p, err := s.Direction.GetPack(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, p)
}

func (s *server) updatePackBoard(w http.ResponseWriter, r *http.Request) {
	var in directionops.PackInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	p, err := s.Direction.UpdatePack(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, p)
}

func (s *server) releasePackBoard(w http.ResponseWriter, r *http.Request) {
	p, err := s.Direction.ReleasePack(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, p)
}

func (s *server) revisePackBoard(w http.ResponseWriter, r *http.Request) {
	p, err := s.Direction.RevisePack(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, p)
}

// ---- budget capture ----

func (s *server) budgetTemplate(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	year, _ := strconv.Atoi(q.Get("year"))
	if year < 2000 || year > 2100 {
		year = time.Now().UTC().Year() + 1
	}
	var cats []string
	if c := strings.TrimSpace(q.Get("categories")); c != "" {
		cats = strings.Split(c, ",")
	}
	name := strings.TrimSpace(q.Get("office_name"))
	if len(name) > 80 {
		name = name[:80]
	}
	b, err := directionops.BudgetTemplateXLSX(name, year, cats)
	if err != nil {
		s.fail(w, err)
		return
	}
	w.Header().Set("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
	w.Header().Set("Content-Disposition", `attachment; filename="presupuesto-`+strconv.Itoa(year)+`.xlsx"`)
	_, _ = w.Write(b)
}

func budgetKey(r *http.Request) (string, int, error) {
	y, err := strconv.Atoi(chi.URLParam(r, "year"))
	if err != nil {
		return "", 0, bizrec.Invalid("year is not valid")
	}
	return chi.URLParam(r, "office"), y, nil
}

func (s *server) saveBudget(w http.ResponseWriter, r *http.Request) {
	office, year, err := budgetKey(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	var in directionops.BudgetSheet
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	b, issues, err := s.Direction.SaveSheet(r.Context(), s.org(r), s.bizActor(r), office, year, in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"sheet": b, "issues": list(issues), "total": b.SheetTotal()})
}

func (s *server) importBudget(w http.ResponseWriter, r *http.Request) {
	office, year, err := budgetKey(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	r.Body = http.MaxBytesReader(w, r.Body, 10<<20)
	data, rerr := io.ReadAll(r.Body)
	if rerr != nil {
		s.fail(w, errTooLarge)
		return
	}
	in, err := directionops.ParseBudgetXLSX(data)
	if err != nil {
		s.fail(w, err)
		return
	}
	b, issues, err := s.Direction.SaveSheet(r.Context(), s.org(r), s.bizActor(r), office, year, in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"sheet": b, "issues": list(issues), "total": b.SheetTotal()})
}

func (s *server) submitBudget(w http.ResponseWriter, r *http.Request) {
	office, year, err := budgetKey(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	b, err := s.Direction.SubmitSheet(r.Context(), s.org(r), s.bizActor(r), office, year)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, b)
}

func (s *server) budgetConsolidated(w http.ResponseWriter, r *http.Request) {
	year, _ := strconv.Atoi(r.URL.Query().Get("year"))
	if year < 2000 || year > 2100 {
		s.fail(w, domain.ErrInvalid)
		return
	}
	var expected []string
	if e := strings.TrimSpace(r.URL.Query().Get("expected")); e != "" {
		expected = strings.Split(e, ",")
	}
	c, err := s.Direction.Consolidate(r.Context(), s.org(r), s.bizActor(r), year, expected)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, c)
}

func (s *server) getBudgetSheet(w http.ResponseWriter, r *http.Request) {
	office, year, err := budgetKey(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	b, issues, err := s.Direction.Sheet(r.Context(), s.org(r), s.bizActor(r), office, year)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"sheet": b, "issues": list(issues), "total": b.SheetTotal()})
}
