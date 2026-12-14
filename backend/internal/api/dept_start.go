package api

import (
	"context"
	"errors"
	"net/http"
	"slices"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/demodata"
	"aiworkforce/backend/internal/deptstart"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/outcomes"
	"aiworkforce/backend/internal/pilots"
	"aiworkforce/backend/internal/requestlib"
)

// Arranque del departamento (internal/deptstart): «Tu primera semana», el modo práctica, los criterios de éxito y el campeón.
//
//	GET    /first-week                              my departments' first week (only departments already in their rollout wave)
//	POST   /first-week/{office}/{win}               {done}: mark a quick win (a member of that department)
//	GET    /offices/{id}/first-week                 the team's progress (lead, direction, champion of THAT department)
//	GET    /offices/{id}/profile                    the department type and the types to choose from
//	PUT    /offices/{id}/profile                    {profession}: lead or direction
//	GET    /offices/{id}/practice                   state of the practice mode
//	POST   /offices/{id}/practice                   installs the sample files in their own folder (a member of the department)
//	DELETE /offices/{id}/practice                   removes them in one click (lead, direction, champion)
//	GET    /offices/{id}/success                    the success criteria of the department with what is measured
//	PUT    /offices/{id}/success/{criterion}        {target, enabled, manual_value}: lead or direction
//	GET    /success-defaults?offices=a,b            the criteria to prefill a pilot (only departments the person manages)
//	GET    /offices/{id}/champions                  who is the champion (the people of the department)
//	PUT    /offices/{id}/champions/{user}           {champion}: lead or direction, to a member of that department
//	GET    /offices/{id}/champion-board             the small board (champion, lead, direction of THAT department)
//
// Who sees what is decided here, on the server: a department's progress, champions and board are never readable from another
// department, and the first week of a department that is not in a started wave of the rollout is never served.
func (s *server) mountDeptStart(r chi.Router) {
	if s.DeptStart == nil || s.Offices == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // every role holds it; each handler checks who may do what
	r.With(read).Get("/first-week", s.dsMine)
	r.With(read).Post("/first-week/{office}/{win}", s.dsMark)
	r.With(read).Get("/offices/{id}/first-week", s.dsTeam)
	r.With(read).Get("/offices/{id}/profile", s.dsProfileGet)
	r.With(read).Put("/offices/{id}/profile", s.dsProfilePut)
	r.With(read).Get("/offices/{id}/practice", s.dsPracticeGet)
	r.With(read).Post("/offices/{id}/practice", s.dsPracticeInstall)
	r.With(read).Delete("/offices/{id}/practice", s.dsPracticeRemove)
	r.With(read).Get("/offices/{id}/success", s.dsSuccess)
	r.With(read).Put("/offices/{id}/success/{criterion}", s.dsSuccessPut)
	r.With(read).Get("/success-defaults", s.dsDefaults)
	r.With(read).Get("/offices/{id}/champions", s.dsChampions)
	r.With(read).Put("/offices/{id}/champions/{user}", s.dsChampionPut)
	r.With(read).Get("/offices/{id}/champion-board", s.dsBoard)
	r.With(read).Get("/champion-offices", s.dsMyChampion)
}

// dsAccess answers «who may do what» for the department start from the offices model.
type dsAccess struct {
	m     *offices.Model
	v     offices.Viewer
	uid   string
	champ map[string]bool // departments where the person is champion
}

func (s *server) dsAccessOf(r *http.Request) (dsAccess, error) {
	a := dsAccess{v: s.viewer(r), champ: map[string]bool{}}
	a.uid = a.v.UserID
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		return a, err
	}
	a.m = m
	if a.uid != "" {
		if offs, err := s.DeptStart.ChampionOffices(r.Context(), s.org(r), a.uid); err == nil {
			for _, o := range offs {
				a.champ[o] = true
			}
		}
	}
	return a, nil
}

