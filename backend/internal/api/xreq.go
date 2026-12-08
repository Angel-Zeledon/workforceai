package api

import (
	"context"
	"errors"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/needsyou"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/xreq"
)

// Requests to another department (internal/xreq, change 2 of docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md).
// A department publishes what the others may ask of it; someone from another department fills the form; the request
// lands in the receiving department's queue; its leader approves or rejects; the work runs with the receiving
// department's own agents, memory, permissions and budget; only the delivered result goes back.
//
//	GET  /xrequests/directory               the departments that publish request types, with the active types (to ask)
//	GET  /xrequests/types?office_id=        a department's types, all of them (its leader or the direction)
//	POST /xrequests/types                   {office_id, title, description, fields, allow_attachments, needs_approval, turnaround_days}
//	PUT  /xrequests/types/{id}              the same fields + active (a type is switched off, never deleted)
//	POST /xrequests                         {type_id, from_office_id, title, values, attachments:[paths]} 201
//	GET  /xrequests[?office_id=]            what the person may see: sent by them or their department, or received
//	GET  /xrequests/{id}                    the same view of one (404 for anyone else)
//	GET  /xrequests/{id}/attachments/{n}    the text of an attachment (the two sides only)
//	POST /xrequests/{id}/decision           {decision: approve|reject, reason}  the receiving leader
//	POST /xrequests/{id}/cancel             the requester, while nobody accepted it
//
// Who may do what is decided here, from the offices model; the receiving agents never get the requester's files: the
// text of the attachments travels inside the request.

func (s *server) mountXreq(r chi.Router) {
	if s.Xreq == nil || s.Offices == nil {
		return
	}
	if s.Xreq.Audit == nil && s.Rec != nil {
		s.Xreq.Audit = func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			s.Rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "xreq", EntityID: id, Details: d})
		}
	}
	if s.Xreq.OfficeName == nil {
		s.Xreq.OfficeName = func(ctx context.Context, org, id string) string {
			if m, err := s.Offices.Model(ctx, org); err == nil {
				if o, ok := m.Office(id); ok {
					return o.Name
				}
			}
			return ""
		}
	}
	read := s.can(auth.PermRequestsRead)
	create := s.can(auth.PermRequestsCreate)
	r.With(read).Get("/xrequests/directory", s.xreqDirectory)
	r.With(read).Get("/xrequests/types", s.xreqTypesList)
	r.With(read).Post("/xrequests/types", s.xreqTypeSave)
	r.With(read).Put("/xrequests/types/{id}", s.xreqTypeSave)
	r.With(create).Post("/xrequests", s.xreqSubmit)
	r.With(read).Get("/xrequests", s.xreqList)
	r.With(read).Get("/xrequests/{id}", s.xreqGet)
	r.With(read).Get("/xrequests/{id}/attachments/{n}", s.xreqAttachment)
	r.With(read).Post("/xrequests/{id}/decision", s.xreqDecide)
	r.With(read).Post("/xrequests/{id}/cancel", s.xreqCancel)
}

func (s *server) xreqFail(w http.ResponseWriter, err error) {
	var xe *xreq.Error
	if errors.As(err, &xe) {
		status := http.StatusBadRequest
		switch {
		case errors.Is(xe.Kind, domain.ErrNotFound):
			status = http.StatusNotFound
		case errors.Is(xe.Kind, domain.ErrForbidden):
			status = http.StatusForbidden
		case errors.Is(xe.Kind, domain.ErrConflict):
			status = http.StatusConflict
		}
		codeErr(w, status, xe.Code, xe.Msg)
		return
	}
	s.fail(w, err)
}

// xreqWho is the caller and the offices model.
type xreqWho struct {
	m    *offices.Model
	v    offices.Viewer
	user string
}

func (s *server) xreqWho(r *http.Request) (xreqWho, error) {
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		return xreqWho{}, err
	}
	return xreqWho{m: m, v: s.viewer(r), user: application.PersonFrom(r.Context())}, nil
}

func normOffice(id string) string {
	if strings.TrimSpace(id) == "" {
		return offices.GeneralID
	}
	return strings.TrimSpace(id)
}

// manages: the leader of the office, or the direction when it may see that office's work (a private one is not opened
// to an admin who is not in it, unless it has no leader at all: the model then names the admins as its leaders).
func (w xreqWho) manages(office string) bool {
	if _, ok := w.m.Office(office); !ok {
		return false
	}
	return w.m.IsWorkLead(w.user, office) || w.v.Admin && w.m.CanSeeOfficeWork(w.v, office)
}

