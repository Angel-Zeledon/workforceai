package api

import (
	"bytes"
	"context"
	"errors"
	"io"
	"net/http"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/agentbuilder"
	"aiworkforce/backend/internal/agentimport"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/demodata"
	"aiworkforce/backend/internal/deptdefaults"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/intake"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/requestlib"
	"aiworkforce/backend/internal/roles"
)

// "Crear un agente" (internal/agentbuilder) and the importer of agents from other platforms (internal/agentimport):
//
//	GET  /agent-builder/offices                      the departments where the caller may write a draft (and whether they lead them)
//	GET  /agent-builder/offices/{id}/options         what the department allows: tools (with class), folders, ceiling, roles
//	GET  /agent-builder/drafts?office_id=            drafts the caller may see (the author's own; a leader sees the department's)
//	POST /agent-builder/drafts                       {office_id, spec}: a new draft
//	GET  /agent-builder/drafts/{id}                  the draft + what is missing + what the caller may do
//	PUT  /agent-builder/drafts/{id}                  {spec}: only the author, while it is being written
//	POST /agent-builder/drafts/{id}/preview          {prompt}: try it against practice data (no tool runs, nothing is sent)
//	POST /agent-builder/drafts/{id}/propose          the author sends it to the leader (employees' only way to an agent)
//	POST /agent-builder/drafts/{id}/approve          the leader, never the proposer: {note} creates the agent (held in test)
//	POST /agent-builder/drafts/{id}/reject           the leader: {note}
//	POST /agent-builder/drafts/{id}/finish           the leader turns their own draft into an agent
//	PUT  /agent-builder/drafts/{id}/knowledge/{n}    {done}: ticks a file of the upload checklist
//	POST /agent-builder/import?office_id=&format=    the raw file (custom GPT, Copilot Studio, M365 manifest, prompts): one draft per agent
//
// The agent that comes out is created through the normal hiring path and is born held in test: the ficha, the promotion
// path and the mandatory evaluations of its department still apply. Nothing here enables a tool that the department does
// not allow; the actions of an imported agent are only proposals for the administrator.

func (s *server) mountAgentBuilder(r chi.Router) {
	if s.builder == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/agent-builder/offices", s.abOffices)
	r.With(read).Get("/agent-builder/offices/{id}/options", s.abOptions)
	r.With(read).Get("/agent-builder/drafts", s.abList)
	r.With(read).Post("/agent-builder/drafts", s.abCreate)
	r.With(read).Get("/agent-builder/drafts/{id}", s.abGet)
	r.With(read).Put("/agent-builder/drafts/{id}", s.abUpdate)
	r.With(read).Post("/agent-builder/drafts/{id}/preview", s.abPreview)
	r.With(read).Post("/agent-builder/drafts/{id}/propose", s.abAct)
	r.With(read).Post("/agent-builder/drafts/{id}/approve", s.abAct)
	r.With(read).Post("/agent-builder/drafts/{id}/reject", s.abAct)
	r.With(read).Post("/agent-builder/drafts/{id}/finish", s.abAct)
	r.With(read).Put("/agent-builder/drafts/{id}/knowledge/{n}", s.abKnowledge)
	r.With(read).Post("/agent-builder/import", s.abImport)
}

// newAgentBuilder wires the service to this server (the policy, the hiring path and the practice panel live here).
func (s *server) newAgentBuilder() *agentbuilder.Service {
	cfg := agentbuilder.Config{Store: s.AgentBuilderStore, OrgID: s.Cfg.OrgID, Policy: builderPolicy{s}, Creator: builderCreator{s}}
	if s.Runtime != nil {
		cfg.Previewer = builderPreviewer{s}
	}
	if s.Rec != nil {
		rec := s.Rec
		cfg.Audit = func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "agent_builder", EntityID: id, Details: d})
		}
	}
	return agentbuilder.New(cfg)
}

// ---- who the caller is in a department ----

func (s *server) abModel(r *http.Request) *offices.Model {
	if s.Offices == nil {
		return nil
	}
	m, err := s.Offices.Fresh(r.Context(), s.org(r))
	if err != nil {
		return nil
	}
	return m
}