func (a dsAccess) exists(office string) bool {
	if office == "" || office == offices.GeneralID {
		return false // the whole company has no department type: there is nothing to start
	}
	_, ok := a.m.Office(office)
	return ok
}
func (a dsAccess) member(office string) bool {
	return a.exists(office) && a.uid != "" && a.m.IsMember(a.uid, office)
}
func (a dsAccess) manage(office string) bool { return a.exists(office) && a.m.CanManage(a.v, office) }

// champion: the flag is per department and the person must still belong to it.
func (a dsAccess) champion(office string) bool { return a.champ[office] && a.member(office) }
func (a dsAccess) see(office string) bool      { return a.manage(office) || a.champion(office) }

// dsOffice loads the access and 404s (never 403) whoever has no business with the department, so its existence is not revealed.
func (s *server) dsOffice(w http.ResponseWriter, r *http.Request) (dsAccess, string, bool) {
	a, err := s.dsAccessOf(r)
	if err != nil {
		s.fail(w, err)
		return a, "", false
	}
	id := chi.URLParam(r, "id")
	if !a.exists(id) || !(a.member(id) || a.manage(id)) {
		codeErr(w, http.StatusNotFound, "not_found", "Ese departamento no existe.")
		return a, "", false
	}
	return a, id, true
}

func (s *server) dsLocale(r *http.Request) string {
	if s.OrgConfig != nil {
		return s.locale(r)
	}
	return "es"
}

// dsGate is the rollout gate: nil when the department may be used by its people (no wave plan, or its wave started).
func (s *server) dsGate(ctx context.Context, org, uid, office string) error {
	if s.Corporate == nil || s.Corporate.Rollout == nil {
		return nil
	}
	return s.Corporate.Rollout.Check(ctx, org, uid, office)
}

func (s *server) dsAudit(ctx context.Context, actor, action, office string, d map[string]any) {
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: actor, Action: action, Entity: "office", EntityID: office, Details: d})
	}
}

func officeName(m *offices.Model, id string) string {
	if o, ok := m.Office(id); ok {
		return o.Name
	}
	return id
}

func (s *server) dsProfession(ctx context.Context, org, office string) string {
	p, _ := s.DeptStart.Profession(ctx, org, office)
	return p
}

// ---- the first week ----

type dsFile struct {
	Name string `json:"name"`
	Path string `json:"path"`
}

type dsWinView struct {
	deptstart.Win
	Done   bool       `json:"done"`
	DoneAt *time.Time `json:"done_at,omitempty"`
	Files  []dsFile   `json:"files"`
	Prompt string     `json:"prompt"`
}

type dsPracticeView struct {
	On    bool   `json:"on"`
	Path  string `json:"path"`
	Files int    `json:"files"`
}

type dsDeptView struct {
	Office     string          `json:"office_id"`
	Name       string          `json:"name"`
	Profession string          `json:"profession"`
	Available  bool            `json:"available"`
	Reason     string          `json:"reason,omitempty"` // not_in_wave
	Message    string          `json:"message,omitempty"`
	Lesson     string          `json:"lesson,omitempty"`
	Practice   *dsPracticeView `json:"practice,omitempty"`
	Wins       []dsWinView     `json:"wins"`
	DoneCount  int             `json:"done_count"`
	Total      int             `json:"total"`
}

// sampleFiles are the names of the sample files of each step of a department type (the practice set; deterministic).
func sampleFiles(profession, loc string) map[string][]string {
	out := map[string][]string{}
	set, err := demodata.GenerateDepartment(profession, demodata.Params{Locale: deptstart.Locale(loc)})
	if err != nil {
		return out
	}
	for _, f := range set.Files {
		if f.Input != "" {
			out[f.Input] = append(out[f.Input], f.Name)
		}
	}
	return out
}

