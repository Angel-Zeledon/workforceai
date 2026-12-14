package api

import (
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/requestlib"
)

// Biblioteca de pedidos (internal/requestlib): ready-to-use requests with blanks ({{cliente}}).
//
//	GET    /request-library[?q=&manage=1]  what the person may use (their departments, the company, their own);
//	                                       manage=1: everything of the offices they manage, proposals and archived included
//	POST   /request-library                {title, text, agent_id?, office_id?}: no office = private; with an office it is
//	                                       published (a lead for their department, direction for any, General included)
//	PUT    /request-library/{id}           edit (the author while it is not published; the lead of the office otherwise)
//	POST   /request-library/{id}/propose   {office_id}: the author proposes their private request to a department they belong to
//	POST   /request-library/{id}/publish   the lead of the office publishes a proposal (or brings back an archived one)
//	POST   /request-library/{id}/use       counts one use (published, or the author's own)
//	DELETE /request-library/{id}           archive
//
// The server decides who sees what: items of a private office are only for its members, whoever asks.
func (s *server) mountRequestLibrary(r chi.Router) {
	if s.RequestLibrary == nil {
		return
	}
	write := s.can(auth.PermRequestsCreate)
	r.Get("/request-library", s.rlList)
	r.With(write).Post("/request-library", s.rlCreate)
	r.With(write).Put("/request-library/{id}", s.rlUpdate)
	r.With(write).Post("/request-library/{id}/propose", s.rlPropose)
	r.With(write).Post("/request-library/{id}/publish", s.rlPublish)
	r.With(write).Post("/request-library/{id}/use", s.rlUse)
	r.With(write).Delete("/request-library/{id}", s.rlArchive)
	r.With(write).Post("/request-library/{id}/restore", s.rlRestore) // «Retirar» is reversible
}

// rlAccess answers "who may do what" for one request from the offices model.
type rlAccess struct {
	m   *offices.Model // nil: no departments, only General exists
	v   offices.Viewer
	uid string
	// champ are the departments whose champion the person is: they curate that department's library (publish what the people
	// propose, retire what nobody uses) and nothing else of it, and never another department's.
	champ map[string]bool
}

func (s *server) rlAccessOf(r *http.Request) (rlAccess, error) {
	a := rlAccess{v: s.viewer(r)}
	a.uid = a.v.UserID
	if a.uid == "" {
		a.uid = "local"
	}
	if s.DeptStart != nil && a.v.UserID != "" {
		if offs, err := s.DeptStart.ChampionOffices(r.Context(), s.org(r), a.v.UserID); err == nil && len(offs) > 0 {
			a.champ = map[string]bool{}
			for _, o := range offs {
				a.champ[o] = true
			}
		}
	}
	if s.Offices != nil {
		m, err := s.Offices.Model(r.Context(), s.org(r))
		if err != nil {
			return a, err
		}
		a.m = m
	}
	return a, nil
}

func (a rlAccess) exists(office string) bool {
	if office == offices.GeneralID {
		return true
	}
	if a.m == nil {
		return false
	}
	_, ok := a.m.Office(office)
	return ok
}

// member: everybody belongs to General; the rest by the model.
func (a rlAccess) member(office string) bool {
	if office == offices.GeneralID {
		return true
	}
	return a.m != nil && a.m.IsMember(a.uid, office)
}

// manage: direction (any office it can see) and the lead of the office. A private office is only managed from inside.
func (a rlAccess) manage(office string) bool {
	if office == "" || !a.exists(office) {
		return false
	}
	if office == offices.GeneralID {
		return a.v.Admin
	}
	o, _ := a.m.Office(office)
	if o.Visibility == offices.Private && !a.m.IsMember(a.uid, office) {
		return false
	}
	if a.champ[office] && office != offices.GeneralID && a.m.IsMember(a.uid, office) {
		return true
	}
	return a.m.CanManage(a.v, office)
}

type rlView struct {
	requestlib.Item
	Fields  []string `json:"fields"`
	Mine    bool     `json:"mine"`
	CanEdit bool     `json:"can_edit"`
}

func (a rlAccess) view(it requestlib.Item) rlView {
	mine := it.Author == a.uid
	edit := a.manage(it.OfficeID) || mine && (it.Status == requestlib.Private || it.Status == requestlib.Proposed)
	return rlView{Item: it, Fields: append([]string{}, requestlib.Fields(it.Text)...), Mine: mine, CanEdit: edit}
}

// usable: published in an office of the person (or the company), or their own private or proposed request.
func (a rlAccess) usable(it requestlib.Item) bool {
	switch it.Status {
	case requestlib.Published:
		return a.exists(it.OfficeID) && a.member(it.OfficeID)
	case requestlib.Private, requestlib.Proposed:
		return it.Author == a.uid
	}
	return false
}

// visible adds, to usable, the proposals and archived items of the offices the person manages.
func (a rlAccess) visible(it requestlib.Item) bool {
	return a.usable(it) || it.Status != requestlib.Private && a.manage(it.OfficeID)
}