// sees: who looks at the queue of a receiving office: its leaders and, but for General, its members.
func (w xreqWho) seesQueue(office string) bool {
	if w.manages(office) {
		return true
	}
	return office != offices.GeneralID && w.m.IsMember(w.user, office)
}

// asRequester: the person who asked, the leaders of the asking office and the direction (where it may see that office).
func (w xreqWho) asRequester(r xreq.Request) bool {
	return w.user != "" && r.RequestedBy == w.user || w.manages(r.FromOffice)
}

func (w xreqWho) officeName(id string) string {
	if o, ok := w.m.Office(id); ok {
		return o.Name
	}
	return ""
}

// ---- directory and types ----

type xreqTypeView struct {
	xreq.Type
	OfficeName string `json:"office_name"`
}

// xreqDirectory: the departments that publish request types. A department that publishes none is not listed: a private
// one stays invisible until it opts in, and the list holds nothing but what it chose to publish.
func (s *server) xreqDirectory(w http.ResponseWriter, r *http.Request) {
	who, err := s.xreqWho(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	all, err := s.Xreq.Store.ListTypes(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	type entry struct {
		OfficeID   string      `json:"office_id"`
		OfficeName string      `json:"office_name"`
		Types      []xreq.Type `json:"types"`
	}
	by := map[string]*entry{}
	var order []string
	for _, t := range all {
		if !t.Active {
			continue
		}
		name := who.officeName(t.OfficeID)
		if name == "" {
			continue // the department was deleted
		}
		e := by[t.OfficeID]
		if e == nil {
			e = &entry{OfficeID: t.OfficeID, OfficeName: name, Types: []xreq.Type{}}
			by[t.OfficeID] = e
			order = append(order, t.OfficeID)
		}
		t.CreatedBy = ""
		e.Types = append(e.Types, t)
	}
	out := make([]*entry, 0, len(order))
	for _, id := range order {
		out = append(out, by[id])
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].OfficeName < out[j].OfficeName })
	writeJSON(w, http.StatusOK, out)
}

// xreqOfficeToManage answers 404 for an office the person may not see into, 403 for one they see but do not lead.
func (s *server) xreqOfficeToManage(w http.ResponseWriter, who xreqWho, office string) bool {
	o, ok := who.m.Office(office)
	if !ok || o.Visibility == offices.Private && !who.m.CanSeeOfficeWork(who.v, office) {
		codeErr(w, http.StatusNotFound, "not_found", "Ese departamento no existe.")
		return false
	}
	if !who.manages(office) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo el responsable del departamento o la dirección pueden cambiar lo que se puede pedir.")
		return false
	}
	return true
}

