package api

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"slices"
	"sort"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/needsyou"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/personquota"
)

// Monthly quota per account (internal/personquota). Only an administrator account (canEditRouting: the owner, or an admin with
// the platform function) sets it: the company's default, one per department (it goes down the tree) and the exceptions. A
// leader sees the spend of their people and may ask for more for the whole department; an account sees a kind notice at 80%,
// cannot START new work at 100% (running work is never cut) and may ask for more. Every request lands in "Te necesitan" of
// the administrators and only they answer it.
//
//	GET  /quota/me                          my month: limit, spend, state (none|ok|near|over) and my pending request
//	POST /quota/me/requests                 {note} "Pedir más" (202 with the request; idempotent while one is pending)
//	GET  /quota/people                      direction: everybody; leader: the people of their departments; with the config
//	PUT  /quota/config                      administrator: {default_usd, alert_pcts}
//	PUT  /quota/people/{id}                 administrator: {monthly_usd: number|null}
//	PUT  /quota/departments/{id}            administrator: {monthly_usd: number|null} per account of the department
//	POST /quota/departments/{id}/requests   {note} the leader asks for more for the department (202)
//	POST /quota/requests/{id}/approve       account: {extra_usd} for that month; department: {monthly_usd}, its new limit
//	POST /quota/requests/{id}/deny

func (s *server) mountPersonQuota(r chi.Router) {
	if s.PersonQuota == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // every role holds it; each handler checks who may do what
	r.With(read).Get("/quota/me", s.quotaMe)
	r.With(read).Post("/quota/me/requests", s.quotaAsk)
	r.With(read).Get("/quota/people", s.quotaPeople)
	r.With(read).Put("/quota/config", s.quotaSetConfig)
	r.With(read).Put("/quota/people/{id}", s.quotaSetPerson)
	r.With(read).Put("/quota/departments/{id}", s.quotaSetDepartment)
	r.With(read).Post("/quota/departments/{id}/requests", s.quotaAskDepartment)
	r.With(read).Post("/quota/requests/{id}/approve", s.quotaDecide(true))
	r.With(read).Post("/quota/requests/{id}/deny", s.quotaDecide(false))
}

const quotaReachedMsg = "Llegaste a tu límite del mes. Lo que ya estaba en marcha sigue; para pedir algo nuevo, pide más a un administrador."

func (s *server) quotaFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, personquota.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", err.Error())
	case errors.Is(err, personquota.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "not found")
	default:
		s.fail(w, err)
	}
}

// personSpend is what the person spent this month: the ledger rows that carry them as the one who asked.
func (s *server) personSpend(ctx context.Context, org string) (map[string]float64, error) {
	usage, err := s.Store.ListUsage(ctx, org)
	if err != nil {
		return nil, err
	}
	since := personquota.MonthStart(time.Now())
	out := map[string]float64{}
	for _, u := range usage {
		if u.UserID != "" && !u.TS.Before(since) {
			out[u.UserID] += u.CostUSD
		}
	}
	return out, nil
}

func (s *server) quotaStatusOf(ctx context.Context, org, person string) (personquota.Status, error) {
	spend, err := s.personSpend(ctx, org)
	if err != nil {
		return personquota.Status{}, err
	}
	return s.PersonQuota.Status(ctx, org, person, spend[person])
}

// quotaGate refuses (402 with a plain sentence) what a person STARTS once their month quota is used: a request or a
// chat message. It returns false when it answered. Work already running is never touched: nothing here reaches the
// budget guard of the calls in flight. A broken quota ledger lets the person work (it must not silence the chat).
func (s *server) quotaGate(w http.ResponseWriter, r *http.Request) bool {
	if !s.quotaOver(r) {
		return true
	}
	codeErr(w, http.StatusPaymentRequired, "person_quota_reached", quotaReachedMsg)
	return false
}

// quotaOver reports whether the person of the request has used their month quota (a broken ledger says no).
func (s *server) quotaOver(r *http.Request) bool {
	if s.PersonQuota == nil || !s.AuthEnabled {
		return false
	}
	person := application.PersonFrom(r.Context())
	if person == "" {
		return false
	}
	st, err := s.quotaStatusOf(r.Context(), s.org(r), person)
	if err != nil {
		if s.Log != nil {
			s.Log.Warn("person quota check failed", "err", err)
		}
		return false
	}
	return st.State == personquota.StateOver
}

func (s *server) quotaModel(r *http.Request) *offices.Model {
	if s.Offices == nil {
		return nil
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		return nil
	}
	return m
}

type quotaMine struct {
	personquota.Status
	// CanAsk: the person may ask their leader for more (they are over or near the quota and nothing is pending).
	Asked     bool   `json:"asked"` // a request of this month is pending
	RequestID string `json:"request_id,omitempty"`
}

