package api

import (
	"context"
	"errors"
	"net/http"
	"sort"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/membership"
	"aiworkforce/backend/internal/projectteams"
	"aiworkforce/backend/internal/sharedsvc"
	"aiworkforce/backend/internal/xreq"
)

// Structure of the company beyond the department tree (docs/auditoria-negocio/estructura-y-personas.md #6, #7, #8):
//
//	People: kinds, sponsors, end dates (internal/membership)
//	GET    /members/profiles                    the people that are not plain employees (members:manage)
//	GET    /members/sponsored                   the people the caller answers for, with the days they have left
//	PUT    /members/{user}/profile              {kind, sponsor_id, company, ends_at} (members:manage)
//	DELETE /members/{user}/profile              back to a plain employee (members:manage)
//	POST   /members/{user}/extend               {ends_at} the sponsor or members:manage
//	Matrix: secondary departments
//	GET    /members/{user}/affiliations         the person themself, or members:manage
//	PUT    /members/{user}/secondary/{office}   {role, title, ends_at} the leader of that department, or an administrator
//	DELETE /members/{user}/secondary/{office}
//	Shared services (internal/sharedsvc)
//	GET    /shared-services                     the departments marked as a service of the whole company
//	PUT    /shared-services/{office}            {description} its leader or an administrator
//	DELETE /shared-services/{office}
//	GET    /shared-services/{office}/requesters who asks the service, how much (its people only; no money, no content)
//	Project teams (internal/projectteams)
//	GET/POST /project-teams, GET /project-teams/{id}, POST .../members, DELETE .../members/{user}, POST .../extend,
//	POST .../close, POST/DELETE .../agents/{agent}, GET/POST .../notes
//
// A date is "2026-12-31" (the access lasts through that day) or a full RFC 3339 instant.

func (s *server) mountStructure(r chi.Router) {
	if s.Offices == nil {
		return
	}
	read := s.can(auth.PermRequestsRead)
	create := s.can(auth.PermRequestsCreate)
	manage := s.can(auth.PermMembersManage)
	if s.Membership != nil {
		r.With(manage).Get("/members/profiles", s.memberProfiles)
		r.With(read).Get("/members/sponsored", s.memberSponsored)
		r.With(manage).Put("/members/{user}/profile", s.memberProfileSet)
		r.With(manage).Delete("/members/{user}/profile", s.memberProfileRemove)
		r.With(read).Post("/members/{user}/extend", s.memberExtend)
		r.With(read).Get("/members/{user}/affiliations", s.memberAffiliations)
		r.With(read).Put("/members/{user}/secondary/{office}", s.memberSecondarySet)
		r.With(read).Delete("/members/{user}/secondary/{office}", s.memberSecondaryEnd)
	}
	if s.Shared != nil {
		r.With(read).Get("/shared-services", s.sharedList)
		r.With(read).Put("/shared-services/{office}", s.sharedEnable)
		r.With(read).Delete("/shared-services/{office}", s.sharedDisable)
		r.With(read).Get("/shared-services/{office}/requesters", s.sharedRequesters)
	}
	if s.Teams != nil {
		r.With(read).Get("/project-teams", s.teamList)
		r.With(create).Post("/project-teams", s.teamCreate)
		r.With(read).Get("/project-teams/{id}", s.teamGet)
		r.With(create).Post("/project-teams/{id}/members", s.teamAddMember)
		r.With(read).Delete("/project-teams/{id}/members/{user}", s.teamRemoveMember)
		r.With(create).Post("/project-teams/{id}/extend", s.teamExtend)
		r.With(create).Post("/project-teams/{id}/close", s.teamClose)
		r.With(create).Post("/project-teams/{id}/agents/{agent}", s.teamLendAgent)
		r.With(read).Delete("/project-teams/{id}/agents/{agent}", s.teamRecallAgent)
		r.With(read).Get("/project-teams/{id}/notes", s.teamNotes)
		r.With(create).Post("/project-teams/{id}/notes", s.teamAddNote)
	}
}