func (s *server) xreqTypesList(w http.ResponseWriter, r *http.Request) {
	who, err := s.xreqWho(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	office := normOffice(r.URL.Query().Get("office_id"))
	if !s.xreqOfficeToManage(w, who, office) {
		return
	}
	all, err := s.Xreq.Store.ListTypes(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	out := []xreqTypeView{}
	for _, t := range all {
		if xreq.SameOffice(t.OfficeID, office) {
			out = append(out, xreqTypeView{Type: t, OfficeName: who.officeName(office)})
		}
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) xreqTypeSave(w http.ResponseWriter, r *http.Request) {
	var body struct {
		OfficeID         string       `json:"office_id"`
		Title            string       `json:"title"`
		Description      string       `json:"description"`
		Fields           []xreq.Field `json:"fields"`
		AllowAttachments bool         `json:"allow_attachments"`
		NeedsApproval    *bool        `json:"needs_approval"`
		TurnaroundDays   int          `json:"turnaround_days"`
		Active           *bool        `json:"active"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	who, err := s.xreqWho(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	org := s.org(r)
	in := xreq.TypeInput{Title: body.Title, Description: body.Description, Fields: body.Fields, AllowAttachments: body.AllowAttachments,
		NeedsApproval: body.NeedsApproval == nil || *body.NeedsApproval, TurnaroundDays: body.TurnaroundDays, Active: body.Active == nil || *body.Active}
	if id := chi.URLParam(r, "id"); id != "" {
		cur, err := s.Xreq.Store.GetType(r.Context(), org, id)
		if err != nil {
			s.xreqFail(w, err)
			return
		}
		if !s.xreqOfficeToManage(w, who, cur.OfficeID) {
			return
		}
		t, err := s.Xreq.UpdateType(r.Context(), org, id, who.user, in)
		if err != nil {
			s.xreqFail(w, err)
			return
		}
		writeJSON(w, http.StatusOK, xreqTypeView{Type: t, OfficeName: who.officeName(t.OfficeID)})
		return
	}
	office := normOffice(body.OfficeID)
	if !s.xreqOfficeToManage(w, who, office) {
		return
	}
	t, err := s.Xreq.CreateType(r.Context(), org, office, who.user, in)
	if err != nil {
		s.xreqFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, xreqTypeView{Type: t, OfficeName: who.officeName(office)})
}

// ---- requests ----

type xreqAttachmentView struct {
	N         int    `json:"n"`
	Name      string `json:"name"`
	Size      int64  `json:"size"`
	Truncated bool   `json:"truncated,omitempty"`
}

type xreqView struct {
	ID              string               `json:"id"`
	TypeID          string               `json:"type_id"`
	TypeTitle       string               `json:"type_title"`
	Title           string               `json:"title"`
	FromOffice      string               `json:"from_office"`
	FromOfficeName  string               `json:"from_office_name"`
	ToOffice        string               `json:"to_office"`
	ToOfficeName    string               `json:"to_office_name"`
	RequestedBy     string               `json:"requested_by"`
	RequestedByName string               `json:"requested_by_name"`
	Answers         []xreq.Answer        `json:"answers"`
	Attachments     []xreqAttachmentView `json:"attachments"`
	NeedsApproval   bool                 `json:"needs_approval"`
	Status          string               `json:"status"`
	Reason          string               `json:"reason,omitempty"`
	ResultText      string               `json:"result_text,omitempty"`
	ResultPath      string               `json:"result_path,omitempty"` // a file of the requester's department: only they get it
	DueAt           *time.Time           `json:"due_at,omitempty"`
	CreatedAt       time.Time            `json:"created_at"`
	UpdatedAt       time.Time            `json:"updated_at"`
	DeliveredAt     *time.Time           `json:"delivered_at,omitempty"`
	// What the caller is to this request.
	AsRequester bool `json:"as_requester"`
	AsReceiver  bool `json:"as_receiver"`
	CanDecide   bool `json:"can_decide"`
	CanCancel   bool `json:"can_cancel"`
}

func (w xreqWho) view(r xreq.Request) (xreqView, bool) {
	req, rec := w.asRequester(r), w.seesQueue(r.ToOffice)
	if !req && !rec {
		return xreqView{}, false
	}
	v := xreqView{ID: r.ID, TypeID: r.TypeID, TypeTitle: r.TypeTitle, Title: r.Title,
		FromOffice: r.FromOffice, FromOfficeName: w.officeName(r.FromOffice), ToOffice: r.ToOffice, ToOfficeName: w.officeName(r.ToOffice),
		RequestedBy: r.RequestedBy, RequestedByName: r.RequestedByName, Answers: r.Answers, Attachments: []xreqAttachmentView{},
		NeedsApproval: r.NeedsApproval, Status: r.Status, Reason: r.Reason, ResultText: r.ResultText, DueAt: r.DueAt,
		CreatedAt: r.CreatedAt, UpdatedAt: r.UpdatedAt, DeliveredAt: r.DeliveredAt, AsRequester: req, AsReceiver: rec}
	if v.Answers == nil {
		v.Answers = []xreq.Answer{}
	}
	if req {
		v.ResultPath = r.ResultPath
	}
	for i, a := range r.Attachments {
		v.Attachments = append(v.Attachments, xreqAttachmentView{N: i, Name: a.Name, Size: a.Size, Truncated: a.Truncated})
	}
	v.CanDecide = r.Status == xreq.StatusSent && w.manages(r.ToOffice)
	v.CanCancel = r.Status == xreq.StatusSent && w.user != "" && r.RequestedBy == w.user
	return v, true
}

// xreqSync moves the running requests along before they are read (see xreq.Service.Sync).
func (s *server) xreqSync(r *http.Request) {
	_ = s.Xreq.Sync(context.WithoutCancel(r.Context()), s.org(r))
}

func (s *server) xreqList(w http.ResponseWriter, r *http.Request) {
	who, err := s.xreqWho(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.xreqSync(r)
	all, err := s.Xreq.Store.ListRequests(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	office := strings.TrimSpace(r.URL.Query().Get("office_id"))
	out := []xreqView{}
	for i := len(all) - 1; i >= 0; i-- { // newest first
		q := all[i]
		if office != "" && !xreq.SameOffice(q.FromOffice, office) && !xreq.SameOffice(q.ToOffice, office) {
			continue
		}
		if v, ok := who.view(q); ok {
			out = append(out, v)
		}
	}
	writeJSON(w, http.StatusOK, out)
}

// xreqLoad reads one request the caller may see; anyone else gets "not found".
func (s *server) xreqLoad(w http.ResponseWriter, r *http.Request) (xreqWho, xreq.Request, xreqView, bool) {
	who, err := s.xreqWho(r)
	if err != nil {
		s.fail(w, err)
		return who, xreq.Request{}, xreqView{}, false
	}
	s.xreqSync(r)
	q, err := s.Xreq.Store.GetRequest(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.xreqFail(w, err)
		return who, q, xreqView{}, false
	}
	v, ok := who.view(q)
	if !ok {
		codeErr(w, http.StatusNotFound, "not_found", "Ese pedido no existe.")
		return who, q, v, false
	}
	return who, q, v, true
}

func (s *server) xreqGet(w http.ResponseWriter, r *http.Request) {
	if _, _, v, ok := s.xreqLoad(w, r); ok {
		writeJSON(w, http.StatusOK, v)
	}
}

// xreqAttachment: the text of one attachment, to the two sides of the request only.
func (s *server) xreqAttachment(w http.ResponseWriter, r *http.Request) {
	_, q, _, ok := s.xreqLoad(w, r)
	if !ok {
		return
	}
	n, err := strconv.Atoi(chi.URLParam(r, "n"))
	if err != nil || n < 0 || n >= len(q.Attachments) {
		codeErr(w, http.StatusNotFound, "not_found", "Ese archivo no existe.")
		return
	}
	a := q.Attachments[n]
	writeJSON(w, http.StatusOK, map[string]any{"name": a.Name, "size": a.Size, "text": a.Text, "truncated": a.Truncated})
}

func (s *server) xreqDecide(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Decision string `json:"decision"`
		Reason   string `json:"reason"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	who, q, _, ok := s.xreqLoad(w, r)
	if !ok {
		return
	}
	if !who.manages(q.ToOffice) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo el responsable del departamento que recibe el pedido puede aceptarlo o rechazarlo.")
		return
	}
	var approve bool
	switch body.Decision {
	case "approve":
		approve = true
	case "reject":
	default:
		codeErr(w, http.StatusBadRequest, "invalid", "Elige aceptar o rechazar el pedido.")
		return
	}
	done, err := s.Xreq.Decide(context.WithoutCancel(r.Context()), s.org(r), q.ID, who.user, approve, body.Reason)
	if err != nil {
		s.xreqFail(w, err)
		return
	}
	v, _ := who.view(done)
	writeJSON(w, http.StatusOK, v)
}

func (s *server) xreqCancel(w http.ResponseWriter, r *http.Request) {
	who, q, _, ok := s.xreqLoad(w, r)
	if !ok {
		return
	}
	if who.user == "" || q.RequestedBy != who.user {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo quien hizo el pedido puede retirarlo.")
		return
	}
	done, err := s.Xreq.Cancel(r.Context(), s.org(r), q.ID, who.user)
	if err != nil {
		s.xreqFail(w, err)
		return
	}
	v, _ := who.view(done)
	writeJSON(w, http.StatusOK, v)
}

func (s *server) xreqSubmit(w http.ResponseWriter, r *http.Request) {
	var body struct {
		TypeID       string            `json:"type_id"`
		FromOfficeID string            `json:"from_office_id"`
		Title        string            `json:"title"`
		Values       map[string]string `json:"values"`
		Attachments  []string          `json:"attachments"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	who, err := s.xreqWho(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	from := normOffice(body.FromOfficeID)
	// the person asks from a department of theirs (General is everybody's); anything else answers like a missing one
	if _, ok := who.m.Office(from); !ok || s.AuthEnabled && !who.m.IsMember(who.user, from) {
		codeErr(w, http.StatusNotFound, "not_found", "Ese departamento no existe.")
		return
	}
	org := s.org(r)
	ctx := r.Context()
	atts, err := s.xreqReadAttachments(ctx, who, from, body.Attachments)
	if err != nil {
		s.xreqFail(w, err)
		return
	}
	name := ""
	if p, ok := who.m.Person(who.user); ok {
		name = p.Name
	}
	q, t, err := s.Xreq.Submit(ctx, org, xreq.SubmitInput{TypeID: body.TypeID, FromOffice: from, By: who.user, ByName: name,
		Title: body.Title, Values: body.Values, Attachments: atts})
	if err != nil {
		s.xreqFail(w, err)
		return
	}
	if !t.NeedsApproval { // the type needs nobody's approval: the work starts at once
		if q, err = s.Xreq.Decide(context.WithoutCancel(ctx), org, q.ID, "", true, ""); err != nil {
			s.xreqFail(w, err)
			return
		}
	}
	v, _ := who.view(q)
	writeJSON(w, http.StatusCreated, v)
}

// xreqReadAttachments reads the files the person attaches, as them: they must be able to read each one, and it must
// belong to the asking department (General: a company file outside every department's folder). The text is copied into
// the request; nothing is shared in the drive.
func (s *server) xreqReadAttachments(ctx context.Context, who xreqWho, from string, paths []string) ([]xreq.Attachment, error) {
	if len(paths) == 0 {
		return nil, nil
	}
	if len(paths) > xreq.MaxAttachments {
		return nil, &xreq.Error{Code: "xreq_too_many_attachments", Msg: "Puedes adjuntar hasta " + strconv.Itoa(xreq.MaxAttachments) + " archivos.", Kind: domain.ErrInvalid}
	}
	missing := &xreq.Error{Code: "xreq_attachment_missing", Msg: "No encontramos uno de los archivos que adjuntaste.", Kind: domain.ErrNotFound}
	if s.Drive == nil {
		return nil, missing
	}
	var ownPrefix string
	if from != offices.GeneralID {
		f, err := s.Drive.OfficeFolder(ctx, from)
		if err != nil {
			return nil, missing
		}
		ownPrefix = strings.ToLower(f.Path) + "/"
	}
	out := make([]xreq.Attachment, 0, len(paths))
	for _, raw := range paths {
		p, err := drive.CleanPath(raw)
		if err != nil || s.Drive.PersonAccess(ctx, who.user, p) == drive.AccessNone {
			return nil, missing
		}
		lp := strings.ToLower(p) + "/"
		inOffices := strings.HasPrefix(lp, "/"+strings.ToLower(drive.RootOffices)+"/")
		if ownPrefix != "" && !strings.HasPrefix(lp, ownPrefix) || ownPrefix == "" && inOffices {
			return nil, &xreq.Error{Code: "xreq_attachment_other_office", Msg: "Solo puedes adjuntar archivos de tu propio departamento.", Kind: domain.ErrInvalid}
		}
		f, err := s.Drive.FileByPath(ctx, p)
		if err != nil || f.DeletedAt != nil {
			return nil, missing
		}
		tr, err := s.Drive.ReadText(ctx, f, 0, 0, xreq.MaxAttachmentText)
		if err != nil || strings.TrimSpace(tr.Text) == "" {
			return nil, &xreq.Error{Code: "xreq_attachment_unreadable", Msg: "No pudimos leer el contenido de " + f.Name + ". Adjunta un documento de texto, un PDF o una planilla.", Kind: domain.ErrInvalid}
		}
		out = append(out, xreq.Attachment{Name: f.Name, Path: f.Path, Size: f.Size, Text: tr.Text, Truncated: tr.More})
	}
	return out, nil
}

// nyXreq: the requests from other departments that wait for the person's answer (the leader of the receiving
// department, or the direction where it sees that department).
func (s *server) nyXreq(r *http.Request) needsyou.Source {
	if s.Xreq == nil || s.Offices == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindXreq, Collect: func(ctx context.Context, full bool) ([]needsyou.Item, error) {
		who, err := s.xreqWho(r)
		if err != nil {
			return nil, err
		}
		all, err := s.Xreq.Store.ListRequests(ctx, s.org(r))
		if err != nil {
			return nil, err
		}
		var out []needsyou.Item
		for _, q := range all {
			if q.Status != xreq.StatusSent || !who.manages(q.ToOffice) {
				continue
			}
			it := needsyou.Item{ID: q.ID, CreatedAt: q.CreatedAt, OfficeID: q.ToOffice, Target: "/pedidos?request=" + q.ID}
			if full {
				it.OfficeName = who.officeName(q.ToOffice)
				it.Title = q.RequestedByName + " (" + who.officeName(q.FromOffice) + ") pide: " + q.TypeTitle
				it.Detail = q.Title
				it.Params = map[string]string{"person_name": q.RequestedByName, "from_office": who.officeName(q.FromOffice), "type": q.TypeTitle}
			}
			out = append(out, it)
		}
		return out, nil
	}}
}
