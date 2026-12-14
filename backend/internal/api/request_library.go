package api

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"reflect"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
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
//	POST   /request-library/{id}/fill      {answers}: the guided form -> {text, agent_id, version}; every answer is validated by its
//	                                       type (errors per field, with the field's help) and inserted as data, never as instructions
//	GET    /request-library/{id}/versions  the history of the form (who changed it and when)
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
	r.With(write).Post("/request-library/{id}/fill", s.rlFill)
	r.Get("/request-library/{id}/versions", s.rlVersions)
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
	Fields  []string           `json:"fields"`
	Form    []requestlib.Field `json:"form"` // the effective schema: typed fields, plus a text field for every untyped blank
	Mine    bool               `json:"mine"`
	CanEdit bool               `json:"can_edit"`
}

func (a rlAccess) view(it requestlib.Item) rlView {
	mine := it.Author == a.uid
	edit := a.manage(it.OfficeID) || mine && (it.Status == requestlib.Private || it.Status == requestlib.Proposed)
	if it.Schema == nil {
		it.Schema = []requestlib.Field{}
	}
	return rlView{Item: it, Fields: append([]string{}, requestlib.Fields(it.Text)...), Form: requestlib.Effective(it.Text, it.Schema), Mine: mine, CanEdit: edit}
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
	s.rlRecord(r, it, "requestlib.created")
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

func (s *server) rlSave(w http.ResponseWriter, r *http.Request, a rlAccess, it requestlib.Item, code int, action string) {
	it.UpdatedAt = time.Now().UTC()
	if err := s.RequestLibrary.Put(r.Context(), s.org(r), it); err != nil {
		s.fail(w, err)
		return
	}
	s.rlRecord(r, it, action)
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
	if it.Title != in.Title || it.Text != in.Text || it.AgentID != in.AgentID || !reflect.DeepEqual(it.Schema, in.Schema) {
		it.Version++ // a change of what the form asks or says is a new version, kept in the history
	}
	it.Title, it.Text, it.AgentID, it.Schema = in.Title, in.Text, in.AgentID, in.Schema
	s.rlSave(w, r, a, it, http.StatusOK, "requestlib.updated")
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
	s.rlSave(w, r, a, it, http.StatusOK, "requestlib.proposed")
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
	s.rlSave(w, r, a, it, http.StatusOK, "requestlib.published")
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
	s.rlSave(w, r, a, it, http.StatusOK, "requestlib.archived")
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
	s.rlSave(w, r, a, it, http.StatusOK, "requestlib.restored")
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

// rlRecord audits a change of a request and keeps the new state of its form in the version history.
func (s *server) rlRecord(r *http.Request, it requestlib.Item, action string) {
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "request_library", EntityID: it.ID,
			Details: map[string]any{"office_id": it.OfficeID, "status": it.Status, "version": it.Version, "fields": len(it.Schema)}})
	}
	if v, ok := s.RequestLibrary.(requestlib.Versioned); ok && (action == "requestlib.created" || action == "requestlib.updated") {
		_ = v.AddVersion(r.Context(), s.org(r), requestlib.VersionEntry{ItemID: it.ID, Version: it.Version, Title: it.Title, Text: it.Text,
			Schema: it.Schema, AgentID: it.AgentID, ChangedBy: s.uid(r), ChangedAt: time.Now().UTC()})
	}
}

func (s *server) rlVersions(w http.ResponseWriter, r *http.Request) {
	a, it, ok := s.rlLoad(w, r)
	if !ok {
		return
	}
	if !a.manage(it.OfficeID) && it.Author != a.uid {
		s.fail(w, domain.ErrNotFound)
		return
	}
	out := []requestlib.VersionEntry{}
	if v, ok := s.RequestLibrary.(requestlib.Versioned); ok {
		var err error
		if out, err = v.Versions(r.Context(), s.org(r), it.ID); err != nil {
			s.fail(w, err)
			return
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"versions": out, "current": it.Version})
}

// rlResolver checks the answers that point at something of the company as the person who fills the form.
type rlResolver struct {
	s      *server
	a      rlAccess
	office string
}

func (x rlResolver) Person(_ context.Context, id string) (string, bool) {
	if x.a.m == nil {
		return "", false
	}
	p, ok := x.a.m.Person(id)
	if !ok || x.a.m.Guest(id) {
		return "", false
	}
	if x.office != "" && !x.a.m.IsMember(id, x.office) {
		return "", false // only people of the department the request works for
	}
	return p.Name, true
}

func (x rlResolver) File(ctx context.Context, path string) (string, bool) {
	if x.s.Drive == nil {
		return "", false
	}
	if x.s.Drive.PersonAccess(ctx, x.a.uid, path) == drive.AccessNone {
		return "", false // a file the person cannot read does not exist for them
	}
	f, err := x.s.Drive.FileByPath(ctx, path)
	if err != nil {
		return "", false
	}
	return f.Path, true
}

func (x rlResolver) Department(_ context.Context, id string) (string, bool) {
	if x.a.m == nil || !x.a.exists(id) {
		return "", false
	}
	if id == offices.GeneralID {
		return "General", true
	}
	if !x.a.m.CanEnter(x.a.v, id) {
		return "", false
	}
	o, _ := x.a.m.Office(id)
	return o.Name, true
}

// rlFill turns the answers of a guided form into a well-formed request.
func (s *server) rlFill(w http.ResponseWriter, r *http.Request) {
	a, it, ok := s.rlLoad(w, r)
	if !ok {
		return
	}
	if !a.usable(it) {
		s.fail(w, fmt.Errorf("%w: request", domain.ErrNotFound))
		return
	}
	var in struct {
		Answers map[string]string `json:"answers"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	office := it.OfficeID
	if office == offices.GeneralID {
		office = ""
	}
	vals, err := requestlib.Validate(r.Context(), requestlib.Effective(it.Text, it.Schema), in.Answers, rlResolver{s: s, a: a, office: office})
	var fe *requestlib.FormError
	if errors.As(err, &fe) {
		writeJSON(w, http.StatusBadRequest, map[string]any{"error": "La información del formulario no es válida", "code": "invalid_form",
			"message": "Revisa los campos marcados.", "fields": fe.Fields})
		return
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	n, _ := s.RequestLibrary.AddUse(r.Context(), s.org(r), it.ID)
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "requestlib.form_filled", Entity: "request_library", EntityID: it.ID,
			Details: map[string]any{"office_id": it.OfficeID, "version": it.Version, "fields": len(vals)}})
	}
	writeJSON(w, http.StatusOK, map[string]any{"text": requestlib.Render(it.Text, vals), "agent_id": it.AgentID, "version": it.Version, "uses": n})
}
