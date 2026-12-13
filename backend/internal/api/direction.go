package api

import (
	"net/http"
	"sort"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/feedback"
	"aiworkforce/backend/internal/offices"
)

// GET /direction/departments: the panel of direction. One row per office (General included) so the owner and the
// admins see where to look first. Only owner and admin (a department lead gets 403). It carries counts and names,
// never the content of any work, so a private office is shown by its numbers and nothing else.
func (s *server) mountDirection(r chi.Router) {
	if s.Offices == nil {
		return
	}
	r.With(s.requireFunction(auth.FuncBusiness)).Get("/direction/departments", s.directionDepartments)
	r.Get("/direction/adoption", s.directionAdoption) // owner, admins and department leads (the handler decides who sees what)
}

type directionRow struct {
	ID              string      `json:"id"`
	Name            string      `json:"name"`
	General         bool        `json:"general"`
	Visibility      string      `json:"visibility"`
	Leads           []personRef `json:"leads"`
	People          int         `json:"people"`
	Agents          int         `json:"agents"`
	WorkInProgress  int         `json:"work_in_progress"`
	PendingApproval int         `json:"pending_approvals"`
	OldestPendingAt *time.Time  `json:"oldest_pending_at"`
	SpentMonthUSD   float64     `json:"spent_month_usd"`
	Certified       *int        `json:"certified"` // leaders and direction with an exam certificate; nil when the training centre is not there
	Trained         *int        `json:"trained"`   // people whose employee training is up to date; nil when the training centre is not there
	FolderPath      string      `json:"folder_path"`
	// The tree: the department above ("" = top level or General itself), its level under General, its readable path
	// and the totals of the whole branch (itself and everything under it; for General, the whole company).
	ParentID       string          `json:"parent_id"`
	Depth          int             `json:"depth"`
	Path           string          `json:"path"`
	Children       []string        `json:"children"`
	Branch         directionBranch `json:"branch"`
	NeedsAttention bool            `json:"needs_attention"`
	// Utility is the thumbs of the last 30 days (nil when feedback is not there); without votes useful_pct is null.
	Utility *feedback.Utility `json:"utility,omitempty"`
}

// directionBranch is the total of a department and everything under it. People are counted once (somebody who is in
// two offices of the branch is one person).
type directionBranch struct {
	Departments     int     `json:"departments"`
	People          int     `json:"people"`
	Agents          int     `json:"agents"`
	WorkInProgress  int     `json:"work_in_progress"`
	PendingApproval int     `json:"pending_approvals"`
	SpentMonthUSD   float64 `json:"spent_month_usd"`
}

// rollUp fills the totals of every branch from the numbers of each office.
func rollUp(m *offices.Model, rows map[string]*directionRow) {
	for id, row := range rows {
		ids := append([]string{id}, m.Descendants(id)...)
		people := map[string]bool{}
		b := directionBranch{Departments: len(ids)}
		for _, d := range ids {
			r, ok := rows[d]
			if !ok {
				continue
			}
			if o, ok := m.Office(d); ok {
				for _, u := range o.Members {
					people[u] = true
				}
			}
			b.Agents += r.Agents
			b.WorkInProgress += r.WorkInProgress
			b.PendingApproval += r.PendingApproval
			b.SpentMonthUSD += r.SpentMonthUSD
		}
		if id == offices.GeneralID { // General is its own office and the root of the others: its totals are its own plus theirs
			b.Departments = len(rows)
		}
		b.People = len(people)
		row.Branch = b
	}
}

func (s *server) directionDepartments(w http.ResponseWriter, r *http.Request) {
	ctx, org := r.Context(), s.org(r)
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	rows := map[string]*directionRow{}
	out := make([]*directionRow, 0, len(m.Offices()))
	for _, o := range m.Offices() {
		row := &directionRow{ID: o.ID, Name: o.Name, General: o.General, Visibility: o.Visibility,
			Leads: s.people(m, o.Leads), People: len(o.Members), FolderPath: s.officeFolderPath(ctx, o.ID),
			ParentID: o.ParentID, Depth: o.Depth, Path: o.Path, Children: m.Children(o.ID)}
		rows[o.ID] = row
		out = append(out, row)
	}
	officeOf := func(id string) *directionRow {
		if row, ok := rows[id]; ok {
			return row
		}
		return rows[offices.GeneralID]
	}
	agentOffice := map[string]string{}
	for _, a := range m.Agents() {
		o := m.Agent(a.ID).OfficeID
		agentOffice[a.ID] = o
		officeOf(o).Agents++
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
	reqs, err := s.Store.ListRequests(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	for _, q := range reqs {
		switch q.Status {
		case domain.RequestPlanning, domain.RequestRunning, domain.RequestAwaitingApproval:
			officeOf(q.OfficeID).WorkInProgress++
		}
	}
	aps, err := s.Store.ListApprovals(ctx, org, string(domain.ApprovalPending))
	if err != nil {
		s.fail(w, err)
		return
	}
	for _, ap := range aps {
		off := taskOffice[ap.TaskID]
		if _, ok := rows[off]; !ok || off == "" {
			off = agentOffice[ap.AgentID]
		}
		row := officeOf(off)
		row.PendingApproval++
		if row.OldestPendingAt == nil || ap.CreatedAt.Before(*row.OldestPendingAt) {
			at := ap.CreatedAt
			row.OldestPendingAt = &at
		}
	}
	usage, err := s.Store.ListUsage(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	since := application.PeriodStart(time.Now())
	for _, u := range usage {
		if u.TS.Before(since) {
			continue
		}
		o, ok := agentOffice[u.AgentID]
		if !ok {
			o = offices.GeneralID
		}
		officeOf(o).SpentMonthUSD += u.CostUSD
	}
	if s.Academy != nil {
		team, err := s.Academy.Team(ctx, org, func(user string) ([]string, bool) { return m.OfficesOf(user), true })
		if err != nil {
			s.fail(w, err)
			return
		}
		for _, row := range out {
			n, t := 0, 0
			row.Certified, row.Trained = &n, &t
		}
		tm := s.Academy.Training()
		for _, p := range team {
			for _, o := range p.Offices {
				if row, ok := rows[o]; ok {
					if p.HasLeaderCert(tm) {
						*row.Certified++
					}
					if p.UpToDate() {
						*row.Trained++
					}
				}
			}
		}
	}
	if s.Feedback != nil {
		by, err := s.feedbackByOffice(r)
		if err != nil {
			s.fail(w, err)
			return
		}
		for _, row := range out {
			u, ok := by[row.ID]
			if !ok {
				u = feedback.Aggregate(nil)
			}
			row.Utility = &u
		}
	}
	for _, row := range out {
		row.NeedsAttention = row.PendingApproval > 0
	}
	rollUp(m, rows)
	for _, row := range out {
		if row.Children == nil {
			row.Children = []string{}
		}
	}
	// the ones that need attention first (oldest waiting first), then the rest as the offices are ordered
	sort.SliceStable(out, func(i, j int) bool {
		a, b := out[i], out[j]
		if a.NeedsAttention != b.NeedsAttention {
			return a.NeedsAttention
		}
		if a.NeedsAttention && !a.OldestPendingAt.Equal(*b.OldestPendingAt) {
			return a.OldestPendingAt.Before(*b.OldestPendingAt)
		}
		return false
	})
	writeJSON(w, http.StatusOK, map[string]any{"departments": out})
}
