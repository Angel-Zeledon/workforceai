// Package directionops is the work of Dirección and the PMO (docs/auditoria-negocio/departamentos/marketing-y-direccion.md
// C6, C7, C9, C10, C15): the agreements of the meetings followed from one meeting to the next, the OKR fed by real
// data, the weekly status and the portfolio of projects, the sealed pack of the board, and the budget capture with
// its consolidation.
//
// Like the rest of the product it prepares and checks; a person decides. Nothing here sends a message or creates a
// task by itself: it lists what is pending, who owes it and what changed.
package directionops

import (
	"context"
	"sort"
	"strings"
	"time"
	"unicode"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/meetings"
)

// Agreement states.
const (
	AgOpen    = "open"
	AgDone    = "done"
	AgDropped = "dropped"
)

// Agreement is an action item of a meeting that is followed until it is done.
type Agreement struct {
	ID           string     `json:"id"`
	OfficeID     string     `json:"office_id,omitempty"`
	SeriesKey    string     `json:"series_key"`
	MeetingID    string     `json:"meeting_id,omitempty"`
	MeetingTitle string     `json:"meeting_title,omitempty"`
	MeetingDate  string     `json:"meeting_date,omitempty"` // YYYY-MM-DD
	Text         string     `json:"text"`
	Owner        string     `json:"owner,omitempty"`
	OwnerID      string     `json:"owner_id,omitempty"`
	Due          string     `json:"due,omitempty"`      // YYYY-MM-DD
	DueNote      string     `json:"due_note,omitempty"` // how it was said («para el viernes»), kept when it was resolved
	Status       string     `json:"status"`
	NeedsOwner   bool       `json:"needs_owner"`
	CarriedFrom  string     `json:"carried_from,omitempty"` // the agreement of an earlier meeting this one repeats
	DoneAt       *time.Time `json:"done_at,omitempty"`
	DoneBy       string     `json:"done_by,omitempty"`
	CreatedBy    string     `json:"created_by"`
	CreatedAt    time.Time  `json:"created_at"`
	UpdatedAt    time.Time  `json:"updated_at"`
	Overdue      bool       `json:"overdue,omitempty"` // filled when listing
}

// Service holds the rules of the agreements, the OKR, the status reports, the board packs and the budget.
type Service struct {
	bizrec.Core
	// Sources reads the data behind a key result as the person asks (OKR). nil = only manual key results.
	Sources SourceReader
}

// New builds the service.
func New(core bizrec.Core, src SourceReader) *Service { return &Service{Core: core, Sources: src} }

func agOf(r bizrec.Record) Agreement {
	var a Agreement
	_ = r.Decode(&a)
	a.ID, a.OfficeID, a.Status, a.CreatedBy, a.CreatedAt, a.UpdatedAt = r.ID, r.OfficeID, r.Status, r.CreatedBy, r.CreatedAt, r.UpdatedAt
	return a
}

func (s *Service) putAg(ctx context.Context, org string, a Agreement) error {
	r := bizrec.Record{ID: a.ID, Kind: bizrec.KindAgreement, OfficeID: a.OfficeID, Status: a.Status, ParentID: a.SeriesKey, CreatedBy: a.CreatedBy, CreatedAt: a.CreatedAt, UpdatedAt: a.UpdatedAt}
	if err := r.Encode(a); err != nil {
		return err
	}
	return s.Store.Put(ctx, org, r)
}

// SeriesKey turns the title of a meeting into the key of its series: «Comité semanal 12/12» and «comité semanal
// 19/12» are the same series. A recurring meeting that changes its title needs an explicit key.
func SeriesKey(title string) string {
	var words []string
	for _, w := range strings.FieldsFunc(bizrec.Fold(title), func(r rune) bool { return !unicode.IsLetter(r) }) {
		if len(w) > 1 {
			words = append(words, w)
		}
	}
	return strings.Join(words, "-")
}

// CaptureInput brings the action items of the minutes of one meeting.
type CaptureInput struct {
	OfficeID     string                `json:"office_id"`
	MeetingID    string                `json:"meeting_id"`
	MeetingTitle string                `json:"meeting_title"`
	MeetingDate  string                `json:"meeting_date"`
	SeriesKey    string                `json:"series_key"`
	Items        []meetings.ActionItem `json:"items"`
}

// CaptureResult is what was followed and what is still owed from the previous meeting.
type CaptureResult struct {
	Created []Agreement `json:"created"`
	// Pending are the open agreements of the earlier meetings of the same series: «pendientes de la junta anterior».
	Pending []Agreement `json:"pending"`
	// NoOwner are the new agreements nobody owns yet: the person assigns them before anything becomes a task.
	NoOwner  []Agreement `json:"no_owner"`
	Repeated int         `json:"repeated"` // items that were already followed from an earlier meeting (carried, not duplicated)
}

const maxAgreements = 200