// abActor works out what the caller is in the department: a member may write a draft; the leader (or the direction) creates.
func (s *server) abActor(r *http.Request, m *offices.Model, office string) agentbuilder.Actor {
	v := s.viewer(r)
	a := agentbuilder.Actor{UserID: s.actor(r)}
	if m == nil {
		return a
	}
	if s.AuthEnabled {
		if p, ok := auth.PrincipalFrom(r.Context()); !ok || p.Role == auth.RoleViewer {
			return a // a viewer reads nothing here and writes nothing
		}
	}
	a.Leads = m.CanAdminister(v, office)
	a.Member = a.Leads || (v.UserID != "" && m.IsMember(v.UserID, office)) || !s.AuthEnabled
	return a
}

func (s *server) abFail(w http.ResponseWriter, err error) {
	if ic := agentimport.CodeOf(err); ic != "" {
		status := http.StatusBadRequest
		if ic == agentimport.CodeTooLarge {
			status = http.StatusRequestEntityTooLarge
		}
		writeJSON(w, status, map[string]any{"code": ic, "error": ic})
		return
	}
	code := agentbuilder.CodeOf(err)
	if code == "" {
		s.fail(w, err)
		return
	}
	status := http.StatusBadRequest
	switch {
	case errors.Is(err, domain.ErrForbidden):
		status = http.StatusForbidden
	case errors.Is(err, domain.ErrNotFound):
		status = http.StatusNotFound
	case errors.Is(err, domain.ErrConflict):
		status = http.StatusConflict
	}
	body := map[string]any{"code": code, "error": code}
	if ps := agentbuilder.ProblemsOf(err); len(ps) > 0 {
		body["problems"] = ps
	}
	writeJSON(w, status, body)
}

// ---- screens ----

func (s *server) abOffices(w http.ResponseWriter, r *http.Request) {
	m := s.abModel(r)
	out := []map[string]any{}
	if m != nil {
		for _, o := range m.Offices() {
			a := s.abActor(r, m, o.ID)
			if a.Member || a.Leads {
				out = append(out, map[string]any{"id": o.ID, "name": o.Name, "leads": a.Leads})
			}
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"offices": out})
}

func (s *server) abOptions(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	m := s.abModel(r)
	opt, err := s.builder.Options(r.Context(), s.abActor(r, m, office), office)
	if err != nil {
		s.abFail(w, err)
		return
	}
	tpls := []map[string]any{}
	for _, t := range roles.All() {
		tpls = append(tpls, map[string]any{"id": t.ID, "title": map[string]string{"es": t.Text("es").Title, "en": t.Text("en").Title, "pt": t.Text("pt").Title}})
	}
	writeJSON(w, http.StatusOK, map[string]any{"tools": opt.Tools, "folders": opt.Folders, "ceiling": opt.Ceiling, "templates": tpls,
		"limits": map[string]int{"name": agentbuilder.MaxName, "title": agentbuilder.MaxTitle, "purpose": agentbuilder.MaxPurpose, "instructions": agentbuilder.MaxInstructions,
			"starters": agentbuilder.MaxStarters, "starter": agentbuilder.MaxStarterLen, "previews": agentbuilder.MaxPreviews, "preview_text": agentbuilder.MaxPreviewText,
			"import_bytes": agentimport.MaxBytes, "import_agents": agentimport.MaxItems}})
}

type abView struct {
	agentbuilder.Draft
	Problems   []agentbuilder.Problem `json:"problems"`
	Blocked    bool                   `json:"blocked"` // the text must be rewritten
	CanEdit    bool                   `json:"can_edit"`
	CanSend    bool                   `json:"can_propose"`
	CanMake    bool                   `json:"can_finish"`
	CanDecide  bool                   `json:"can_decide"`
	OfficeName string                 `json:"office_name"`
}

func (s *server) abPresent(r *http.Request, m *offices.Model, a agentbuilder.Actor, d agentbuilder.Draft, withProblems bool) abView {
	v := abView{Draft: d, Problems: []agentbuilder.Problem{}, Blocked: agentbuilder.Blocking(d.Findings)}
	if m != nil {
		if o, ok := m.Office(d.OfficeID); ok {
			v.OfficeName = o.Name
		}
	}
	mine := d.CreatedBy == a.UserID
	writing := d.Status == agentbuilder.StatusDraft || d.Status == agentbuilder.StatusRejected
	v.CanEdit = mine && writing
	v.CanSend = mine && writing
	v.CanMake = mine && writing && a.Leads
	v.CanDecide = a.Leads && d.Status == agentbuilder.StatusProposed && d.CreatedBy != a.UserID && d.ProposedBy != a.UserID
	if withProblems && d.Status != agentbuilder.StatusCreated {
		if ps, err := s.builder.Problems(r.Context(), a, d.ID); err == nil && ps != nil {
			v.Problems = ps
		}
	}
	return v
}

