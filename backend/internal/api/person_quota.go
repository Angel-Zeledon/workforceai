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

// Monthly quota per person (internal/personquota). The direction sets the default and the exceptions; a leader sets
// those of the people of their department within the ceiling the direction allows; the person sees a kind notice at 80%
// and cannot START new work at 100% (running work is never cut) but can ask their leader for more, which lands in
// "Te necesitan" of the leader (or of the direction when the department has none).
//
//	GET  /quota/me                       my month: limit, spend, state (none|ok|near|over) and my pending request
//	POST /quota/me/requests              "Pedir más a mi responsable" (202 with the request; idempotent while one is pending)
//	GET  /quota/people                   direction: everybody; leader: the people of their departments; with the config
//	PUT  /quota/config                   direction: {default_usd, leader_max_usd}
//	PUT  /quota/people/{id}              direction or the leader of that person: {monthly_usd: number|null}
//	POST /quota/requests/{id}/approve    {extra_usd} adds it to the person's quota of that month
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
	r.With(read).Post("/quota/requests/{id}/approve", s.quotaDecide(true))
	r.With(read).Post("/quota/requests/{id}/deny", s.quotaDecide(false))
}

const quotaReachedMsg = "Llegaste a tu cupo del mes. Lo que ya estaba en marcha sigue; para pedir algo nuevo, pide más a tu responsable."

func (s *server) quotaFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, personquota.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", err.Error())
	case errors.Is(err, personquota.ErrForbidden):
		codeErr(w, http.StatusForbidden, "person_quota_ceiling", err.Error())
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

// quotaOffice is the department that decides about a person's request: the first office (not General) they belong to,
// when it has a responsible other than themselves; "" = the direction.
func quotaOffice(m *offices.Model, person string) string {
	if m == nil {
		return ""
	}
	for _, id := range m.OfficesOf(person) {
		o, ok := m.Office(id)
		if !ok || o.General {
			continue
		}
		if slices.ContainsFunc(o.Leads, func(l string) bool { return l != person }) {
			return o.ID
		}
		return ""
	}
	return ""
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
			if q.Person == person {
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
	req, created, err := s.PersonQuota.Ask(r.Context(), org, person, quotaOffice(s.quotaModel(r), person))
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

type quotaPerson struct {
	UserID     string `json:"user_id"`
	Name       string `json:"name"`
	OfficeID   string `json:"office_id,omitempty"`
	OfficeName string `json:"office_name,omitempty"`
	personquota.Status
	// Editable: the caller may set this person's quota.
	Editable bool `json:"editable"`
}

// quotaScope tells which people the caller manages: everybody for the direction, the members of the offices they lead
// for a leader (never General). ok=false: they manage nobody.
func (s *server) quotaScope(r *http.Request, m *offices.Model) (admin bool, led []string, ok bool) {
	v := s.viewer(r)
	if v.Admin {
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

// quotaManages reports whether the caller may set the quota of person.
func (s *server) quotaManages(r *http.Request, m *offices.Model, person string) (allowed, byLeader bool) {
	admin, led, ok := s.quotaScope(r, m)
	if !ok {
		return false, false
	}
	if admin {
		return true, false
	}
	if person == s.viewer(r).UserID {
		return false, true // nobody raises their own quota
	}
	for _, id := range led {
		if m.IsMember(person, id) {
			return true, true
		}
	}
	return false, true
}

func (s *server) quotaPeople(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	m := s.quotaModel(r)
	admin, led, ok := s.quotaScope(r, m)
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
		if !admin {
			in := false
			for _, lid := range led {
				in = in || m.IsMember(id, lid)
			}
			if !in {
				continue
			}
		}
		qp.Editable, _ = s.quotaManages(r, m, id)
		people = append(people, qp)
	}
	sort.SliceStable(people, func(i, j int) bool { return people[i].SpentUSD > people[j].SpentUSD })
	writeJSON(w, http.StatusOK, map[string]any{
		"month_start": personquota.MonthStart(time.Now()), "config": sn.Cfg, "ceiling_usd": personquota.Ceiling(sn.Cfg),
		"can_edit_config": admin, "people": people,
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
	if !s.viewer(r).Admin {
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
	s.quotaAudit(r, "quota.config_set", "org", s.org(r), map[string]any{"default_usd": body.DefaultUSD, "leader_max_usd": body.LeaderMaxUSD})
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
	allowed, byLeader := s.quotaManages(r, m, person)
	if !allowed {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	if m != nil {
		if _, ok := m.Person(person); !ok {
			codeErr(w, http.StatusNotFound, "not_found", "not found")
			return
		}
	}
	if err := s.PersonQuota.SetPerson(r.Context(), s.org(r), person, body.MonthlyUSD, application.ActorFrom(r.Context(), "user"), byLeader); err != nil {
		s.quotaFail(w, err)
		return
	}
	d := map[string]any{"monthly_usd": nil}
	if body.MonthlyUSD != nil {
		d["monthly_usd"] = *body.MonthlyUSD
	}
	s.quotaAudit(r, "quota.person_set", "person", person, d)
	st, err := s.quotaStatusOf(r.Context(), s.org(r), person)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, st)
}

// quotaMayDecide: the direction decides every request; a leader the requests of the offices they lead; nobody their own.
func (s *server) quotaMayDecide(r *http.Request, m *offices.Model, q personquota.Request) (allowed, byLeader bool) {
	v := s.viewer(r)
	if v.UserID != "" && v.UserID == q.Person {
		return false, false
	}
	if v.Admin {
		return true, false
	}
	return q.OfficeID != "" && m != nil && m.IsLead(v.UserID, q.OfficeID), true
}

func (s *server) quotaDecide(approve bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		org, id := s.org(r), chi.URLParam(r, "id")
		var body struct {
			ExtraUSD float64 `json:"extra_usd"`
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
		allowed, byLeader := s.quotaMayDecide(r, s.quotaModel(r), q)
		if !allowed {
			codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
			return
		}
		out, err := s.PersonQuota.Resolve(r.Context(), org, id, approve, body.ExtraUSD, application.ActorFrom(r.Context(), "user"), byLeader)
		if err != nil {
			s.quotaFail(w, err)
			return
		}
		s.quotaAudit(r, "quota.request_"+out.Status, "person", out.Person, map[string]any{"request_id": out.ID, "extra_usd": out.ExtraUSD, "month": out.Month})
		writeJSON(w, http.StatusOK, out)
	}
}

// nyQuota: the pending requests for more quota that the person may decide (the direction: all; a leader: those of the
// offices they lead; never their own). The list links to the screen of the spend where they are answered.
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
			if ok, _ := s.quotaMayDecide(r, m, q); !ok {
				continue
			}
			it := needsyou.Item{ID: q.ID, CreatedAt: q.CreatedAt, Target: "/quota?request=" + q.ID, Params: map[string]string{"month": q.Month}}
			if full {
				name := q.Person
				if m != nil {
					if p, ok := m.Person(q.Person); ok && p.Name != "" {
						name = p.Name
					}
				}
				it.Params["person"] = q.Person
				it.Title = fmt.Sprintf("%s pide más cupo para este mes", name)
				if st, err := s.quotaStatusOf(ctx, s.org(r), q.Person); err == nil {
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