// structureFail answers the plain errors of the three packages.
func (s *server) structureFail(w http.ResponseWriter, err error) {
	var me *membership.Error
	var te *projectteams.Error
	var se *sharedsvc.Error
	var code, msg string
	var kind error
	switch {
	case errors.As(err, &me):
		code, msg, kind = me.Code, me.Msg, me.Kind
	case errors.As(err, &te):
		code, msg, kind = te.Code, te.Msg, te.Kind
	case errors.As(err, &se):
		code, msg, kind = se.Code, se.Msg, se.Kind
	default:
		s.fail(w, err)
		return
	}
	status := http.StatusBadRequest
	switch {
	case errors.Is(kind, domain.ErrNotFound):
		status = http.StatusNotFound
	case errors.Is(kind, domain.ErrForbidden):
		status = http.StatusForbidden
	case errors.Is(kind, domain.ErrConflict):
		status = http.StatusConflict
	}
	codeErr(w, status, code, msg)
}

// parseWhen reads a date ("2026-12-31": through the end of that day) or an RFC 3339 instant.
func parseWhen(raw string) (time.Time, bool) {
	raw = strings.TrimSpace(raw)
	if t, err := time.Parse("2006-01-02", raw); err == nil {
		return t.AddDate(0, 0, 1).UTC(), true // through the end of that day: it ends the instant the next one starts
	}
	if t, err := time.Parse(time.RFC3339, raw); err == nil {
		return t.UTC(), true
	}
	return time.Time{}, false
}

func badDate(w http.ResponseWriter) {
	codeErr(w, http.StatusBadRequest, "invalid_date", "Escribe la fecha como año-mes-día, por ejemplo 2027-03-31.")
}

// ---- people ----

type profileView struct {
	membership.Profile
	DaysLeft int  `json:"days_left"`
	Ended    bool `json:"ended"`
}

func (s *server) profileView(p membership.Profile) profileView {
	now := time.Now().UTC()
	return profileView{Profile: p, DaysLeft: p.DaysLeft(now), Ended: p.Ended(now)}
}

func (s *server) memberProfiles(w http.ResponseWriter, r *http.Request) {
	ps, err := s.Membership.List(r.Context(), s.org(r))
	if err != nil {
		s.structureFail(w, err)
		return
	}
	out := make([]profileView, 0, len(ps))
	for _, p := range ps {
		out = append(out, s.profileView(p))
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) memberSponsored(w http.ResponseWriter, r *http.Request) {
	ps, err := s.Membership.SponsoredBy(r.Context(), s.org(r), s.callerID(r))
	if err != nil {
		s.structureFail(w, err)
		return
	}
	out := make([]profileView, 0, len(ps))
	for _, p := range ps {
		out = append(out, s.profileView(p))
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].DaysLeft < out[j].DaysLeft })
	writeJSON(w, http.StatusOK, out)
}