func (s *server) dsDeptView(ctx context.Context, org, uid, office, name, prof, loc string) dsDeptView {
	v := dsDeptView{Office: office, Name: name, Profession: prof, Wins: []dsWinView{}, Total: deptstart.WinsPerDepartment}
	if err := s.dsGate(ctx, org, uid, office); err != nil {
		v.Reason = "not_in_wave"
		v.Message = err.Error() // the plain Spanish sentence of the gate: «… todavía no ha empezado …»
		return v
	}
	plan, ok := deptstart.PlanFor(prof, loc)
	if !ok {
		return v
	}
	v.Available, v.Lesson = true, plan.Lesson
	st, _ := s.DeptStart.Practice(ctx, org, office)
	v.Practice = &dsPracticeView{On: st.On, Path: st.Path, Files: st.Files}
	done := map[string]time.Time{}
	if ds, err := s.DeptStart.DoneOf(ctx, org, office); err == nil {
		for _, d := range ds {
			if d.User == uid {
				done[d.Win] = d.At
			}
		}
	}
	files := sampleFiles(prof, loc)
	folder := st.Path
	if folder == "" {
		folder = deptstart.PracticeFolder(loc)
	}
	for _, w := range plan.Wins {
		wv := dsWinView{Win: w, Files: []dsFile{}}
		var paths []string
		for _, n := range files[w.N] {
			wv.Files = append(wv.Files, dsFile{Name: n, Path: folder + "/" + n})
			paths = append(paths, n)
		}
		wv.Prompt = deptstart.PracticePrompt(loc, w, paths)
		if at, ok := done[w.ID]; ok {
			wv.Done, wv.DoneAt = true, &at
			v.DoneCount++
		}
		v.Wins = append(v.Wins, wv)
	}
	return v
}