func (s *server) quotaMe(w http.ResponseWriter, r *http.Request) {
	org, person := s.org(r), application.PersonFrom(r.Context())
	if person == "" {
		writeJSON(w, http.StatusOK, quotaMine{Status: personquota.Status{State: personquota.StateNone}})
		return
	}
	st, err := s.quotaStatusOf(r.Context(), org, person)
	if err != nil {
		s.fail(w, err)
		return
	}
	out := quotaMine{Status: st}
	if pend, err := s.PersonQuota.Store.ListRequests(r.Context(), org, personquota.Pending); err == nil {
		for _, q := range pend {
			if q.Person == person && q.Scope != personquota.ScopeDepartment {
				out.Asked, out.RequestID = true, q.ID
			}
		}
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) quotaAsk(w http.ResponseWriter, r *http.Request) {
	org, person := s.org(r), application.PersonFrom(r.Context())
	if person == "" {
		codeErr(w, http.StatusForbidden, "forbidden", "only a person can ask for more")
		return
	}
	note, ok := s.quotaNote(w, r)
	if !ok {
		return
	}
	req, created, err := s.PersonQuota.Ask(r.Context(), org, person, firstOffice(s.quotaModel(r), person), note)
	if err != nil {
		s.quotaFail(w, err)
		return
	}
	if created && s.Rec != nil {
		s.Rec.Audit(application.WithOrg(r.Context(), org), domain.AuditLog{Actor: person, Action: "quota.more_requested", Entity: "person", EntityID: person,
			Details: map[string]any{"request_id": req.ID, "office_id": req.OfficeID}})
	}
	writeJSON(w, http.StatusAccepted, req)
}

// quotaNote reads the reason of a request ({note}; an empty body is a request without a reason). ok=false: it answered.
func (s *server) quotaNote(w http.ResponseWriter, r *http.Request) (string, bool) {
	var body struct {
		Note string `json:"note"`
	}
	if r.ContentLength == 0 {
		return "", true
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return "", false
	}
	return body.Note, true
}

// quotaAskDepartment: the leader of a department asks for a higher limit for all its accounts.
func (s *server) quotaAskDepartment(w http.ResponseWriter, r *http.Request) {
	org, person, office := s.org(r), application.PersonFrom(r.Context()), chi.URLParam(r, "id")
	m := s.quotaModel(r)
	if person == "" || m == nil || office == offices.GeneralID || !m.IsLead(person, office) {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	note, ok := s.quotaNote(w, r)
	if !ok {
		return
	}
	req, created, err := s.PersonQuota.AskDepartment(r.Context(), org, person, office, note)
	if err != nil {
		s.quotaFail(w, err)
		return
	}
	if created {
		s.quotaAudit(r, "quota.more_requested", "office", office, map[string]any{"request_id": req.ID, "scope": req.Scope})
	}
	writeJSON(w, http.StatusAccepted, req)
}

// quotaSetDepartment sets the monthly limit of each account of a department (General: the accounts without one).
func (s *server) quotaSetDepartment(w http.ResponseWriter, r *http.Request) {
	if !s.canEditRouting(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	office := chi.URLParam(r, "id")
	var body struct {
		MonthlyUSD *float64 `json:"monthly_usd"` // null = follow the department above or the company's
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	m := s.quotaModel(r)
	if m == nil {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	if _, ok := m.Office(office); !ok {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	depts, err := s.PersonQuota.Store.DeptQuotas(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	if err := s.PersonQuota.SetDepartment(r.Context(), s.org(r), office, body.MonthlyUSD, application.ActorFrom(r.Context(), "user")); err != nil {
		s.quotaFail(w, err)
		return
	}
	d := map[string]any{"before": nil, "after": nil}
	if v, ok := depts[office]; ok {
		d["before"] = v
	}
	if body.MonthlyUSD != nil {
		d["after"] = *body.MonthlyUSD
	}
	s.quotaAudit(r, "settings.person_quota", "office", office, d)
	sn, err := s.PersonQuota.Load(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, quotaDeptOf(sn, m, office))
}

// quotaDept is the monthly limit per account of a department.
type quotaDept struct {
	OfficeID     string   `json:"office_id"`
	Name         string   `json:"name"`
	OwnUSD       *float64 `json:"own_usd"` // null = none of its own
	EffectiveUSD float64  `json:"effective_usd"`
	From         string   `json:"from"`  // the department that sets it, or "company"
	Asked        bool     `json:"asked"` // its leader asked for more and nobody answered yet
}

func quotaDeptOf(sn personquota.Snapshot, m *offices.Model, office string) quotaDept {
	d := quotaDept{OfficeID: office}
	if o, ok := m.Office(office); ok {
		d.Name = o.Name
	}
	if v, ok := sn.Depts[office]; ok {
		d.OwnUSD = &v
	}
	d.EffectiveUSD, d.From = personquota.BaseQuota(sn.Cfg, nil, sn.Depts, append([]string{office}, m.Ancestors(office)...))
	return d
}

type quotaPerson struct {
	UserID     string `json:"user_id"`
	Name       string `json:"name"`
	OfficeID   string `json:"office_id,omitempty"`
	OfficeName string `json:"office_name,omitempty"`
	personquota.Status
	// Editable: the caller may set this person's quota.
	Editable bool `json:"editable"`
}

// quotaScope tells which people the caller sees: everybody for the direction and the administrators, the members of the
// offices they lead for a leader (never General). ok=false: they see nobody.
func (s *server) quotaScope(r *http.Request, m *offices.Model) (all bool, led []string, ok bool) {
	v := s.viewer(r)
	if v.Admin || s.canEditRouting(r) {
		return true, nil, true
	}
	if m == nil {
		return false, nil, false
	}
	for _, o := range m.Offices() {
		if !o.General && m.IsLead(v.UserID, o.ID) {
			led = append(led, o.ID)
		}
	}
	return false, led, len(led) > 0
}

func (s *server) quotaPeople(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	m := s.quotaModel(r)
	all, led, ok := s.quotaScope(r, m)
	canEdit := s.canEditRouting(r)
	if !ok {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	spend, err := s.personSpend(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	sn, err := s.PersonQuota.Load(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	var ids []string
	if m != nil {
		if g, okg := m.Office(offices.GeneralID); okg {
			ids = g.Members
		}
	}
	people := []quotaPerson{}
	seen := map[string]bool{}
	for _, id := range ids {
		if seen[id] {
			continue
		}
		seen[id] = true
		p, _ := m.Person(id)
		qp := quotaPerson{UserID: id, Name: p.Name, Status: sn.StatusOf(id, spend[id])}
		if oid := firstOffice(m, id); oid != "" {
			if o, ok := m.Office(oid); ok {
				qp.OfficeID, qp.OfficeName = o.ID, o.Name
			}
		}
		if !all {
			in := false
			for _, lid := range led {
				in = in || m.IsMember(id, lid)
			}
			if !in {
				continue
			}
		}
		qp.Editable = canEdit
		people = append(people, qp)
	}
	sort.SliceStable(people, func(i, j int) bool { return people[i].SpentUSD > people[j].SpentUSD })
	asked := map[string]bool{}
	if pend, err := s.PersonQuota.Store.ListRequests(r.Context(), org, personquota.Pending); err == nil {
		for _, q := range pend {
			asked[q.OfficeID] = asked[q.OfficeID] || q.Scope == personquota.ScopeDepartment
		}
	}
	depts := []quotaDept{}
	if m != nil {
		for _, o := range m.Offices() {
			if all || slices.Contains(led, o.ID) {
				d := quotaDeptOf(sn, m, o.ID)
				d.Asked = asked[o.ID]
				depts = append(depts, d)
			}
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"month_start": personquota.MonthStart(time.Now()), "config": sn.Cfg,
		"can_edit_config": canEdit, "people": people, "departments": depts,
	})
}

// firstOffice is the first office (not General) a person belongs to.
func firstOffice(m *offices.Model, person string) string {
	if m == nil {
		return ""
	}
	for _, id := range m.OfficesOf(person) {
		if o, ok := m.Office(id); ok && !o.General {
			return id
		}
	}
	return ""
}

func (s *server) quotaSetConfig(w http.ResponseWriter, r *http.Request) {
	if !s.canEditRouting(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	var body personquota.Config
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.PersonQuota.SetConfig(r.Context(), s.org(r), body); err != nil {
		s.quotaFail(w, err)
		return
	}
	s.quotaAudit(r, "settings.person_quota", "org", s.org(r), map[string]any{"default_usd": body.DefaultUSD, "alert_pcts": body.AlertPcts})
	writeJSON(w, http.StatusOK, body)
}

func (s *server) quotaAudit(r *http.Request, action, entity, id string, details map[string]any) {
	if s.Rec != nil {
		s.Rec.Audit(application.WithOrg(r.Context(), s.org(r)), domain.AuditLog{Actor: application.ActorFrom(r.Context(), "user"), Action: action, Entity: entity, EntityID: id, Details: details})
	}
}

func (s *server) quotaSetPerson(w http.ResponseWriter, r *http.Request) {
	person := chi.URLParam(r, "id")
	var body struct {
		MonthlyUSD *float64 `json:"monthly_usd"` // null = follow the default; 0 = no quota
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	m := s.quotaModel(r)
	if !s.canEditRouting(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	if m != nil {
		if _, ok := m.Person(person); !ok {
			codeErr(w, http.StatusNotFound, "not_found", "not found")
			return
		}
	}
	if err := s.PersonQuota.SetPerson(r.Context(), s.org(r), person, body.MonthlyUSD, application.ActorFrom(r.Context(), "user")); err != nil {
		s.quotaFail(w, err)
		return
	}
	d := map[string]any{"monthly_usd": nil}
	if body.MonthlyUSD != nil {
		d["monthly_usd"] = *body.MonthlyUSD
	}
	s.quotaAudit(r, "settings.person_quota", "person", person, d)
	st, err := s.quotaStatusOf(r.Context(), s.org(r), person)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, st)
}

// quotaMayDecide: only an administrator account answers a request, and never the one it asked for itself.
func (s *server) quotaMayDecide(r *http.Request, q personquota.Request) bool {
	return s.canEditRouting(r) && (q.Scope == personquota.ScopeDepartment || q.Person != s.viewer(r).UserID)
}

func (s *server) quotaDecide(approve bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		org, id := s.org(r), chi.URLParam(r, "id")
		var body struct {
			ExtraUSD   float64 `json:"extra_usd"`   // a request of an account
			MonthlyUSD float64 `json:"monthly_usd"` // a request of a department
		}
		if approve {
			if err := s.decode(w, r, &body); err != nil {
				s.fail(w, err)
				return
			}
		}
		q, err := s.PersonQuota.Store.GetRequest(r.Context(), org, id)
		if err != nil {
			s.quotaFail(w, err)
			return
		}
		if !s.quotaMayDecide(r, q) {
			codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
			return
		}
		by, out := application.ActorFrom(r.Context(), "user"), personquota.Request{}
		if q.Scope == personquota.ScopeDepartment {
			out, err = s.PersonQuota.ResolveDepartment(r.Context(), org, id, approve, body.MonthlyUSD, by)
		} else {
			out, err = s.PersonQuota.Resolve(r.Context(), org, id, approve, body.ExtraUSD, by)
		}
		if err != nil {
			s.quotaFail(w, err)
			return
		}
		s.quotaAudit(r, "quota.request_"+out.Status, "person", out.Person, map[string]any{"request_id": out.ID, "scope": out.Scope, "office_id": out.OfficeID, "extra_usd": out.ExtraUSD, "monthly_usd": out.MonthlyUSD, "month": out.Month})
		writeJSON(w, http.StatusOK, out)
	}
}

// nyQuota: the pending requests for more, for the administrator accounts (never their own). The list links to the screen of the spend where they are answered.
func (s *server) nyQuota(r *http.Request) needsyou.Source {
	if s.PersonQuota == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindQuota, Collect: func(ctx context.Context, full bool) ([]needsyou.Item, error) {
		pend, err := s.PersonQuota.Store.ListRequests(ctx, s.org(r), personquota.Pending)
		if err != nil || len(pend) == 0 {
			return nil, err
		}
		m := s.quotaModel(r)
		var out []needsyou.Item
		for _, q := range pend {
			if !s.quotaMayDecide(r, q) {
				continue
			}
			it := needsyou.Item{ID: q.ID, CreatedAt: q.CreatedAt, Target: "/quota?request=" + q.ID, Params: map[string]string{"month": q.Month, "scope": q.Scope, "office_id": q.OfficeID, "note": q.Note}}
			if full {
				name := q.Person
				if m != nil {
					if p, ok := m.Person(q.Person); ok && p.Name != "" {
						name = p.Name
					}
				}
				it.Params["person"] = q.Person
				it.Title = fmt.Sprintf("%s pide un límite mayor para este mes", name)
				if q.Scope == personquota.ScopeDepartment {
					office := q.OfficeID
					if m != nil {
						if o, ok := m.Office(q.OfficeID); ok {
							office = o.Name
						}
					}
					it.Title, it.Detail = fmt.Sprintf("%s pide un límite mayor para las cuentas de %s", name, office), q.Note
					it.Params["office"] = office
				} else if st, err := s.quotaStatusOf(ctx, s.org(r), q.Person); err == nil {
					it.Detail = fmt.Sprintf("Lleva $%.2f de $%.2f.", st.SpentUSD, st.LimitUSD)
					it.Params["spent"], it.Params["limit"] = fmt.Sprintf("%.2f", st.SpentUSD), fmt.Sprintf("%.2f", st.LimitUSD)
				}
				it.Params["person_name"] = name
			}
			out = append(out, it)
		}
		return out, nil
	}}
}