func (s *server) memberProfileSet(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Kind      string `json:"kind"`
		SponsorID string `json:"sponsor_id"`
		Company   string `json:"company"`
		EndsAt    string `json:"ends_at"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	in := membership.Input{UserID: chi.URLParam(r, "user"), Kind: body.Kind, SponsorID: body.SponsorID, Company: body.Company}
	if strings.TrimSpace(body.EndsAt) != "" {
		t, ok := parseWhen(body.EndsAt)
		if !ok {
			badDate(w)
			return
		}
		in.EndsAt = &t
	}
	p, err := s.Membership.Set(r.Context(), s.org(r), s.callerID(r), in)
	if err != nil {
		s.structureFail(w, err)
		return
	}
	s.Offices.Invalidate(s.org(r))
	writeJSON(w, http.StatusOK, s.profileView(p))
}

func (s *server) memberProfileRemove(w http.ResponseWriter, r *http.Request) {
	if err := s.Membership.Remove(r.Context(), s.org(r), s.callerID(r), chi.URLParam(r, "user")); err != nil {
		s.structureFail(w, err)
		return
	}
	s.Offices.Invalidate(s.org(r))
	w.WriteHeader(http.StatusNoContent)
}

// memberExtend: the sponsor of the person, or whoever manages members, gives them more time.
func (s *server) memberExtend(w http.ResponseWriter, r *http.Request) {
	var body struct {
		EndsAt string `json:"ends_at"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	until, ok := parseWhen(body.EndsAt)
	if !ok {
		badDate(w)
		return
	}
	org, user := s.org(r), chi.URLParam(r, "user")
	ctx := r.Context()
	p, err := s.Membership.Profile(ctx, org, user)
	if err != nil {
		s.structureFail(w, err)
		return
	}
	caller := s.callerID(r)
	pr, _ := auth.PrincipalFrom(ctx)
	if !(caller != "" && p.SponsorID == caller) && !pr.Can(auth.PermMembersManage) && s.AuthEnabled {
		codeErr(w, http.StatusNotFound, "not_found", "Esa persona no tiene fecha de fin.")
		return
	}
	out, err := s.Membership.Extend(ctx, org, caller, user, until)
	if err != nil {
		s.structureFail(w, err)
		return
	}
	s.Offices.Invalidate(org)
	writeJSON(w, http.StatusOK, s.profileView(out))
}

func (s *server) memberAffiliations(w http.ResponseWriter, r *http.Request) {
	user := chi.URLParam(r, "user")
	pr, _ := auth.PrincipalFrom(r.Context())
	if s.AuthEnabled && user != s.callerID(r) && !pr.Can(auth.PermMembersManage) {
		codeErr(w, http.StatusNotFound, "not_found", "Esa persona no existe.")
		return
	}
	as, err := s.Membership.Affiliations(r.Context(), s.org(r), user)
	if err != nil {
		s.structureFail(w, err)
		return
	}
	if as == nil {
		as = []membership.Affiliation{}
	}
	writeJSON(w, http.StatusOK, as)
}