func (s *server) dsMine(w http.ResponseWriter, r *http.Request) {
	a, err := s.dsAccessOf(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	org, loc := s.org(r), s.dsLocale(r)
	out := []dsDeptView{}
	if a.uid != "" {
		for _, office := range a.m.OfficesOf(a.uid) {
			if !a.member(office) {
				continue
			}
			prof := s.dsProfession(r.Context(), org, office)
			if _, ok := deptstart.PlanFor(prof, loc); !ok {
				continue
			}
			out = append(out, s.dsDeptView(r.Context(), org, a.uid, office, officeName(a.m, office), prof, loc))
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"departments": out})
}

func (s *server) dsMark(w http.ResponseWriter, r *http.Request) {
	a, err := s.dsAccessOf(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	office, win, org := chi.URLParam(r, "office"), chi.URLParam(r, "win"), s.org(r)
	if !a.member(office) {
		codeErr(w, http.StatusNotFound, "not_found", "Ese departamento no existe.")
		return
	}
	if err := s.dsGate(r.Context(), org, a.uid, office); err != nil {
		s.fail(w, err) // not in its wave yet: the plain sentence of the gate, 403
		return
	}
	prof := s.dsProfession(r.Context(), org, office)
	if !deptstart.ValidWin(prof, win) {
		codeErr(w, http.StatusNotFound, "not_found", "Ese paso no es de este departamento.")
		return
	}
	var in struct {
		Done bool `json:"done"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.DeptStart.SetDone(r.Context(), org, office, a.uid, win, in.Done, time.Now().UTC()); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.dsDeptView(r.Context(), org, a.uid, office, officeName(a.m, office), prof, s.dsLocale(r)))
}

type dsMember struct {
	UserID string   `json:"user_id"`
	Name   string   `json:"name"`
	Done   []string `json:"done"`
	Count  int      `json:"count"`
}

func (s *server) dsTeam(w http.ResponseWriter, r *http.Request) {
	a, id, ok := s.dsOffice(w, r)
	if !ok {
		return
	}
	if !a.see(id) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo el responsable del departamento, su campeón y la dirección ven el avance del equipo.")
		return
	}
	org, loc := s.org(r), s.dsLocale(r)
	prof := s.dsProfession(r.Context(), org, id)
	plan, has := deptstart.PlanFor(prof, loc)
	resp := map[string]any{"office_id": id, "name": officeName(a.m, id), "profession": prof, "available": false, "members": []dsMember{}, "steps": []any{}}
	if !has {
		writeJSON(w, http.StatusOK, resp)
		return
	}
	if err := s.dsGate(r.Context(), org, a.uid, id); err != nil {
		resp["reason"], resp["message"] = "not_in_wave", err.Error()
		writeJSON(w, http.StatusOK, resp)
		return
	}
	ds, _ := s.DeptStart.DoneOf(r.Context(), org, id)
	byUser := map[string][]string{}
	for _, d := range ds {
		byUser[d.User] = append(byUser[d.User], d.Win)
	}
	o, _ := a.m.Office(id)
	members := []dsMember{}
	stepCount := map[string]int{}
	finished := 0
	for _, uid := range o.Members {
		p, _ := a.m.Person(uid)
		got := []string{}
		for _, win := range byUser[uid] {
			if deptstart.ValidWin(prof, win) {
				got = append(got, win)
				stepCount[win]++
			}
		}
		slices.Sort(got)
		if len(got) == deptstart.WinsPerDepartment {
			finished++
		}
		name := p.Name
		if name == "" {
			name = uid
		}
		members = append(members, dsMember{UserID: uid, Name: name, Done: got, Count: len(got)})
	}
	steps := []map[string]any{}
	for _, wn := range plan.Wins {
		steps = append(steps, map[string]any{"id": wn.ID, "title": wn.Title, "done": stepCount[wn.ID]})
	}
	resp["available"], resp["members"], resp["steps"], resp["finished"], resp["total"] = true, members, steps, finished, len(members)
	writeJSON(w, http.StatusOK, resp)
}

// ---- department type ----

func (s *server) dsProfileGet(w http.ResponseWriter, r *http.Request) {
	a, id, ok := s.dsOffice(w, r)
	if !ok {
		return
	}
	if !a.see(id) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo el responsable del departamento y la dirección ven su tipo.")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"office_id": id, "profession": s.dsProfession(r.Context(), s.org(r), id), "options": deptstart.Professions()})
}

func (s *server) dsProfilePut(w http.ResponseWriter, r *http.Request) {
	a, id, ok := s.dsOffice(w, r)
	if !ok {
		return
	}
	if !a.manage(id) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo el responsable del departamento o la dirección eligen su tipo.")
		return
	}
	var in struct {
		Profession string `json:"profession"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if !slices.Contains(deptstart.Professions(), in.Profession) {
		codeErr(w, http.StatusBadRequest, "invalid", "Elige uno de los tipos de departamento de la lista.")
		return
	}
	if err := s.DeptStart.SetProfession(r.Context(), s.org(r), id, in.Profession, a.uid, time.Now().UTC()); err != nil {
		s.fail(w, err)
		return
	}
	s.dsAudit(r.Context(), a.uid, "department.profile_set", id, map[string]any{"profession": in.Profession})
	writeJSON(w, http.StatusOK, map[string]any{"office_id": id, "profession": in.Profession})
}

// ---- practice mode ----

func (s *server) dsPracticeGet(w http.ResponseWriter, r *http.Request) {
	_, id, ok := s.dsOffice(w, r)
	if !ok {
		return
	}
	st, err := s.DeptStart.Practice(r.Context(), s.org(r), id)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, dsPracticeView{On: st.On, Path: st.Path, Files: st.Files})
}

func (s *server) dsPracticeInstall(w http.ResponseWriter, r *http.Request) {
	a, id, ok := s.dsOffice(w, r)
	if !ok {
		return
	}
	org, loc := s.org(r), s.dsLocale(r)
	if !a.member(id) && !a.manage(id) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo las personas del departamento instalan los datos de ejemplo.")
		return
	}
	if err := s.dsGate(r.Context(), org, a.uid, id); err != nil {
		s.fail(w, err)
		return
	}
	prof := s.dsProfession(r.Context(), org, id)
	if !demodata.HasDepartment(prof) {
		codeErr(w, http.StatusConflict, "conflict", "Este departamento todavía no tiene tipo: pide a su responsable que lo elija para tener datos de ejemplo.")
		return
	}
	if s.Drive == nil {
		codeErr(w, http.StatusServiceUnavailable, "unavailable", "Los archivos no están disponibles ahora. Inténtalo de nuevo en unos minutos.")
		return
	}
	if st, _ := s.DeptStart.Practice(r.Context(), org, id); st.On {
		writeJSON(w, http.StatusOK, dsPracticeView{On: true, Path: st.Path, Files: st.Files})
		return
	}
	root, err := s.Drive.OfficeFolder(r.Context(), id)
	if err != nil {
		s.fail(w, err)
		return
	}
	set, err := demodata.GenerateDepartment(prof, demodata.Params{Locale: deptstart.Locale(loc)})
	if err != nil {
		s.fail(w, err)
		return
	}
	folder := root.Path + "/" + deptstart.PracticeFolder(loc)
	n := 0
	for _, f := range set.Files {
		if _, err := s.Drive.Write(r.Context(), drive.System(), drive.WriteInput{Path: folder + "/" + f.Name, Data: f.Data, Message: "practice sample data",
			Tags: []string{"ejemplo"}, Source: "practice_sample"}); err != nil {
			s.Log.Warn("deptstart: practice file not written", "office", id, "file", f.Name, "err", err)
			continue
		}
		n++
	}
	if n == 0 {
		codeErr(w, http.StatusServiceUnavailable, "unavailable", "No se pudieron crear los archivos de ejemplo. Inténtalo de nuevo en unos minutos.")
		return
	}
	st := deptstart.PracticeState{Office: id, On: true, Path: folder, Files: n, By: a.uid, At: time.Now().UTC()}
	if err := s.DeptStart.SetPractice(r.Context(), org, st); err != nil {
		s.fail(w, err)
		return
	}
	s.dsAudit(r.Context(), a.uid, "department.practice_on", id, map[string]any{"files": n, "profession": prof})
	writeJSON(w, http.StatusCreated, dsPracticeView{On: true, Path: folder, Files: n})
}

func (s *server) dsPracticeRemove(w http.ResponseWriter, r *http.Request) {
	a, id, ok := s.dsOffice(w, r)
	if !ok {
		return
	}
	if !a.see(id) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo el responsable del departamento, su campeón y la dirección quitan los datos de ejemplo.")
		return
	}
	org := s.org(r)
	st, err := s.DeptStart.Practice(r.Context(), org, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	if st.On && st.Path != "" && s.Drive != nil {
		if f, err := s.Drive.FolderByPath(r.Context(), st.Path); err == nil {
			if err := s.Drive.DeleteFolder(r.Context(), drive.System(), f.ID); err != nil && !errors.Is(err, domain.ErrNotFound) {
				s.fail(w, err)
				return
			}
		} else if !errors.Is(err, domain.ErrNotFound) {
			s.fail(w, err)
			return
		}
	}
	off := deptstart.PracticeState{Office: id, On: false, Path: st.Path, By: a.uid, At: time.Now().UTC()}
	if err := s.DeptStart.SetPractice(r.Context(), org, off); err != nil {
		s.fail(w, err)
		return
	}
	s.dsAudit(r.Context(), a.uid, "department.practice_off", id, nil)
	writeJSON(w, http.StatusOK, dsPracticeView{On: false})
}

// ---- success criteria ----

type dsCriterionView struct {
	deptstart.Criterion
	DefaultTarget float64  `json:"default_target"`
	Enabled       bool     `json:"enabled"`
	Manual        bool     `json:"manual"`
	Value         *float64 `json:"value"`
	Status        string   `json:"status"`
	Few           bool     `json:"few,omitempty"`
}

const dsWindowDays = 30

// dsMeasure reads the criteria of a department from the data the platform already has, WITHOUT the practice work (the
// metrics adapter drops it: cmd/server/pilots.go).
func (s *server) dsMeasure(ctx context.Context, org, office string, a dsAccess, defs []deptstart.Criterion, over map[string]deptstart.Override) []dsCriterionView {
	out := make([]dsCriterionView, 0, len(defs))
	scope := map[string]bool{office: true}
	for _, d := range a.m.Descendants(office) {
		scope[d] = true
	}
	var ms outcomes.Measures
	var use pilots.Usage
	have := false
	if s.DeptMetrics != nil {
		to := time.Now().UTC()
		from := to.AddDate(0, 0, -dsWindowDays)
		o, _ := a.m.Office(office)
		var err1, err2 error
		ms, err1 = s.DeptMetrics.Tasks(ctx, org, scope, from, to)
		use, err2 = s.DeptMetrics.Usage(ctx, org, scope, o.Members, from, to)
		have = err1 == nil && err2 == nil
	}
	for _, d := range defs {
		v := dsCriterionView{Criterion: d, DefaultTarget: d.Target, Enabled: true, Manual: d.Metric == "manual", Status: deptstart.StatusNoData}
		ov, edited := over[d.ID]
		if edited {
			v.Target, v.Enabled = ov.Target, ov.Enabled
		}
		var val *float64
		switch d.Metric {
		case "manual":
			if edited {
				val = ov.ManualValue
			}
		case "cases":
			if have {
				f := float64(ms.Cases)
				val = &f
			}
		case "unattended_pct":
			val, v.Few = ms.UnattendedPct, ms.Few
		case "exception_pct":
			val, v.Few = ms.ExceptionPct, ms.Few
		case "rework_pct":
			val, v.Few = ms.ReworkPct, ms.Few
		case "cycle_median_hours":
			val, v.Few = ms.CycleMedianHours, ms.Few
		case "on_time_pct":
			val, v.Few = ms.OnTimePct, ms.Few
		case "active_people":
			if have {
				n := 0.0
				for range use.People {
					n++
				}
				val = &n
			}
		case "spend_usd":
			if have {
				f := use.SpendUSD
				val = &f
			}
		}
		if !have && d.Metric != "manual" || v.Few {
			val = nil // no data, or too few cases: a small sample is never turned into a figure
		}
		v.Value = val
		v.Status = deptstart.StatusOf(v.Direction, v.Target, val)
		out = append(out, v)
	}
	return out
}

func (s *server) dsSuccess(w http.ResponseWriter, r *http.Request) {
	a, id, ok := s.dsOffice(w, r)
	if !ok {
		return
	}
	if !a.see(id) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo el responsable del departamento, su campeón y la dirección ven los criterios de éxito.")
		return
	}
	org, loc := s.org(r), s.dsLocale(r)
	prof := s.dsProfession(r.Context(), org, id)
	defs := deptstart.CriteriaFor(prof, loc)
	over, _ := s.DeptStart.Overrides(r.Context(), org, id)
	items := s.dsMeasure(r.Context(), org, id, a, defs, over)
	writeJSON(w, http.StatusOK, map[string]any{"office_id": id, "profession": prof, "window_days": dsWindowDays, "can_edit": a.manage(id), "criteria": items})
}