// Capture follows the agreements of a meeting. An item already open in the series (same words) is not duplicated: it
// stays the agreement of the earlier meeting and is reported as carried.
func (s *Service) Capture(ctx context.Context, org string, a bizrec.Actor, in CaptureInput) (CaptureResult, error) {
	v := s.View(ctx, org)
	if !v.Member(a, in.OfficeID) {
		return CaptureResult{}, bizrec.Forbidden("you follow the agreements of your own office")
	}
	if len(in.Items) > maxAgreements {
		return CaptureResult{}, bizrec.Invalid("too many agreements at once")
	}
	key := in.SeriesKey
	if key == "" {
		key = SeriesKey(in.MeetingTitle)
	}
	if key == "" {
		return CaptureResult{}, bizrec.Invalid("the meeting needs a title to be followed")
	}
	all, err := s.Store.List(ctx, org, bizrec.KindAgreement)
	if err != nil {
		return CaptureResult{}, err
	}
	thisMeeting := meetingKey(in.MeetingID, in.MeetingDate)
	var open []Agreement
	have := map[string]bool{}
	for _, r := range all {
		if r.ParentID != key || r.OfficeID != in.OfficeID || !v.CanRead(a, r) {
			continue
		}
		ag := agOf(r)
		if meetingKey(ag.MeetingID, ag.MeetingDate) == thisMeeting {
			have[bizrec.Fold(ag.Text)] = true // this meeting was already captured: idempotent
		}
		if ag.Status == AgOpen {
			open = append(open, ag)
		}
	}
	res := CaptureResult{Created: []Agreement{}, Pending: []Agreement{}, NoOwner: []Agreement{}}
	now := s.Clock()
	for _, it := range in.Items {
		text, err := s.Clean("agreement", it.Text, 400, false)
		if err != nil {
			return CaptureResult{}, err
		}
		if text == "" || have[bizrec.Fold(text)] {
			continue
		}
		carried := ""
		for _, o := range open {
			if meetingKey(o.MeetingID, o.MeetingDate) != thisMeeting && bizrec.Fold(o.Text) == bizrec.Fold(text) {
				carried = o.ID
				break
			}
		}
		if carried != "" {
			res.Repeated++
			continue
		}
		due, note := it.Due, ""
		if due == "" {
			if d, ok := meetings.ResolveRelativeDue(text, refDate(in.MeetingDate, now)); ok {
				due, note = d, "dicho como «"+shortPhrase(text)+"»"
			}
		}
		ag := Agreement{ID: bizrec.NewID(), OfficeID: in.OfficeID, SeriesKey: key, MeetingID: in.MeetingID, MeetingTitle: in.MeetingTitle, MeetingDate: in.MeetingDate,
			Text: text, Owner: strings.TrimSpace(it.Owner), OwnerID: it.OwnerID, Due: due, DueNote: note, Status: AgOpen, NeedsOwner: strings.TrimSpace(it.Owner) == "" && it.OwnerID == "",
			CreatedBy: a.ID, CreatedAt: now, UpdatedAt: now}
		if err := s.putAg(ctx, org, ag); err != nil {
			return CaptureResult{}, err
		}
		res.Created = append(res.Created, ag)
		if ag.NeedsOwner {
			res.NoOwner = append(res.NoOwner, ag)
		}
	}
	for _, o := range open {
		if meetingKey(o.MeetingID, o.MeetingDate) != thisMeeting {
			o.Overdue = overdue(o, now)
			res.Pending = append(res.Pending, o)
		}
	}
	sortAg(res.Pending)
	s.Log(ctx, org, a, "agreements.captured", key, map[string]any{"created": len(res.Created), "pending": len(res.Pending), "no_owner": len(res.NoOwner)})
	return res, nil
}

// meetingKey tells two meetings apart: by id when the calendar gave one, else by the date they were held on (a series
// has one meeting per day).
func meetingKey(id, date string) string {
	if id != "" {
		return "id:" + id
	}
	return "date:" + date
}

func refDate(d string, now time.Time) time.Time {
	if t, err := time.Parse("2006-01-02", d); err == nil {
		return t
	}
	return now
}

func shortPhrase(s string) string {
	r := []rune(s)
	if len(r) > 60 {
		return string(r[:60])
	}
	return s
}

func overdue(a Agreement, now time.Time) bool {
	return a.Status == AgOpen && a.Due != "" && a.Due < now.Format("2006-01-02")
}

func sortAg(l []Agreement) {
	sort.SliceStable(l, func(i, j int) bool {
		if l[i].Overdue != l[j].Overdue {
			return l[i].Overdue
		}
		if l[i].Due != l[j].Due {
			return l[i].Due != "" && (l[j].Due == "" || l[i].Due < l[j].Due)
		}
		return l[i].CreatedAt.Before(l[j].CreatedAt)
	})
}

// Pending lists the open agreements of a series («pendientes de la junta anterior»), overdue first.
func (s *Service) Pending(ctx context.Context, org string, a bizrec.Actor, office, series string) ([]Agreement, error) {
	rs, _, err := s.ListVisible(ctx, org, a, bizrec.KindAgreement)
	if err != nil {
		return nil, err
	}
	now := s.Clock()
	out := []Agreement{}
	for _, r := range rs {
		ag := agOf(r)
		if ag.Status != AgOpen || office != "" && r.OfficeID != office || series != "" && ag.SeriesKey != series {
			continue
		}
		ag.Overdue = overdue(ag, now)
		out = append(out, ag)
	}
	sortAg(out)
	return out, nil
}

