package api

import (
	"encoding/json"
	"math"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"time"

	"aiworkforce/backend/internal/deptstart"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// GET /direction/adoption?weeks=8&office=<id>: how the departments use the platform over time (people with access,
// people who were active, conversations, finished requests, approvals decided and how long they took, the agents
// most used) and who has not started yet. Owner and admins see every department; the lead of a department sees
// the departments they lead; anyone else gets 403. Weeks run from Monday 00:00 UTC. It carries counts and names
// only: never the text of a conversation or request, and for a private office the viewer is not part of, only counts.
// The numbers are use, not savings: nothing here says time or people saved. The names of the people who have not started
// are left out unless the company turned the per-person detail on (GET /settings/usage-detail); counts always show.
//
// Sources: the audit trail ("chat.turn" and "request.created" say who used which agent in which office and when,
// "request.status.done" when a request finished), the approvals (created and resolved times) and the offices model.

const (
	adoptionDefaultWeeks = 8
	adoptionMinWeeks     = 4
	adoptionMaxWeeks     = 12
	adoptionAuditPages   = 300 // 300k entries: a ceiling so one report cannot read the trail forever
	adoptionTopAgents    = 5
	adoptionMaxNames     = 200
)

// adoptionNow is the clock of the report (a test replaces it to cut weeks at known days).
var adoptionNow = time.Now

type adoptionWeek struct {
	Start            string   `json:"start"` // Monday, YYYY-MM-DD (UTC)
	ActivePeople     int      `json:"active_people"`
	Conversations    int      `json:"conversations"`
	RequestsDone     int      `json:"requests_done"`
	ApprovalsDecided int      `json:"approvals_decided"`
	AvgDecisionHours *float64 `json:"avg_decision_hours"` // nil when nothing was decided that week
}

type adoptionAgent struct {
	AgentID string `json:"agent_id"`
	Name    string `json:"name"`
	Uses    int    `json:"uses"`
}

type adoptionTotals struct {
	Conversations    int      `json:"conversations"`
	RequestsDone     int      `json:"requests_done"`
	ApprovalsDecided int      `json:"approvals_decided"`
	AvgDecisionHours *float64 `json:"avg_decision_hours"`
}

type adoptionDept struct {
	ID         string `json:"id"`
	Name       string `json:"name"`
	General    bool   `json:"general"`
	Visibility string `json:"visibility"`
	// CountsOnly: the viewer is not part of this private office, so names (people, agents) are left out.
	CountsOnly bool `json:"counts_only"`
	// Suppressed: the department has fewer people than the smallest group the company shows (MinGroup), so none of its
	// usage figures is given: with two or three people an aggregate says who did what.
	Suppressed      bool            `json:"suppressed"`
	MinGroup        int             `json:"min_group,omitempty"`
	People          int             `json:"people"`
	ActiveInRange   int             `json:"active_people_range"` // different people active at some point of the range
	NotStartedCount int             `json:"not_started_count"`
	NotStarted      []personRef     `json:"not_started"`
	Certified       *int            `json:"certified"` // leaders and direction with an exam certificate; nil when the training centre is not there
	Trained         *int            `json:"trained"`   // people whose employee training is up to date; nil when the training centre is not there
	Weeks           []adoptionWeek  `json:"weeks"`
	Totals          adoptionTotals  `json:"totals"`
	TopAgents       []adoptionAgent `json:"top_agents"`
	AgentsUsed      int             `json:"agents_used"`
}

// weekStart is the Monday 00:00 UTC of the week of t.
func weekStart(t time.Time) time.Time {
	t = t.UTC()
	d := (int(t.Weekday()) + 6) % 7 // Monday = 0
	return time.Date(t.Year(), t.Month(), t.Day()-d, 0, 0, 0, 0, time.UTC)
}

func avgPtr(sum float64, n int) *float64 {
	if n == 0 {
		return nil
	}
	v := math.Round(sum/float64(n)*100) / 100
	return &v
}

type adoptionAcc struct {
	active  []map[string]bool
	convs   []map[string]bool
	done    []int
	decided []int
	hours   []float64
	agents  map[string]int
}

func (s *server) directionAdoption(w http.ResponseWriter, r *http.Request) {
	ctx, org := r.Context(), s.org(r)
	if s.Offices == nil || s.Audit == nil {
		codeErr(w, http.StatusNotFound, "not_found", "the adoption report is not available here")
		return
	}
	v := s.viewer(r)
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	led := map[string]bool{}
	for _, o := range m.Offices() {
		if o.ID != offices.GeneralID && m.IsLead(v.UserID, o.ID) {
			led[o.ID] = true
		}
	}
	if !v.Admin && len(led) == 0 {
		codeErr(w, http.StatusForbidden, "forbidden", "only the owner, the admins and the people responsible for a department see the adoption report")
		return
	}
	weeks := adoptionDefaultWeeks
	if q := r.URL.Query().Get("weeks"); q != "" {
		n, err := strconv.Atoi(q)
		if err != nil || n < adoptionMinWeeks || n > adoptionMaxWeeks {
			codeErr(w, http.StatusBadRequest, "invalid", "weeks must be a number between 4 and 12")
			return
		}
		weeks = n
	}
	known := map[string]bool{}
	for _, o := range m.Offices() {
		known[o.ID] = true
	}
	only := r.URL.Query().Get("office")
	if only != "" {
		if !known[only] {
			codeErr(w, http.StatusNotFound, "not_found", "that department does not exist")
			return
		}
		if !v.Admin && !led[only] {
			codeErr(w, http.StatusForbidden, "forbidden", "you do not lead that department")
			return
		}
	}
	now := adoptionNow().UTC()
	first := weekStart(now).AddDate(0, 0, -7*(weeks-1))
	end := weekStart(now).AddDate(0, 0, 7)
	weekOf := func(t time.Time) int { // -1 outside the range
		t = t.UTC()
		if t.Before(first) || !t.Before(end) {
			return -1
		}
		return int(t.Sub(first) / (7 * 24 * time.Hour))
	}

	agentOffice := map[string]string{}
	agentName := map[string]string{}
	for _, a := range m.Agents() {
		agentOffice[a.ID] = m.Agent(a.ID).OfficeID
		agentName[a.ID] = a.Name
	}
	acc := map[string]*adoptionAcc{}
	for _, o := range m.Offices() {
		a := &adoptionAcc{agents: map[string]int{}, active: make([]map[string]bool, weeks), convs: make([]map[string]bool, weeks),
			done: make([]int, weeks), decided: make([]int, weeks), hours: make([]float64, weeks)}
		for i := range a.active {
			a.active[i], a.convs[i] = map[string]bool{}, map[string]bool{}
		}
		acc[o.ID] = a
	}
	officeOf := func(id string) string {
		if known[id] && id != "" {
			return id
		}
		return offices.GeneralID
	}

	// who has used the platform at all (to tell who has not started) and who was active each week
	everActor := map[string]bool{}
	practice := map[string]bool{}
	if reqs, err := s.Store.ListRequests(ctx, s.org(r)); err == nil {
		practice = deptstart.PracticeRequests(reqs) // a request made from a practice step is not adoption
	}
	for _, action := range []string{"chat.turn", "request.created"} {
		cursor := ""
		for page := 0; page < adoptionAuditPages; page++ {
			res, err := s.Audit.Query(ctx, domain.AuditQuery{Action: action, Limit: domain.MaxAuditPage, Cursor: cursor})
			if err != nil {
				s.fail(w, err)
				return
			}
			for _, e := range res.Items {
				if e.Actor == "" || e.Actor == "user" || e.Actor == "system" || strings.HasPrefix(e.Actor, "standing:") {
					continue
				}
				if action == "request.created" && practice[e.RequestID] {
					continue
				}
				everActor[e.Actor] = true
				var d struct {
					Office     string   `json:"office"`
					Responders []string `json:"responders"`
				}
				if raw, err := json.Marshal(e.Details); err == nil {
					_ = json.Unmarshal(raw, &d)
				}
				off := d.Office
				if off == "" && action == "chat.turn" && len(d.Responders) > 0 {
					off = agentOffice[d.Responders[0]] // earlier entries did not record the office: the one of the first agent
				}
				off = officeOf(off)
				if !m.IsMember(e.Actor, off) {
					continue // only people with access to that department count as its people
				}
				wk := weekOf(e.TS)
				if wk < 0 {
					continue
				}
				a := acc[off]
				a.active[wk][e.Actor] = true
				if action == "chat.turn" {
					a.convs[wk][e.EntityID] = true
					for _, ag := range d.Responders {
						a.agents[ag]++
					}
				}
			}
			if res.NextCursor == "" {
				break
			}
			cursor = res.NextCursor
		}
	}

	reqs, err := s.Store.ListRequests(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	reqOffice := map[string]string{}
	for _, q := range reqs {
		reqOffice[q.ID] = officeOf(q.OfficeID)
	}
	cursor := ""
	for page := 0; page < adoptionAuditPages; page++ {
		from := first
		res, err := s.Audit.Query(ctx, domain.AuditQuery{Action: "request.status.done", From: &from, Limit: domain.MaxAuditPage, Cursor: cursor})
		if err != nil {
			s.fail(w, err)
			return
		}
		for _, e := range res.Items {
			if off, ok := reqOffice[e.EntityID]; ok {
				if wk := weekOf(e.TS); wk >= 0 {
					acc[off].done[wk]++
				}
			}
		}
		if res.NextCursor == "" {
			break
		}
		cursor = res.NextCursor
	}

	tasks, err := s.Store.ListTasks(ctx, org, "", "")
	if err != nil {
		s.fail(w, err)
		return
	}
	taskOffice := map[string]string{}
	for _, t := range tasks {
		taskOffice[t.ID] = t.OfficeID
	}
	aps, err := s.Store.ListApprovals(ctx, org, "")
	if err != nil {
		s.fail(w, err)
		return
	}
	for _, ap := range aps {
		if ap.ResolvedAt == nil || (ap.Status != domain.ApprovalApproved && ap.Status != domain.ApprovalRejected) {
			continue
		}
		if len(ap.Decisions) > 0 && strings.HasPrefix(ap.Decisions[0].By, "standing:") {
			continue // a standing permission decided it: nobody was asked
		}
		wk := weekOf(*ap.ResolvedAt)
		if wk < 0 {
			continue
		}
		off := taskOffice[ap.TaskID]
		if !known[off] || off == "" {
			off = agentOffice[ap.AgentID]
		}
		a := acc[officeOf(off)]
		a.decided[wk]++
		if h := ap.ResolvedAt.Sub(ap.CreatedAt).Hours(); h > 0 {
			a.hours[wk] += h
		}
	}

	certified, trained := map[string]int{}, map[string]int{}
	hasAcademy := false
	if s.Academy != nil {
		team, err := s.Academy.Team(ctx, org, func(user string) ([]string, bool) { return m.OfficesOf(user), true })
		if err != nil {
			s.fail(w, err)
			return
		}
		hasAcademy = true
		tm := s.Academy.Training()
		for _, p := range team {
			for _, o := range p.Offices {
				if p.HasLeaderCert(tm) {
					certified[o]++
				}
				if p.UpToDate() {
					trained[o]++
				}
			}
		}
	}

	ud := s.usageDetail(r)
	byName := ud.Enabled // per-person detail only when the company declared its legal basis (outcomes.go)
	starts := make([]string, weeks)
	for i := range starts {
		starts[i] = first.AddDate(0, 0, 7*i).Format("2006-01-02")
	}
	out := []adoptionDept{}
	for _, o := range m.Offices() {
		if (only != "" && o.ID != only) || (!v.Admin && !led[o.ID]) {
			continue
		}
		a := acc[o.ID]
		d := adoptionDept{ID: o.ID, Name: o.Name, General: o.General, Visibility: o.Visibility, People: len(o.Members),
			Weeks: make([]adoptionWeek, weeks), NotStarted: []personRef{}, TopAgents: []adoptionAgent{}}
		d.CountsOnly = o.Visibility == offices.Private && !m.IsMember(v.UserID, o.ID) && !m.IsDirectLead(v.UserID, o.ID)
		if hasAcademy {
			n, t := certified[o.ID], trained[o.ID]
			d.Certified, d.Trained = &n, &t
		}
		inRange := map[string]bool{}
		var sumH float64
		var nDec int
		for i := 0; i < weeks; i++ {
			d.Weeks[i] = adoptionWeek{Start: starts[i], ActivePeople: len(a.active[i]), Conversations: len(a.convs[i]), RequestsDone: a.done[i],
				ApprovalsDecided: a.decided[i], AvgDecisionHours: avgPtr(a.hours[i], a.decided[i])}
			for u := range a.active[i] {
				inRange[u] = true
			}
			d.Totals.Conversations += len(a.convs[i])
			d.Totals.RequestsDone += a.done[i]
			d.Totals.ApprovalsDecided += a.decided[i]
			sumH += a.hours[i]
			nDec += a.decided[i]
		}
		d.Totals.AvgDecisionHours = avgPtr(sumH, nDec)
		d.ActiveInRange = len(inRange)
		var pending []string
		for _, u := range o.Members {
			if !everActor[u] {
				pending = append(pending, u)
			}
		}
		d.NotStartedCount = len(pending)
		d.AgentsUsed = len(a.agents)
		if !d.CountsOnly {
			if !byName {
				pending = nil // usage is aggregated by default: the count stays, the names do not
			}
			if len(pending) > adoptionMaxNames {
				pending = pending[:adoptionMaxNames]
			}
			d.NotStarted = s.people(m, pending)
			for id, n := range a.agents {
				d.TopAgents = append(d.TopAgents, adoptionAgent{AgentID: id, Name: agentName[id], Uses: n})
			}
			sort.Slice(d.TopAgents, func(i, j int) bool {
				if d.TopAgents[i].Uses != d.TopAgents[j].Uses {
					return d.TopAgents[i].Uses > d.TopAgents[j].Uses
				}
				return d.TopAgents[i].AgentID < d.TopAgents[j].AgentID
			})
			if len(d.TopAgents) > adoptionTopAgents {
				d.TopAgents = d.TopAgents[:adoptionTopAgents]
			}
		}
		if ud.SmallGroup(len(o.Members)) {
			// too few people to be anonymous: no figure of use, not even the count of who has not started
			d.Suppressed, d.MinGroup = true, ud.EffectiveMinGroup()
			for i := range d.Weeks {
				d.Weeks[i] = adoptionWeek{Start: starts[i]}
			}
			d.Totals, d.ActiveInRange, d.NotStartedCount, d.AgentsUsed = adoptionTotals{}, 0, 0, 0
			d.NotStarted, d.TopAgents, d.Certified, d.Trained = []personRef{}, []adoptionAgent{}, nil, nil
		}
		out = append(out, d)
	}
	if byName {
		s.auditOutcome(ctx, domain.AuditLog{Actor: s.actor(r), Action: "usage_detail.viewed", Entity: "report", EntityID: "adoption",
			Details: map[string]any{"departments": len(out)}})
	}
	writeJSON(w, http.StatusOK, map[string]any{"weeks": starts, "departments": out, "person_detail": byName, "min_group": ud.EffectiveMinGroup()})
}