func (s *server) dsSuccessPut(w http.ResponseWriter, r *http.Request) {
	a, id, ok := s.dsOffice(w, r)
	if !ok {
		return
	}
	if !a.manage(id) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo el responsable del departamento o la dirección cambian los criterios de éxito.")
		return
	}
	org, cid := s.org(r), chi.URLParam(r, "criterion")
	prof := s.dsProfession(r.Context(), org, id)
	def, found := deptstart.CriterionByID(prof, cid)
	if !found {
		codeErr(w, http.StatusNotFound, "not_found", "Ese criterio no es de este departamento.")
		return
	}
	var in struct {
		Target      *float64 `json:"target"`
		Enabled     *bool    `json:"enabled"`
		ManualValue *float64 `json:"manual_value"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	over, _ := s.DeptStart.Overrides(r.Context(), org, id)
	o, edited := over[cid]
	if !edited {
		o = deptstart.Override{Target: def.Target, Enabled: true}
	}
	if in.Target != nil {
		if *in.Target < 0 || *in.Target > 1e9 {
			codeErr(w, http.StatusBadRequest, "invalid", "La meta debe ser un número de 0 en adelante.")
			return
		}
		o.Target = *in.Target
	}
	if in.Enabled != nil {
		o.Enabled = *in.Enabled
	}
	if in.ManualValue != nil {
		if def.Metric != "manual" {
			codeErr(w, http.StatusBadRequest, "invalid", "Este criterio se mide solo con los datos de la plataforma.")
			return
		}
		now := time.Now().UTC()
		o.ManualValue, o.ManualAt = in.ManualValue, &now
	}
	o.By, o.At = a.uid, time.Now().UTC()
	if err := s.DeptStart.SetOverride(r.Context(), org, id, cid, o); err != nil {
		s.fail(w, err)
		return
	}
	s.dsAudit(r.Context(), a.uid, "department.success_set", id, map[string]any{"criterion": cid, "target": o.Target, "enabled": o.Enabled})
	s.dsSuccess(w, r)
}

// dsDefaults are the criteria to prefill a pilot: only for the departments the person manages; any other one is left out
// without a word, so the answer never tells that it exists.
func (s *server) dsDefaults(w http.ResponseWriter, r *http.Request) {
	a, err := s.dsAccessOf(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	org, loc := s.org(r), s.dsLocale(r)
	type row struct {
		Office     string                `json:"office_id"`
		Name       string                `json:"name"`
		Profession string                `json:"profession"`
		Criteria   []deptstart.Criterion `json:"criteria"`
	}
	out := []row{}
	for _, id := range strings.Split(r.URL.Query().Get("offices"), ",") {
		id = strings.TrimSpace(id)
		if id == "" || !a.manage(id) {
			continue
		}
		prof := s.dsProfession(r.Context(), org, id)
		defs := deptstart.CriteriaFor(prof, loc)
		if len(defs) == 0 {
			continue
		}
		over, _ := s.DeptStart.Overrides(r.Context(), org, id)
		eff := make([]deptstart.Criterion, 0, len(defs))
		for _, d := range defs {
			if o, ok := over[d.ID]; ok {
				if !o.Enabled {
					continue
				}
				d.Target = o.Target
			}
			eff = append(eff, d)
		}
		out = append(out, row{Office: id, Name: officeName(a.m, id), Profession: prof, Criteria: eff})
	}
	writeJSON(w, http.StatusOK, map[string]any{"departments": out})
}

// ---- champions ----

type dsPerson struct {
	UserID   string `json:"user_id"`
	Name     string `json:"name"`
	Champion bool   `json:"champion"`
}

func (s *server) dsChampions(w http.ResponseWriter, r *http.Request) {
	a, id, ok := s.dsOffice(w, r)
	if !ok {
		return
	}
	if !a.see(id) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo el responsable del departamento, su campeón y la dirección ven quién es el campeón.")
		return
	}
	cs, err := s.DeptStart.Champions(r.Context(), s.org(r), id)
	if err != nil {
		s.fail(w, err)
		return
	}
	is := map[string]bool{}
	for _, c := range cs {
		is[c.User] = true
	}
	o, _ := a.m.Office(id)
	people := []dsPerson{}
	for _, u := range o.Members {
		p, _ := a.m.Person(u)
		n := p.Name
		if n == "" {
			n = u
		}
		people = append(people, dsPerson{UserID: u, Name: n, Champion: is[u]})
	}
	writeJSON(w, http.StatusOK, map[string]any{"office_id": id, "can_edit": a.manage(id), "people": people})
}

func (s *server) dsChampionPut(w http.ResponseWriter, r *http.Request) {
	a, id, ok := s.dsOffice(w, r)
	if !ok {
		return
	}
	if !a.manage(id) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo el responsable del departamento o la dirección nombran al campeón.")
		return
	}
	user := chi.URLParam(r, "user")
	if !a.m.IsMember(user, id) {
		codeErr(w, http.StatusBadRequest, "invalid", "El campeón tiene que ser una persona de este departamento.")
		return
	}
	var in struct {
		Champion bool `json:"champion"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.DeptStart.SetChampion(r.Context(), s.org(r), id, user, a.uid, in.Champion, time.Now().UTC()); err != nil {
		s.fail(w, err)
		return
	}
	s.dsAudit(r.Context(), a.uid, "department.champion_set", id, map[string]any{"user": user, "champion": in.Champion})
	s.dsChampions(w, r)
}