// memberSecondarySet gives a person a secondary department: the leader of THAT department (or an administrator) does
// it, because it is their department that opens its door. The primary department is read from the org chart.
func (s *server) memberSecondarySet(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Role   string `json:"role"`
		Title  string `json:"title"`
		EndsAt string `json:"ends_at"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	org, user, office := s.org(r), chi.URLParam(r, "user"), chi.URLParam(r, "office")
	m, err := s.Offices.Fresh(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	v := s.viewer(r)
	if _, ok := m.Office(office); !ok || !m.CanManage(v, office) {
		codeErr(w, http.StatusNotFound, "not_found", "Ese departamento no existe.")
		return
	}
	a := membership.Affiliation{UserID: user, OfficeID: office, Role: body.Role, Title: body.Title}
	if strings.TrimSpace(body.EndsAt) != "" {
		t, ok := parseWhen(body.EndsAt)
		if !ok {
			badDate(w)
			return
		}
		a.EndsAt = &t
	}
	out, err := s.Membership.Secondary(r.Context(), org, v.UserID, a, s.primaryOffice(r.Context(), org, user))
	if err != nil {
		s.structureFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) memberSecondaryEnd(w http.ResponseWriter, r *http.Request) {
	org, user, office := s.org(r), chi.URLParam(r, "user"), chi.URLParam(r, "office")
	m, err := s.Offices.Fresh(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	v := s.viewer(r)
	if _, ok := m.Office(office); !ok || !m.CanManage(v, office) && v.UserID != user {
		codeErr(w, http.StatusNotFound, "not_found", "Ese departamento no existe.")
		return
	}
	if err := s.Membership.EndSecondary(r.Context(), org, v.UserID, user, office); err != nil {
		s.structureFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// primaryOffice is the department of the person in the org chart ("" = unknown).
func (s *server) primaryOffice(ctx context.Context, org, user string) string {
	if s.PrimaryOffice == nil {
		return ""
	}
	return s.PrimaryOffice(ctx, org, user)
}

// ---- shared services ----

type sharedView struct {
	sharedsvc.Service
	OfficeName string `json:"office_name"`
}

func (s *server) sharedList(w http.ResponseWriter, r *http.Request) {
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	all, err := s.Shared.List(r.Context(), s.org(r))
	if err != nil {
		s.structureFail(w, err)
		return
	}
	out := []sharedView{}
	for _, sv := range all {
		if o, ok := m.Office(sv.OfficeID); ok {
			sv.EnabledBy = ""
			out = append(out, sharedView{Service: sv, OfficeName: o.Name})
		}
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) sharedEnable(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Description string `json:"description"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	org, office := s.org(r), chi.URLParam(r, "office")
	m, err := s.Offices.Model(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	v := s.viewer(r)
	if _, ok := m.Office(office); !ok || !m.CanAdminister(v, office) {
		codeErr(w, http.StatusNotFound, "not_found", "Ese departamento no existe.")
		return
	}
	out, err := s.Shared.Enable(r.Context(), org, v.UserID, office, body.Description)
	if err != nil {
		s.structureFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, sharedView{Service: out, OfficeName: func() string { o, _ := m.Office(office); return o.Name }()})
}

func (s *server) sharedDisable(w http.ResponseWriter, r *http.Request) {
	org, office := s.org(r), chi.URLParam(r, "office")
	m, err := s.Offices.Model(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	v := s.viewer(r)
	if _, ok := m.Office(office); !ok || !m.CanAdminister(v, office) {
		codeErr(w, http.StatusNotFound, "not_found", "Ese departamento no existe.")
		return
	}
	if err := s.Shared.Disable(r.Context(), org, v.UserID, office); err != nil {
		s.structureFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// sharedRequesters: who asks the service, per requesting department: how many requests, how many are open, how many were
// delivered. Only the people who see the service's queue; no content and no money (the cost goes to each requester's
// cost centre in «Imputación»).
func (s *server) sharedRequesters(w http.ResponseWriter, r *http.Request) {
	if s.Xreq == nil {
		codeErr(w, http.StatusNotFound, "not_found", "Ese servicio no existe.")
		return
	}
	who, err := s.xreqWho(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	org, office := s.org(r), chi.URLParam(r, "office")
	if is, _ := s.Shared.Is(r.Context(), org, office); !is || !who.seesQueue(office) {
		codeErr(w, http.StatusNotFound, "not_found", "Ese servicio no existe.")
		return
	}
	all, err := s.Xreq.Store.ListRequests(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	type row struct {
		OfficeID   string `json:"office_id"`
		OfficeName string `json:"office_name"`
		Total      int    `json:"total"`
		Open       int    `json:"open"`
		Delivered  int    `json:"delivered"`
	}
	by := map[string]*row{}
	for _, q := range all {
		if !xreq.SameOffice(q.ToOffice, office) {
			continue
		}
		e := by[q.FromOffice]
		if e == nil {
			e = &row{OfficeID: q.FromOffice, OfficeName: who.officeName(q.FromOffice)}
			by[q.FromOffice] = e
		}
		e.Total++
		switch q.Status {
		case xreq.StatusSent, xreq.StatusAccepted, xreq.StatusRunning:
			e.Open++
		case xreq.StatusDelivered:
			e.Delivered++
		}
	}
	out := make([]*row, 0, len(by))
	for _, e := range by {
		out = append(out, e)
	}
	sort.Slice(out, func(i, j int) bool {
		return out[i].Total > out[j].Total || out[i].Total == out[j].Total && out[i].OfficeName < out[j].OfficeName
	})
	writeJSON(w, http.StatusOK, out)
}

// ---- project teams ----

func (s *server) teamList(w http.ResponseWriter, r *http.Request) {
	out, err := s.Teams.List(r.Context(), s.org(r), s.callerID(r))
	if err != nil {
		s.structureFail(w, err)
		return
	}
	if out == nil {
		out = []projectteams.TeamView{}
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) teamCreate(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Name        string `json:"name"`
		Description string `json:"description"`
		EndsAt      string `json:"ends_at"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	end, ok := parseWhen(body.EndsAt)
	if !ok {
		badDate(w)
		return
	}
	t, err := s.Teams.Create(r.Context(), s.org(r), s.callerID(r), projectteams.CreateInput{Name: body.Name, Description: body.Description, EndsAt: end})
	if err != nil {
		s.structureFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, t)
}

func (s *server) teamGet(w http.ResponseWriter, r *http.Request) {
	org, id := s.org(r), chi.URLParam(r, "id")
	if _, err := s.Teams.Get(r.Context(), org, s.callerID(r), id); err != nil {
		s.structureFail(w, err)
		return
	}
	list, err := s.Teams.List(r.Context(), org, s.callerID(r))
	if err != nil {
		s.structureFail(w, err)
		return
	}
	for _, v := range list {
		if v.ID == id {
			writeJSON(w, http.StatusOK, v)
			return
		}
	}
	codeErr(w, http.StatusNotFound, "not_found", "Ese equipo no existe.")
}

func (s *server) teamAddMember(w http.ResponseWriter, r *http.Request) {
	var body struct {
		UserID string `json:"user_id"`
		Role   string `json:"role"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	m, err := s.Teams.AddMember(r.Context(), s.org(r), s.callerID(r), chi.URLParam(r, "id"), body.UserID, body.Role)
	if err != nil {
		s.structureFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, m)
}

func (s *server) teamRemoveMember(w http.ResponseWriter, r *http.Request) {
	if err := s.Teams.RemoveMember(r.Context(), s.org(r), s.callerID(r), chi.URLParam(r, "id"), chi.URLParam(r, "user")); err != nil {
		s.structureFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) teamExtend(w http.ResponseWriter, r *http.Request) {
	var body struct {
		EndsAt string `json:"ends_at"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	end, ok := parseWhen(body.EndsAt)
	if !ok {
		badDate(w)
		return
	}
	t, err := s.Teams.Extend(r.Context(), s.org(r), s.callerID(r), chi.URLParam(r, "id"), end)
	if err != nil {
		s.structureFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, t)
}

func (s *server) teamClose(w http.ResponseWriter, r *http.Request) {
	t, err := s.Teams.Close(r.Context(), s.org(r), s.callerID(r), chi.URLParam(r, "id"))
	if err != nil {
		s.structureFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, t)
}

func (s *server) teamLendAgent(w http.ResponseWriter, r *http.Request) {
	g, err := s.Teams.LendAgent(r.Context(), s.org(r), s.callerID(r), chi.URLParam(r, "id"), chi.URLParam(r, "agent"))
	if err != nil {
		s.structureFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, g)
}

func (s *server) teamRecallAgent(w http.ResponseWriter, r *http.Request) {
	if err := s.Teams.RecallAgent(r.Context(), s.org(r), s.callerID(r), chi.URLParam(r, "id"), chi.URLParam(r, "agent")); err != nil {
		s.structureFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) teamNotes(w http.ResponseWriter, r *http.Request) {
	ns, err := s.Teams.Notes(r.Context(), s.org(r), s.callerID(r), chi.URLParam(r, "id"))
	if err != nil {
		s.structureFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, ns)
}

func (s *server) teamAddNote(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Text string `json:"text"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	n, err := s.Teams.AddNote(r.Context(), s.org(r), s.callerID(r), chi.URLParam(r, "id"), body.Text)
	if err != nil {
		s.structureFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, n)
}