func (s *server) rlList(w http.ResponseWriter, r *http.Request) {
	a, err := s.rlAccessOf(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	all, err := s.RequestLibrary.List(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	q := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("q")))
	manage := r.URL.Query().Get("manage") == "1"
	out := []rlView{}
	for _, it := range all {
		if manage {
			if it.Status == requestlib.Private || !a.manage(it.OfficeID) {
				continue
			}
		} else if !a.usable(it) {
			continue
		}
		if q != "" && !strings.Contains(strings.ToLower(it.Title+" "+it.Text), q) {
			continue
		}
		out = append(out, a.view(it))
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) rlInput(w http.ResponseWriter, r *http.Request) (requestlib.Input, string, bool) {
	var in struct {
		requestlib.Input
		OfficeID string `json:"office_id"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return in.Input, "", false
	}
	c, err := requestlib.Clean(in.Input)
	if err != nil {
		s.fail(w, err)
		return c, "", false
	}
	return c, strings.TrimSpace(in.OfficeID), true
}

func (s *server) rlCreate(w http.ResponseWriter, r *http.Request) {
	a, err := s.rlAccessOf(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	in, office, ok := s.rlInput(w, r)
	if !ok {
		return
	}
	it := requestlib.NewItem(a.uid, in, time.Now().UTC())
	it.Status = requestlib.Private
	if office != "" {
		if !a.exists(office) || !a.manage(office) {
			codeErr(w, http.StatusForbidden, "forbidden", "only direction or the lead of that department publishes requests there")
			return
		}
		it.OfficeID, it.Status = office, requestlib.Published
	}
	if err := s.RequestLibrary.Put(r.Context(), s.org(r), it); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, a.view(it))
}

// rlLoad reads an item and hides it (404) from whoever may not see it.
func (s *server) rlLoad(w http.ResponseWriter, r *http.Request) (rlAccess, requestlib.Item, bool) {
	a, err := s.rlAccessOf(r)
	if err != nil {
		s.fail(w, err)
		return a, requestlib.Item{}, false
	}
	it, err := s.RequestLibrary.Get(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err == nil && !a.visible(it) {
		err = domain.ErrNotFound
	}
	if err != nil {
		s.fail(w, err)
		return a, it, false
	}
	return a, it, true
}

func (s *server) rlSave(w http.ResponseWriter, r *http.Request, a rlAccess, it requestlib.Item, code int) {
	it.UpdatedAt = time.Now().UTC()
	if err := s.RequestLibrary.Put(r.Context(), s.org(r), it); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, code, a.view(it))
}

func (s *server) rlUpdate(w http.ResponseWriter, r *http.Request) {
	a, it, ok := s.rlLoad(w, r)
	if !ok {
		return
	}
	if !a.view(it).CanEdit {
		codeErr(w, http.StatusForbidden, "forbidden", "only the author or the lead of the department edits this request")
		return
	}
	in, _, ok := s.rlInput(w, r)
	if !ok {
		return
	}
	it.Title, it.Text, it.AgentID = in.Title, in.Text, in.AgentID
	s.rlSave(w, r, a, it, http.StatusOK)
}

func (s *server) rlPropose(w http.ResponseWriter, r *http.Request) {
	a, it, ok := s.rlLoad(w, r)
	if !ok {
		return
	}
	var in struct {
		OfficeID string `json:"office_id"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if it.Author != a.uid || it.Status != requestlib.Private && it.Status != requestlib.Proposed {
		codeErr(w, http.StatusForbidden, "forbidden", "only the author proposes their own request")
		return
	}
	if !a.exists(in.OfficeID) || !a.member(in.OfficeID) {
		codeErr(w, http.StatusForbidden, "forbidden", "you can only propose a request to a department you belong to")
		return
	}
	it.OfficeID, it.Status = in.OfficeID, requestlib.Proposed
	s.rlSave(w, r, a, it, http.StatusOK)
}

func (s *server) rlPublish(w http.ResponseWriter, r *http.Request) {
	a, it, ok := s.rlLoad(w, r)
	if !ok {
		return
	}
	if it.Status != requestlib.Proposed && it.Status != requestlib.Archived && it.Status != requestlib.Published || !a.manage(it.OfficeID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only direction or the lead of the department publishes a proposal")
		return
	}
	it.Status = requestlib.Published
	s.rlSave(w, r, a, it, http.StatusOK)
}

func (s *server) rlArchive(w http.ResponseWriter, r *http.Request) {
	a, it, ok := s.rlLoad(w, r)
	if !ok {
		return
	}
	if !a.view(it).CanEdit {
		codeErr(w, http.StatusForbidden, "forbidden", "only the author or the lead of the department archives this request")
		return
	}
	it.Status = requestlib.Archived
	s.rlAudit(r, "request_library.retired", it)
	s.rlSave(w, r, a, it, http.StatusOK)
}

// rlRestore brings a retired request back to the library of its department (who may retire it may restore it).
func (s *server) rlRestore(w http.ResponseWriter, r *http.Request) {
	a, it, ok := s.rlLoad(w, r)
	if !ok {
		return
	}
	if !a.view(it).CanEdit {
		codeErr(w, http.StatusForbidden, "forbidden", "only the author or the lead of the department restores this request")
		return
	}
	if it.Status != requestlib.Archived {
		codeErr(w, http.StatusConflict, "conflict", "Este pedido no está retirado.")
		return
	}
	it.Status = requestlib.Published
	s.rlAudit(r, "request_library.restored", it)
	s.rlSave(w, r, a, it, http.StatusOK)
}

// rlAudit records who retired or restored a request and from which department (the title is not personal data).
func (s *server) rlAudit(r *http.Request, action string, it requestlib.Item) {
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "request_library", EntityID: it.ID,
			Details: map[string]any{"office": it.OfficeID, "title": it.Title}})
	}
}

func (s *server) rlUse(w http.ResponseWriter, r *http.Request) {
	a, it, ok := s.rlLoad(w, r)
	if !ok {
		return
	}
	if !a.usable(it) {
		s.fail(w, fmt.Errorf("%w: request", domain.ErrNotFound))
		return
	}
	n, err := s.RequestLibrary.AddUse(r.Context(), s.org(r), it.ID)
	if err != nil {
		s.fail(w, err)
		return
	}
	it.Uses = n
	writeJSON(w, http.StatusOK, a.view(it))
}