type abBody struct {
	OfficeID string            `json:"office_id"`
	Spec     agentbuilder.Spec `json:"spec"`
	Prompt   string            `json:"prompt"`
	Note     string            `json:"note"`
	Done     bool              `json:"done"`
}

func (s *server) abList(w http.ResponseWriter, r *http.Request) {
	office := strings.TrimSpace(r.URL.Query().Get("office_id"))
	m := s.abModel(r)
	out := []abView{}
	if office != "" {
		a := s.abActor(r, m, office)
		ds, err := s.builder.List(r.Context(), a, office)
		if err != nil {
			s.abFail(w, err)
			return
		}
		for _, d := range ds {
			out = append(out, s.abPresent(r, m, a, d, false))
		}
	} else if m != nil {
		for _, o := range m.Offices() {
			a := s.abActor(r, m, o.ID)
			if !a.Member && !a.Leads {
				continue
			}
			ds, err := s.builder.List(r.Context(), a, o.ID)
			if err != nil {
				s.abFail(w, err)
				return
			}
			for _, d := range ds {
				out = append(out, s.abPresent(r, m, a, d, false))
			}
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"drafts": out})
}

func (s *server) abCreate(w http.ResponseWriter, r *http.Request) {
	var in abBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m := s.abModel(r)
	a := s.abActor(r, m, in.OfficeID)
	d, err := s.builder.Create(r.Context(), a, in.OfficeID, in.Spec, nil)
	if err != nil {
		s.abFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, s.abPresent(r, m, a, d, true))
}

// abLoad finds the draft and the caller's standing in its department; it answers the error itself.
func (s *server) abLoad(w http.ResponseWriter, r *http.Request) (*offices.Model, agentbuilder.Actor, agentbuilder.Draft, bool) {
	id := chi.URLParam(r, "id")
	office, err := s.builder.OfficeOf(r.Context(), id)
	if err != nil {
		s.abFail(w, err)
		return nil, agentbuilder.Actor{}, agentbuilder.Draft{}, false
	}
	m := s.abModel(r)
	a := s.abActor(r, m, office)
	d, err := s.builder.Get(r.Context(), a, id)
	if err != nil {
		s.abFail(w, err)
		return nil, a, agentbuilder.Draft{}, false
	}
	return m, a, d, true
}

func (s *server) abGet(w http.ResponseWriter, r *http.Request) {
	m, a, d, ok := s.abLoad(w, r)
	if !ok {
		return
	}
	writeJSON(w, http.StatusOK, s.abPresent(r, m, a, d, true))
}

func (s *server) abUpdate(w http.ResponseWriter, r *http.Request) {
	var in abBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, a, _, ok := s.abLoad(w, r)
	if !ok {
		return
	}
	d, err := s.builder.Update(r.Context(), a, chi.URLParam(r, "id"), in.Spec)
	if err != nil {
		s.abFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.abPresent(r, m, a, d, true))
}

func (s *server) abPreview(w http.ResponseWriter, r *http.Request) {
	var in abBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	_, a, _, ok := s.abLoad(w, r)
	if !ok {
		return
	}
	out, d, err := s.builder.Preview(r.Context(), a, chi.URLParam(r, "id"), in.Prompt)
	if err != nil {
		s.abFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"output": out.Output, "would_use": out.WouldUse, "previews": d.Previews, "previews_left": agentbuilder.MaxPreviews - d.Previews})
}

