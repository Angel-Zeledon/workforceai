package deptops

import (
	"context"
	"regexp"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Month-end close as a tracked checklist (F4). The workflow month_close and the cycles calendar say WHAT is done; this is
// the object that says how far the close of one month is: tasks with an owner, a due business day (D+n of the month
// after the period), a state and the exceptions somebody had to accept. A task that needs review is not done until a
// second person approves it, and an exception is accepted by somebody other than the owner of the task: the preparer,
// the reviewer and the one who accepts are three people, as the segregation of duties asks.

// States of a task.
const (
	TaskPending    = "pending"
	TaskInProgress = "in_progress"
	TaskInReview   = "in_review"
	TaskDone       = "done"
	TaskException  = "exception"
)

// Periods.
const (
	PeriodOpen   = "open"
	PeriodClosed = "closed"
)

// CloseTemplate is the starting list of a close: the code is the id of its title in the screens (dops.close.t.<code>),
// DueBD is the business day of the following month it is due, Review marks the ones that need a second person.
type CloseTemplate struct {
	Code   string `json:"code"`
	DueBD  int    `json:"due_bd"`
	Review bool   `json:"review"`
}

// DefaultCloseTemplate is a generic close; the company edits it for its own calendar (tasks can be added and removed).
var DefaultCloseTemplate = []CloseTemplate{
	{"bank_recs", 2, false}, {"ap_cutoff", 2, false}, {"ar_cutoff", 2, false}, {"payroll_entries", 3, false},
	{"accruals", 3, true}, {"fixed_assets", 4, false}, {"intercompany", 4, false}, {"tax_provisions", 5, true},
	{"variance_review", 5, false}, {"controller_signoff", 6, true},
}

// ClosePeriod is the close of one month of one department.
type ClosePeriod struct {
	ID        string     `json:"id"`
	OfficeID  string     `json:"office_id"`
	Period    string     `json:"period"` // YYYY-MM
	Status    string     `json:"status"`
	TargetBD  int        `json:"target_bd"` // the business day by which the whole close should be done
	ClosedBy  string     `json:"closed_by,omitempty"`
	ClosedAt  *time.Time `json:"closed_at,omitempty"`
	CreatedBy string     `json:"created_by"`
	CreatedAt time.Time  `json:"created_at"`
}

// CloseTask is one step of a close.
type CloseTask struct {
	ID         string `json:"id"`
	PeriodID   string `json:"period_id"`
	OfficeID   string `json:"office_id"`
	Code       string `json:"code,omitempty"`  // a template task: the screen writes its title
	Title      string `json:"title,omitempty"` // a task the company added: its own words
	OwnerID    string `json:"owner_id,omitempty"`
	DueBD      int    `json:"due_bd"`
	Due        string `json:"due"` // the date of that business day
	Status     string `json:"status"`
	NeedReview bool   `json:"need_review"`
	PreparedBy string `json:"prepared_by,omitempty"`
	ReviewedBy string `json:"reviewed_by,omitempty"`
	DoneAt     string `json:"done_at,omitempty"`
	// Exception: the task will not be done on time, with the reason and the day it will be; AcceptedBy is who accepted it.
	ExceptionNote string `json:"exception_note,omitempty"`
	ExceptionDue  string `json:"exception_due,omitempty"`
	AcceptedBy    string `json:"accepted_by,omitempty"`
	Reminded      bool   `json:"reminded,omitempty"`
	Seq           int    `json:"seq"`
	// filled when reading
	Overdue  bool `json:"overdue,omitempty"`
	DaysLate int  `json:"days_late,omitempty"` // business days past the due day
}

// CloseView is a period with its tasks and its progress.
type CloseView struct {
	ClosePeriod
	Tasks        []CloseTask `json:"tasks"`
	Done         int         `json:"done"`
	Exceptions   int         `json:"exceptions"`
	Open         int         `json:"open"`
	Overdue      int         `json:"overdue"`
	ReadyToClose bool        `json:"ready_to_close"`
	DueDate      string      `json:"due_date"` // the target business day as a date
}

var periodRe = regexp.MustCompile(`^\d{4}-(0[1-9]|1[0-2])$`)

func periodEnd(p string) (time.Time, bool) {
	t, err := time.Parse("2006-01", p)
	if err != nil {
		return time.Time{}, false
	}
	return t.AddDate(0, 1, -1), true
}

// dueOf is the date of business day n of the month after the period.
func dueOf(period string, n int, hol map[string]bool) string {
	end, ok := periodEnd(period)
	if !ok {
		return ""
	}
	return fmtDay(NthBusinessDay(end.AddDate(0, 0, 1), n, hol))
}

func periodOf(r bizrec.Record) ClosePeriod {
	var p ClosePeriod
	_ = r.Decode(&p)
	p.ID, p.OfficeID, p.Status, p.CreatedBy, p.CreatedAt = r.ID, r.OfficeID, r.Status, r.CreatedBy, r.CreatedAt
	return p
}

func taskOf(r bizrec.Record) CloseTask {
	var t CloseTask
	_ = r.Decode(&t)
	t.ID, t.OfficeID, t.PeriodID, t.Status = r.ID, r.OfficeID, r.ParentID, r.Status
	return t
}

func (s *Service) putPeriod(ctx context.Context, org string, p ClosePeriod) error {
	return s.putRec(ctx, org, bizrec.Record{ID: p.ID, Kind: KindClosePeriod, OfficeID: p.OfficeID, Status: p.Status, ParentID: p.Period, CreatedBy: p.CreatedBy, CreatedAt: p.CreatedAt, UpdatedAt: s.Clock()}, p)
}

func (s *Service) putTask(ctx context.Context, org string, t CloseTask) error {
	return s.putRec(ctx, org, bizrec.Record{ID: t.ID, Kind: KindCloseTask, OfficeID: t.OfficeID, Status: t.Status, ParentID: t.PeriodID, CreatedBy: t.OwnerID, CreatedAt: s.Clock(), UpdatedAt: s.Clock()}, t)
}

// OpenInput starts the close of a month.
type OpenInput struct {
	OfficeID string            `json:"office_id"`
	Period   string            `json:"period"`
	TargetBD int               `json:"target_bd"` // 0 = 6, the business day by which half of the companies close
	Owners   map[string]string `json:"owners"`    // template code -> person
	Blank    bool              `json:"blank"`     // no template: the leader adds the tasks
}

// OpenPeriod starts the close of a month for a department, with the standard list unless Blank. Leaders only.
func (s *Service) OpenPeriod(ctx context.Context, org string, a bizrec.Actor, in OpenInput) (CloseView, error) {
	if _, err := s.leadOf(ctx, org, a, in.OfficeID); err != nil {
		return CloseView{}, err
	}
	if !periodRe.MatchString(in.Period) {
		return CloseView{}, invalid("period_invalid")
	}
	existing, err := s.Store.List(ctx, org, KindClosePeriod)
	if err != nil {
		return CloseView{}, err
	}
	for _, r := range existing {
		if p := periodOf(r); p.OfficeID == in.OfficeID && p.Period == in.Period {
			return CloseView{}, conflict("period_exists")
		}
	}
	if in.TargetBD <= 0 {
		in.TargetBD = 6
	}
	if in.TargetBD > 20 {
		return CloseView{}, invalid("target_invalid")
	}
	now := s.Clock()
	p := ClosePeriod{ID: bizrec.NewID(), OfficeID: in.OfficeID, Period: in.Period, Status: PeriodOpen, TargetBD: in.TargetBD, CreatedBy: a.ID, CreatedAt: now}
	if err := s.putPeriod(ctx, org, p); err != nil {
		return CloseView{}, err
	}
	hol := s.holidays(ctx, org)
	if !in.Blank {
		for i, tp := range DefaultCloseTemplate {
			t := CloseTask{ID: bizrec.NewID(), PeriodID: p.ID, OfficeID: p.OfficeID, Code: tp.Code, OwnerID: strings.TrimSpace(in.Owners[tp.Code]),
				DueBD: tp.DueBD, Due: dueOf(p.Period, tp.DueBD, hol), Status: TaskPending, NeedReview: tp.Review, Seq: i + 1}
			if err := s.putTask(ctx, org, t); err != nil {
				return CloseView{}, err
			}
		}
	}
	s.Log(ctx, org, a, "deptops.close.open", p.ID, map[string]any{"period": p.Period, "tasks": len(DefaultCloseTemplate)})
	return s.closeView(ctx, org, a, p.ID)
}

// TaskInput adds or changes a task.
type TaskInput struct {
	Title      string `json:"title"`
	OwnerID    string `json:"owner_id"`
	DueBD      int    `json:"due_bd"`
	NeedReview bool   `json:"need_review"`
}

// AddTask adds a task of the company's own to an open close. Leaders only.
func (s *Service) AddTask(ctx context.Context, org string, a bizrec.Actor, periodID string, in TaskInput) (CloseTask, error) {
	p, err := s.loadPeriod(ctx, org, a, periodID)
	if err != nil {
		return CloseTask{}, err
	}
	if _, err := s.leadOf(ctx, org, a, p.OfficeID); err != nil {
		return CloseTask{}, err
	}
	if p.Status != PeriodOpen {
		return CloseTask{}, conflict("period_closed")
	}
	title, err := s.Clean("title", in.Title, 160, true)
	if err != nil {
		return CloseTask{}, invalid("title_required")
	}
	if in.DueBD < 1 || in.DueBD > 30 {
		return CloseTask{}, invalid("due_invalid")
	}
	all, _ := s.tasksOf(ctx, org, p.ID)
	t := CloseTask{ID: bizrec.NewID(), PeriodID: p.ID, OfficeID: p.OfficeID, Title: title, OwnerID: strings.TrimSpace(in.OwnerID), DueBD: in.DueBD,
		Due: dueOf(p.Period, in.DueBD, s.holidays(ctx, org)), Status: TaskPending, NeedReview: in.NeedReview, Seq: len(all) + 1}
	if err := s.putTask(ctx, org, t); err != nil {
		return CloseTask{}, err
	}
	s.Log(ctx, org, a, "deptops.close.task_add", t.ID, map[string]any{"period": p.Period})
	return t, nil
}

func (s *Service) loadPeriod(ctx context.Context, org string, a bizrec.Actor, id string) (ClosePeriod, error) {
	r, _, err := s.Load(ctx, org, a, KindClosePeriod, id)
	if err != nil {
		return ClosePeriod{}, notFound("close_not_found")
	}
	return periodOf(r), nil
}

func (s *Service) tasksOf(ctx context.Context, org, periodID string) ([]CloseTask, error) {
	all, err := s.Store.List(ctx, org, KindCloseTask)
	if err != nil {
		return nil, err
	}
	out := []CloseTask{}
	for _, r := range all {
		if r.ParentID == periodID {
			out = append(out, taskOf(r))
		}
	}
	sortBy(out, func(x, y CloseTask) bool { return x.Seq < y.Seq })
	return out, nil
}

func (s *Service) loadTask(ctx context.Context, org string, a bizrec.Actor, id string) (CloseTask, ClosePeriod, error) {
	r, _, err := s.Load(ctx, org, a, KindCloseTask, id)
	if err != nil {
		return CloseTask{}, ClosePeriod{}, notFound("task_not_found")
	}
	t := taskOf(r)
	p, err := s.loadPeriod(ctx, org, a, t.PeriodID)
	return t, p, err
}

// closeView builds the view; the department's members read it.
func (s *Service) closeView(ctx context.Context, org string, a bizrec.Actor, id string) (CloseView, error) {
	p, err := s.loadPeriod(ctx, org, a, id)
	if err != nil {
		return CloseView{}, err
	}
	ts, err := s.tasksOf(ctx, org, id)
	if err != nil {
		return CloseView{}, err
	}
	hol := s.holidays(ctx, org)
	td := today(s.Core)
	v := CloseView{ClosePeriod: p, Tasks: ts, DueDate: dueOf(p.Period, p.TargetBD, hol)}
	for i := range v.Tasks {
		t := &v.Tasks[i]
		switch {
		case t.Status == TaskDone:
			v.Done++
		case t.Status == TaskException && t.AcceptedBy != "":
			v.Exceptions++
		default:
			v.Open++
		}
		if d, ok := parseDay(t.Due); ok && t.Status != TaskDone && p.Status == PeriodOpen {
			due := d
			if t.Status == TaskException && t.AcceptedBy != "" { // an accepted exception is late only after the day it promised
				if e, ok := parseDay(t.ExceptionDue); ok {
					due = e
				}
			}
			if td.After(due) {
				t.Overdue, t.DaysLate = true, BusinessDaysBetween(due, td, hol)
				v.Overdue++
			}
		}
	}
	v.ReadyToClose = p.Status == PeriodOpen && len(ts) > 0 && v.Open == 0
	return v, nil
}

// Period returns one close with its tasks.
func (s *Service) Period(ctx context.Context, org string, a bizrec.Actor, id string) (CloseView, error) {
	return s.closeView(ctx, org, a, id)
}

// Periods lists the closes of a department, newest period first.
func (s *Service) Periods(ctx context.Context, org string, a bizrec.Actor, office string) ([]CloseView, error) {
	if _, err := s.memberOf(ctx, org, a, office); err != nil {
		return nil, err
	}
	all, v, err := s.ListVisible(ctx, org, a, KindClosePeriod)
	if err != nil {
		return nil, err
	}
	_ = v
	ps := []ClosePeriod{}
	for _, r := range all {
		if p := periodOf(r); p.OfficeID == office {
			ps = append(ps, p)
		}
	}
	sortBy(ps, func(x, y ClosePeriod) bool { return x.Period > y.Period })
	out := []CloseView{}
	for _, p := range ps {
		cv, err := s.closeView(ctx, org, a, p.ID)
		if err != nil {
			return nil, err
		}
		out = append(out, cv)
	}
	return out, nil
}

// SetStatus moves a task. The owner (or a leader) works it; a task that needs review waits in review when it is
// «done» until a second person approves; an exception needs its reason and the day it will be done.
func (s *Service) SetStatus(ctx context.Context, org string, a bizrec.Actor, taskID, status, note, exceptionDue string) (CloseTask, error) {
	t, p, err := s.loadTask(ctx, org, a, taskID)
	if err != nil {
		return CloseTask{}, err
	}
	if p.Status != PeriodOpen {
		return CloseTask{}, conflict("period_closed")
	}
	v := s.View(ctx, org)
	if !(t.OwnerID != "" && t.OwnerID == a.ID) && !v.Lead(a, t.OfficeID) {
		return CloseTask{}, forbidden("owner_or_lead_only")
	}
	switch status {
	case TaskPending, TaskInProgress:
		t.Status, t.PreparedBy, t.ReviewedBy, t.DoneAt = status, "", "", ""
		t.ExceptionNote, t.ExceptionDue, t.AcceptedBy = "", "", ""
	case TaskDone:
		t.PreparedBy = a.ID
		t.ExceptionNote, t.ExceptionDue, t.AcceptedBy = "", "", ""
		if t.NeedReview {
			t.Status = TaskInReview
		} else {
			t.Status, t.DoneAt = TaskDone, fmtDay(today(s.Core))
		}
	case TaskException:
		n, err := s.Clean("note", note, 400, true)
		if err != nil {
			return CloseTask{}, invalid("exception_note_required")
		}
		d, ok := parseDay(exceptionDue)
		if !ok || d.Before(today(s.Core)) {
			return CloseTask{}, invalid("exception_due_invalid")
		}
		t.Status, t.ExceptionNote, t.ExceptionDue, t.AcceptedBy = TaskException, n, fmtDay(d), ""
	default:
		return CloseTask{}, invalid("status_invalid")
	}
	if err := s.putTask(ctx, org, t); err != nil {
		return CloseTask{}, err
	}
	s.Log(ctx, org, a, "deptops.close.task", t.ID, map[string]any{"status": t.Status})
	return t, nil
}

// Review approves (or sends back) a task that is waiting for review. The reviewer is somebody other than who prepared it.
func (s *Service) Review(ctx context.Context, org string, a bizrec.Actor, taskID string, approve bool) (CloseTask, error) {
	t, p, err := s.loadTask(ctx, org, a, taskID)
	if err != nil {
		return CloseTask{}, err
	}
	if p.Status != PeriodOpen {
		return CloseTask{}, conflict("period_closed")
	}
	if t.Status != TaskInReview {
		return CloseTask{}, conflict("not_in_review")
	}
	if a.ID == "" || a.ID == t.PreparedBy || (t.OwnerID != "" && a.ID == t.OwnerID) {
		return CloseTask{}, forbidden("reviewer_must_differ")
	}
	if !s.View(ctx, org).Lead(a, t.OfficeID) && !s.View(ctx, org).Member(a, t.OfficeID) {
		return CloseTask{}, forbidden("not_your_office")
	}
	if approve {
		t.Status, t.ReviewedBy, t.DoneAt = TaskDone, a.ID, fmtDay(today(s.Core))
	} else {
		t.Status, t.PreparedBy = TaskInProgress, ""
	}
	if err := s.putTask(ctx, org, t); err != nil {
		return CloseTask{}, err
	}
	s.Log(ctx, org, a, "deptops.close.review", t.ID, map[string]any{"approved": approve})
	return t, nil
}

// AcceptException accepts the exception of a task: a leader other than the owner of the task. Until then the exception
// still blocks the close.
func (s *Service) AcceptException(ctx context.Context, org string, a bizrec.Actor, taskID string) (CloseTask, error) {
	t, p, err := s.loadTask(ctx, org, a, taskID)
	if err != nil {
		return CloseTask{}, err
	}
	if p.Status != PeriodOpen {
		return CloseTask{}, conflict("period_closed")
	}
	if !s.View(ctx, org).Lead(a, t.OfficeID) {
		return CloseTask{}, forbidden("leaders_only")
	}
	if t.Status != TaskException {
		return CloseTask{}, conflict("not_an_exception")
	}
	if a.ID == t.OwnerID || a.ID == t.PreparedBy {
		return CloseTask{}, forbidden("reviewer_must_differ")
	}
	t.AcceptedBy = a.ID
	if err := s.putTask(ctx, org, t); err != nil {
		return CloseTask{}, err
	}
	s.Log(ctx, org, a, "deptops.close.exception_accept", t.ID, nil)
	return t, nil
}

// Assign changes the owner of a task. Leaders only.
func (s *Service) Assign(ctx context.Context, org string, a bizrec.Actor, taskID, owner string) (CloseTask, error) {
	t, p, err := s.loadTask(ctx, org, a, taskID)
	if err != nil {
		return CloseTask{}, err
	}
	if _, err := s.leadOf(ctx, org, a, t.OfficeID); err != nil {
		return CloseTask{}, err
	}
	if p.Status != PeriodOpen {
		return CloseTask{}, conflict("period_closed")
	}
	t.OwnerID = strings.TrimSpace(owner)
	t.Reminded = false
	if err := s.putTask(ctx, org, t); err != nil {
		return CloseTask{}, err
	}
	s.Log(ctx, org, a, "deptops.close.assign", t.ID, nil)
	return t, nil
}

// ClosePeriodNow closes the month: every task is done or has an accepted exception. A leader other than the owners of
// the open exceptions closes it; the close is a statement a person signs.
func (s *Service) ClosePeriodNow(ctx context.Context, org string, a bizrec.Actor, id string) (CloseView, error) {
	cv, err := s.closeView(ctx, org, a, id)
	if err != nil {
		return CloseView{}, err
	}
	if _, err := s.leadOf(ctx, org, a, cv.OfficeID); err != nil {
		return CloseView{}, err
	}
	if cv.Status != PeriodOpen {
		return CloseView{}, conflict("period_closed")
	}
	if len(cv.Tasks) == 0 {
		return CloseView{}, conflict("close_no_tasks")
	}
	if cv.Open > 0 {
		return CloseView{}, conflict("close_open_tasks", "open", itoa(cv.Open))
	}
	p := cv.ClosePeriod
	now := s.Clock()
	p.Status, p.ClosedBy, p.ClosedAt = PeriodClosed, a.ID, &now
	if err := s.putPeriod(ctx, org, p); err != nil {
		return CloseView{}, err
	}
	s.Log(ctx, org, a, "deptops.close.closed", p.ID, map[string]any{"period": p.Period, "exceptions": cv.Exceptions})
	return s.closeView(ctx, org, a, id)
}

func itoa(n int) string {
	if n == 0 {
		return "0"
	}
	neg := n < 0
	if neg {
		n = -n
	}
	b := []byte{}
	for n > 0 {
		b = append([]byte{byte('0' + n%10)}, b...)
		n /= 10
	}
	if neg {
		b = append([]byte{'-'}, b...)
	}
	return string(b)
}

// ScanClose tells the owner of each overdue task once (and the leaders of the department are covered by the screen).
// It returns how many reminders went out. Closed periods are not scanned.
func (s *Service) ScanClose(ctx context.Context, org string) (int, error) {
	pers, err := s.Store.List(ctx, org, KindClosePeriod)
	if err != nil {
		return 0, err
	}
	td := today(s.Core)
	sent := 0
	for _, pr := range pers {
		p := periodOf(pr)
		if p.Status != PeriodOpen {
			continue
		}
		ts, _ := s.tasksOf(ctx, org, p.ID)
		for _, t := range ts {
			d, ok := parseDay(t.Due)
			if !ok || t.Status == TaskDone || t.Reminded || !td.After(d) || (t.Status == TaskException && t.AcceptedBy != "") {
				continue
			}
			// the owner is told; a task nobody owns is the leaders' (never left unannounced)
			to := uniq([]string{t.OwnerID})
			if len(to) == 0 && s.Leads != nil {
				to = uniq(s.Leads(ctx, org, t.OfficeID))
			}
			if len(to) == 0 || s.Notify == nil {
				continue // nobody to tell yet: it stays pending and the screen still shows it overdue
			}
			t.Reminded = true
			if err := s.putTask(ctx, org, t); err != nil {
				return sent, err
			}
			s.notify(ctx, org, Notice{To: to, Title: "close_task_overdue", Body: t.Code + "|" + p.Period, URL: "/departamento/" + t.OfficeID + "?tab=work"})
			sent++
		}
	}
	return sent, nil
}