type dsReq struct {
	ID    string `json:"id"`
	Title string `json:"title"`
	Uses  int    `json:"uses"`
	Days  int    `json:"days_old"`
}

func dsReqs(items []requestlib.Item, now time.Time) []dsReq {
	out := []dsReq{}
	for _, it := range items {
		out = append(out, dsReq{ID: it.ID, Title: it.Title, Uses: it.Uses, Days: int(now.Sub(it.UpdatedAt).Hours() / 24)})
	}
	return out
}

func (s *server) dsBoard(w http.ResponseWriter, r *http.Request) {
	a, id, ok := s.dsOffice(w, r)
	if !ok {
		return
	}
	if !a.see(id) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo el campeón del departamento, su responsable y la dirección ven este tablero.")
		return
	}
	org, ctx, now := s.org(r), r.Context(), time.Now().UTC()
	o, _ := a.m.Office(id)
	board := map[string]any{"office_id": id, "name": o.Name, "people": len(o.Members)}
	// adoption: the people of the department who used it in the last 30 days (practice work excluded by the adapter)
	active := 0
	if s.DeptMetrics != nil {
		scope := map[string]bool{id: true}
		for _, d := range a.m.Descendants(id) {
			scope[d] = true
		}
		if u, err := s.DeptMetrics.Usage(ctx, org, scope, o.Members, now.AddDate(0, 0, -dsWindowDays), now); err == nil {
			for _, m := range o.Members {
				if u.People[m] {
					active++
				}
			}
			board["adoption_known"] = true
		}
	}
	board["active_people"] = active
	prof := s.dsProfession(ctx, org, id)
	started, finished := 0, 0
	if ds, err := s.DeptStart.DoneOf(ctx, org, id); err == nil {
		per := map[string]int{}
		for _, d := range ds {
			if deptstart.ValidWin(prof, d.Win) && a.m.IsMember(d.User, id) {
				per[d.User]++
			}
		}
		for _, n := range per {
			started++
			if n == deptstart.WinsPerDepartment {
				finished++
			}
		}
	}
	board["week_one_started"], board["week_one_finished"] = started, finished
	top, proposals, retire := []dsReq{}, []dsReq{}, []dsReq{}
	if s.RequestLibrary != nil {
		if items, err := s.RequestLibrary.List(ctx, org); err == nil {
			top = dsReqs(deptstart.TopRequests(items, id, 5), now)
			proposals = dsReqs(deptstart.Proposals(items, id), now)
			retire = dsReqs(deptstart.RetirementCandidates(items, id, now), now)
		}
	}
	board["top_requests"], board["proposals"], board["retire"] = top, proposals, retire
	cs, _ := s.DeptStart.Champions(ctx, org, id)
	names := []string{}
	for _, c := range cs {
		p, _ := a.m.Person(c.User)
		if p.Name == "" {
			p.Name = c.User
		}
		names = append(names, p.Name)
	}
	board["champions"] = names
	writeJSON(w, http.StatusOK, board)
}

// dsMyChampion are the departments the person is champion of (and still belongs to): the champion's own screen opens there.
func (s *server) dsMyChampion(w http.ResponseWriter, r *http.Request) {
	a, err := s.dsAccessOf(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	type row struct {
		ID   string `json:"office_id"`
		Name string `json:"name"`
	}
	out := []row{}
	for id := range a.champ {
		if a.champion(id) {
			out = append(out, row{ID: id, Name: officeName(a.m, id)})
		}
	}
	slices.SortFunc(out, func(x, y row) int { return strings.Compare(x.Name, y.Name) })
	writeJSON(w, http.StatusOK, map[string]any{"offices": out})
}