func (s *server) abAct(w http.ResponseWriter, r *http.Request) {
	var in abBody
	if err := s.decodeOptional(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, a, _, ok := s.abLoad(w, r)
	if !ok {
		return
	}
	id := chi.URLParam(r, "id")
	var d agentbuilder.Draft
	var err error
	ctx := r.Context()
	switch {
	case strings.HasSuffix(r.URL.Path, "/propose"):
		d, err = s.builder.Propose(ctx, a, id)
	case strings.HasSuffix(r.URL.Path, "/approve"):
		d, err = s.builder.Approve(ctx, a, id, in.Note)
	case strings.HasSuffix(r.URL.Path, "/reject"):
		d, err = s.builder.Reject(ctx, a, id, in.Note)
	default:
		d, err = s.builder.Finish(ctx, a, id)
	}
	if err != nil {
		s.abFail(w, err)
		return
	}
	if s.Offices != nil {
		s.Offices.Invalidate(s.org(r))
	}
	writeJSON(w, http.StatusOK, s.abPresent(r, m, a, d, true))
}

func (s *server) abKnowledge(w http.ResponseWriter, r *http.Request) {
	var in abBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	n := 0
	for _, c := range chi.URLParam(r, "n") {
		if c < '0' || c > '9' || n > 1000 {
			s.abFail(w, errors.Join(domain.ErrInvalid))
			return
		}
		n = n*10 + int(c-'0')
	}
	m, a, _, ok := s.abLoad(w, r)
	if !ok {
		return
	}
	d, err := s.builder.SetKnowledge(r.Context(), a, chi.URLParam(r, "id"), n, in.Done)
	if err != nil {
		s.abFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.abPresent(r, m, a, d, true))
}

// abImport reads the raw file the person uploaded and makes one draft per agent in it. Nothing in the file is run, fetched
// or enabled; its text is cleaned and scanned and its actions become proposals for the administrator.
func (s *server) abImport(w http.ResponseWriter, r *http.Request) {
	office := strings.TrimSpace(r.URL.Query().Get("office_id"))
	m := s.abModel(r)
	a := s.abActor(r, m, office)
	if !a.Member && !a.Leads {
		s.abFail(w, domain.ErrNotFound)
		return
	}
	r.Body = http.MaxBytesReader(w, r.Body, agentimport.MaxBytes+1)
	raw, err := io.ReadAll(r.Body)
	if err != nil {
		s.abFail(w, &agentimport.Error{Code: agentimport.CodeTooLarge, Msg: "the file is too large"})
		return
	}
	res, err := agentimport.Parse(r.URL.Query().Get("format"), raw)
	if err != nil {
		s.abFail(w, err)
		return
	}
	drafts := []abView{}
	for i := range res.Items {
		it := res.Items[i]
		d, err := s.builder.Create(r.Context(), a, office, it.Spec, &it)
		if err != nil {
			s.abFail(w, err)
			return
		}
		drafts = append(drafts, s.abPresent(r, m, a, d, true))
	}
	writeJSON(w, http.StatusCreated, map[string]any{"format": res.Format, "drafts": drafts, "unmapped": res.Unmapped})
}

// ---- the policy: what the department allows ----

type builderPolicy struct{ s *server }

func (p builderPolicy) model(ctx context.Context, org string) *offices.Model {
	if p.s.Offices == nil {
		return nil
	}
	m, err := p.s.Offices.Fresh(ctx, org)
	if err != nil {
		return nil
	}
	return m
}

func (p builderPolicy) OfficeExists(ctx context.Context, org, office string) bool {
	m := p.model(ctx, org)
	if m == nil {
		return false
	}
	_, ok := m.Office(office)
	return ok
}

func (p builderPolicy) Tools(ctx context.Context, org, office string) ([]agentbuilder.Tool, error) {
	if p.s.Conns == nil {
		return nil, nil
	}
	cs, err := p.s.Conns.List(ctx, org, "", connections.StatusActive)
	if err != nil {
		return nil, err
	}
	want := connections.NormOffice(office)
	var out []agentbuilder.Tool
	for _, c := range cs {
		if c.RevokedAt != nil || !p.s.Conns.ProviderEnabled(c.Provider) || c.OfficeID != "" && c.OfficeID != want {
			continue
		}
		man, ok := p.s.Conns.Manifest(c.Provider)
		if !ok {
			continue
		}
		for _, capName := range c.GrantedCapabilities {
			spec, ok := man.Capability(capName)
			if !ok || connections.IsForbiddenCapability(capName) {
				continue
			}
			out = append(out, agentbuilder.Tool{ToolRef: agentbuilder.ToolRef{ConnectionID: c.ID, Capability: capName}, Provider: c.Provider,
				Label: strings.TrimSpace(c.Label + " · " + capName), Class: spec.RiskClass()})
		}
	}
	return out, nil
}

// builderFolderDepth and builderFolderMax bound the folder tree a leader picks from.
const (
	builderFolderDepth = 5
	builderFolderMax   = 300
)

// Folders lists the whole folder tree of the department (its folder and every subfolder, down to builderFolderDepth levels).
// For General it is the company's shared folders (/Shared) and the General office folder, when they exist.
func (p builderPolicy) Folders(ctx context.Context, org, office string) ([]agentbuilder.Folder, error) {
	if p.s.Drive == nil {
		return nil, nil
	}
	c := application.WithOrg(ctx, org)
	var out []agentbuilder.Folder
	var walk func(path, name string, depth int)
	walk = func(path, name string, depth int) {
		if len(out) >= builderFolderMax {
			return
		}
		out = append(out, agentbuilder.Folder{ID: path, Name: name})
		if depth >= builderFolderDepth {
			return
		}
		if l, err := p.s.Drive.List(c, path); err == nil {
			for _, f := range l.Folders {
				walk(f.Path, name+" › "+f.Name, depth+1)
			}
		}
	}
	if root, err := p.s.Drive.OfficeFolder(c, office); err == nil {
		walk(root.Path, root.Name, 1)
	}
	if office == offices.GeneralID {
		if _, err := p.s.Drive.List(c, "/"+drive.RootShared); err == nil {
			walk("/"+drive.RootShared, drive.RootShared, 1)
		}
	}
	return out, nil
}

// Ceiling: the strictest default level on the way from the department up to the company is the most a draft may ask for.
func (p builderPolicy) Ceiling(ctx context.Context, org, office string) (agentbuilder.Ceiling, error) {
	var c agentbuilder.Ceiling
	if p.s.DeptDefaults == nil {
		return c, nil
	}
	chain := []string{office}
	if m := p.model(ctx, org); m != nil {
		chain = append(chain, m.Ancestors(office)...)
	}
	for _, o := range chain {
		v, err := p.s.DeptDefaults.Get(ctx, deptdefaults.Actor{ID: "system", Admin: true}, o)
		if err != nil {
			continue
		}
		l := v.Defaults.DefaultLevel
		if l == "" {
			continue
		}
		if c.DefaultLevel == "" {
			c.DefaultLevel = l
		}
		if c.MaxLevel == "" || roles.AutonomyRank(l) < roles.AutonomyRank(c.MaxLevel) {
			c.MaxLevel = l
		}
	}
	return c, nil
}

func (p builderPolicy) InOffice(ctx context.Context, org, office, user string) bool {
	m := p.model(ctx, org)
	return m != nil && m.IsMember(user, office)
}

// ---- the creator: the normal hiring path ----

type builderCreator struct{ s *server }

func (c builderCreator) Create(ctx context.Context, org string, req agentbuilder.CreateReq) (string, error) {
	s := c.s
	sp := req.Spec
	v := offices.Viewer{UserID: req.ApprovedBy, Admin: adminFrom(ctx)}
	if !s.AuthEnabled {
		v = offices.Viewer{Admin: true}
	}
	office := req.OfficeID
	in := offices.AccessInput{}
	if sp.Audience.Mode == "people" {
		in.Visibility = offices.VisPeople
		for _, u := range sp.Audience.People {
			in.Shares = append(in.Shares, offices.Share{UserID: u, Level: offices.ShareChat})
		}
	}
	if s.Offices == nil || s.Orch == nil {
		return "", agentbuilderUnavailable()
	}
	if _, err := s.Offices.CheckHire(ctx, org, v, office, in); err != nil {
		return "", err
	}
	tpl := sp.TemplateID
	if tpl == "" {
		tpl = "assistant"
	}
	// tools the department allows are checked once more here, from the connection itself, before any grant is written
	var grants []agentbuilder.ToolRef
	grants = append(grants, sp.Tools...)
	a, err := s.Orch.HireWithSetup(ctx, application.HireInput{TemplateID: tpl, Name: sp.Name}, func(ctx context.Context, ag domain.Agent) error {
		var undo []func()
		fail := func(err error) error {
			for i := len(undo) - 1; i >= 0; i-- {
				undo[i]()
			}
			return err
		}
		if office != offices.GeneralID && s.OrgChart != nil {
			if err := s.OrgChart.AssignAgent(ctx, ag.ID, office); err != nil {
				return fail(err)
			}
			undo = append(undo, func() { _ = s.OrgChart.Store.DeleteJob(ctx, org, ag.ID) })
		}
		if _, err := s.Offices.Fresh(ctx, org); err != nil {
			return fail(err)
		}
		if in.Visibility != "" {
			if _, err := s.Offices.PlaceNewAgent(ctx, org, v, ag.ID, office, in); err != nil {
				return fail(err)
			}
			undo = append(undo, func() { _ = s.Offices.ForgetAgent(ctx, org, ag.ID) })
		}
		if _, err := s.Offices.AssignOnHire(ctx, org, v, ag.ID, office, ""); err != nil {
			return fail(err)
		}
		undo = append(undo, func() { _ = s.Offices.ForgetAgent(ctx, org, ag.ID) })
		return nil
	})
	if err != nil {
		return "", err
	}
	// After the hire: the work profile, the level, the folders, the tools and the starters. The agent exists and is held in
	// test whatever happens next; a failure here is logged and the leader finishes the setup on the agent's own sheet.
	warn := func(what string, err error) {
		if err != nil && s.Log != nil {
			s.Log.Warn("agent builder: a step of the setup failed", "agent", a.ID, "step", what, "err", err)
		}
	}
	if s.Profiles != nil {
		_, err := s.Profiles.Update(ctx, a.ID, application.ProfileInput{Instructions: sp.Instructions})
		warn("instructions", err)
	}
	if sp.Level != "" && s.Permissions != nil && s.Permissions.SetLevel != nil && sp.Level != a.Autonomy {
		warn("level", s.Permissions.SetLevel(ctx, a.ID, sp.Level, req.ApprovedBy))
	}
	if s.Intake != nil {
		// The ficha of the agent: its purpose (with the title) and the kind of data it will touch (confidential when it reads the
		// department's folders, public otherwise). It goes through the normal evaluation of the ficha.
		purpose := strings.TrimSpace(sp.Purpose)
		if t := strings.TrimSpace(sp.Title); t != "" {
			purpose = t + ": " + purpose
		}
		if len([]rune(purpose)) < intake.PurposeMin {
			purpose += " (" + sp.Name + ")"
		}
		if r := []rune(purpose); len(r) > intake.PurposeMax {
			purpose = string(r[:intake.PurposeMax])
		}
		data := []string{intake.DataPublic}
		if len(sp.Folders) > 0 {
			data = []string{intake.DataConfidential}
		}
		_, err := s.Intake.Save(ctx, org, a.ID, req.ApprovedBy, purpose, data)
		warn("intake", err)
	}
	if s.Drive != nil {
		for _, f := range sp.Folders {
			_, err := s.Drive.SetAgentAccess(ctx, drive.Human(req.ApprovedBy), a.ID, f, drive.AccessRead)
			warn("folder", err)
		}
	}
	if s.Conns != nil {
		for _, g := range grants {
			_, err := s.Conns.PutGrant(ctx, org, g.ConnectionID, a.ID, connections.GrantInput{Capabilities: []string{g.Capability}}, req.ApprovedBy)
			warn("tool", err)
		}
	}
	if s.RequestLibrary != nil {
		for _, st := range sp.Starters {
			title := st
			if r := []rune(title); len(r) > 80 {
				title = string(r[:80])
			}
			ci, err := requestlib.Clean(requestlib.Input{Title: title, Text: st, AgentID: a.ID})
			if err != nil {
				warn("starter", err)
				continue
			}
			it := requestlib.NewItem(req.CreatedBy, ci, time.Now().UTC())
			it.OfficeID, it.Status = office, requestlib.Published
			warn("starter", s.RequestLibrary.Put(ctx, org, it))
		}
	}
	return a.ID, nil
}

func adminFrom(ctx context.Context) bool {
	p, ok := auth.PrincipalFrom(ctx)
	return ok && p.SeesAllDepartments()
}

func agentbuilderUnavailable() error {
	return &agentbuilder.Error{Kind: domain.ErrConflict, Code: agentbuilder.CodeUnavailable, Msg: "agents cannot be created now"}
}

// ---- the practice panel ----

type builderPreviewer struct{ s *server }

// practiceMaxRunes bounds the practice sample sent with a try: it keeps a try cheap.
const practiceMaxRunes = 6000

// Preview answers a request as the draft would, on the practice data of the department (its fictional sample set; General and
// departments without one use the company sample) and with no tools: the model gets the instructions and the sample, the call
// has no connection, no drive and no way to send. The tools of the draft are only named. Inputs and output are bounded and the
// cost of the try is reported so the service can cap it.
func (b builderPreviewer) Preview(ctx context.Context, org string, in agentbuilder.PreviewIn) (agentbuilder.PreviewOut, error) {
	sp := in.Spec
	req := application.RunTaskRequest{
		Task: application.RunTaskInfo{ID: "buildertry", Title: "Prueba de un agente nuevo: " + sp.Name, Description: in.Prompt},
		Agent: application.RunAgentInfo{ID: "builder_preview", Name: sp.Name, Role: "assistant", Title: sp.Title, Persona: sp.Purpose,
			Instructions: sp.Instructions, Tools: []string{}},
		Context:         application.RunContext{RequestText: in.Prompt},
		ExternalContent: []string{b.practiceFor(ctx, org, in.OfficeID)},
	}
	resp, err := b.s.Runtime.RunTask(ctx, req)
	if err != nil {
		return agentbuilder.PreviewOut{}, err
	}
	out := resp.Output.Summary
	if len(resp.Output.Findings) > 0 {
		out += "\n" + strings.Join(resp.Output.Findings, "\n")
	}
	if r := []rune(out); len(r) > 6000 {
		out = string(r[:6000])
	}
	var would []string
	for _, tr := range resp.ToolRequests {
		would = append(would, tr.Tool+"."+tr.Action)
	}
	return agentbuilder.PreviewOut{Output: out, WouldUse: would, CostMicro: int64(resp.Usage.CostUSD * 1e6)}, nil
}

// practiceFor is the practice-mode data of a department: the sample set of its profession, from the department itself or the
// nearest department above it that has one. General, and departments with no profession, get the company sample.
func (b builderPreviewer) practiceFor(ctx context.Context, org, office string) string {
	s := b.s
	if s.DeptStart == nil || office == "" || office == offices.GeneralID {
		return practiceData()
	}
	chain := []string{office}
	if s.Offices != nil {
		if m, err := s.Offices.Fresh(ctx, org); err == nil && m != nil {
			chain = append(chain, m.Ancestors(office)...)
		}
	}
	for _, o := range chain {
		prof, err := s.DeptStart.Profession(ctx, org, o)
		if err != nil || prof == "" || !demodata.HasDepartment(prof) {
			continue
		}
		set, err := demodata.GenerateDepartment(prof, demodata.Params{Locale: "es"})
		if err != nil {
			continue
		}
		var sb strings.Builder
		sb.WriteString("DATOS DE PRÁCTICA del departamento (ficticios; no son datos reales de la empresa)\n")
		for _, f := range set.Files {
			if !utf8.Valid(f.Data) || bytes.IndexByte(f.Data, 0) >= 0 {
				continue // a binary sample file is not sent
			}
			sb.WriteString("\n== " + f.Name + " ==\n" + string(f.Data) + "\n")
			if sb.Len() > practiceMaxRunes*4 {
				break
			}
		}
		if r := []rune(sb.String()); len(r) > practiceMaxRunes {
			return string(r[:practiceMaxRunes])
		}
		return sb.String()
	}
	return practiceData()
}

// practiceData is the fictional company sample the practice panel falls back to (never the company's real data).
func practiceData() string {
	return "DATOS DE PRÁCTICA (ficticios; no son datos reales de la empresa)\n" +
		"Pedidos: P-1001 Cliente Acme, 12 laptops, enviado el 3 de marzo; P-1002 Cliente Norte, 4 monitores, en preparación; P-1003 Cliente Sur, 30 teclados, retrasado por falta de stock.\n" +
		"Facturas: F-201 Acme 18 400 USD pagada; F-202 Norte 3 100 USD vence en 5 días; F-203 Sur 9 750 USD vencida hace 12 días.\n" +
		"Políticas: reembolsos hasta 30 días con comprobante; aprobaciones de gasto sobre 1 000 USD requieren al responsable del departamento.\n" +
		"Empleados: Ana (Ventas), Luis (Compras), Marta (Finanzas)."
}