// AgreementPatch changes an agreement; nil fields stay.
type AgreementPatch struct {
	Owner   *string `json:"owner"`
	OwnerID *string `json:"owner_id"`
	Due     *string `json:"due"`
	Status  *string `json:"status"`
}

// UpdateAgreement assigns an owner or a date, closes the agreement or drops it. Closing: the owner or a member.
func (s *Service) UpdateAgreement(ctx context.Context, org string, a bizrec.Actor, id string, p AgreementPatch) (Agreement, error) {
	r, v, err := s.Load(ctx, org, a, bizrec.KindAgreement, id)
	if err != nil {
		return Agreement{}, err
	}
	if !v.Member(a, r.OfficeID) {
		return Agreement{}, bizrec.Forbidden("you cannot change this agreement")
	}
	ag := agOf(r)
	now := s.Clock()
	if p.Owner != nil {
		o, err := s.Clean("owner", *p.Owner, 80, false)
		if err != nil {
			return Agreement{}, err
		}
		ag.Owner = o
		ag.NeedsOwner = o == "" && ag.OwnerID == ""
	}
	if p.OwnerID != nil {
		ag.OwnerID = strings.TrimSpace(*p.OwnerID)
		ag.NeedsOwner = ag.Owner == "" && ag.OwnerID == ""
	}
	if p.Due != nil {
		if *p.Due != "" {
			if _, err := time.Parse("2006-01-02", *p.Due); err != nil {
				return Agreement{}, bizrec.Invalid("dates are YYYY-MM-DD")
			}
		}
		ag.Due = *p.Due
	}
	if p.Status != nil {
		switch *p.Status {
		case AgOpen:
			ag.Status, ag.DoneAt, ag.DoneBy = AgOpen, nil, ""
		case AgDone, AgDropped:
			ag.Status, ag.DoneAt, ag.DoneBy = *p.Status, &now, a.ID
		default:
			return Agreement{}, bizrec.Invalid("status is open, done or dropped")
		}
	}
	ag.UpdatedAt = now
	if err := s.putAg(ctx, org, ag); err != nil {
		return Agreement{}, err
	}
	s.Log(ctx, org, a, "agreement.updated", id, map[string]any{"status": ag.Status})
	ag.Overdue = overdue(ag, now)
	return ag, nil
}

// Reminder is what one person owes: the agreements to remind them of.
type Reminder struct {
	Owner   string      `json:"owner"`
	OwnerID string      `json:"owner_id,omitempty"`
	Overdue []Agreement `json:"overdue"`
	DueSoon []Agreement `json:"due_soon"`
}

// Reminders groups the open agreements that are overdue or due within `days` days by owner. An agreement without
// owner is reported under an empty owner: somebody has to assign it. Nothing is sent from here.
func (s *Service) Reminders(ctx context.Context, org string, a bizrec.Actor, days int) ([]Reminder, error) {
	pend, err := s.Pending(ctx, org, a, "", "")
	if err != nil {
		return nil, err
	}
	return s.group(pend, days), nil
}

// DueForJob is Reminders for the scheduled sender: it reads every department's open agreements of the organization
// (the job acts for the company and shows nothing to anybody; each owner is only told about their own).
func (s *Service) DueForJob(ctx context.Context, org string, days int) ([]Reminder, error) {
	rs, err := s.Store.List(ctx, org, bizrec.KindAgreement)
	if err != nil {
		return nil, err
	}
	now := s.Clock()
	var pend []Agreement
	for _, r := range rs {
		ag := agOf(r)
		if ag.Status != AgOpen {
			continue
		}
		ag.Overdue = overdue(ag, now)
		pend = append(pend, ag)
	}
	return s.group(pend, days), nil
}

func (s *Service) group(pend []Agreement, days int) []Reminder {
	if days < 0 || days > 60 {
		days = 3
	}
	now := s.Clock()
	limit := now.AddDate(0, 0, days).Format("2006-01-02")
	by := map[string]*Reminder{}
	var keys []string
	for _, ag := range pend {
		if ag.Due == "" || ag.Due > limit {
			continue
		}
		k := ag.OwnerID + "|" + bizrec.Fold(ag.Owner)
		rm, ok := by[k]
		if !ok {
			rm = &Reminder{Owner: ag.Owner, OwnerID: ag.OwnerID, Overdue: []Agreement{}, DueSoon: []Agreement{}}
			by[k] = rm
			keys = append(keys, k)
		}
		if ag.Overdue {
			rm.Overdue = append(rm.Overdue, ag)
		} else {
			rm.DueSoon = append(rm.DueSoon, ag)
		}
	}
	sort.Strings(keys)
	out := make([]Reminder, 0, len(keys))
	for _, k := range keys {
		out = append(out, *by[k])
	}
	return out
}
