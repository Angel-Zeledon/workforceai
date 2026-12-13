// Package pilots is the bounded PILOT a corporation runs before it buys (audit dinero-compra-y-precios #6 and
// adopcion-y-despliegue #3): one or two departments, named people, a sponsor, success criteria written before it starts, a
// start date, a decision date and an AI fund. Self-serve «try it» attracts the curious; the committee that decides the purchase
// asks for evidence on a real flow of a department, and this is what gives it:
//
//   - the criteria are measured with the data the platform already has (results of the work: how many cases, how much needed
//     no person, how long it took, how many went wrong; use and spend of the named people) and compared with the month before
//     the pilot started; a criterion that a person has to judge (satisfaction, quality by sampling) is entered by hand;
//   - the sponsor and the direction see how far each criterion is, how much of the fund is spent and how many days are left;
//   - before the decision date everyone who decides is reminded (14, 7, 3 and 1 day before, the day itself, and every day
//     while it is overdue);
//   - at the decision the pilot is extended (new date, at most twice), converted to the contract (finance's) or ended; the
//     report of that moment is frozen so the committee can download it;
//   - while a pilot lasts, only the named people (and the owner and administrators, who run the company) can use the
//     platform: nobody else ever had access. When it ends without conversion that stays so, and the data is handled as the
//     contract says (delete, export and delete, or keep for the agreed days): that is a record for Compliance to execute, the
//     pilot never deletes data by itself.
package pilots

import (
	"fmt"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Statuses of a pilot.
const (
	StatusOpen      = "open"      // running (or planned: see Phase)
	StatusConverted = "converted" // became the contract
	StatusEnded     = "ended"
)

// Phases: what the screen shows (derived from the status and the dates).
const (
	PhasePlanned   = "planned" // the start date has not come
	PhaseRunning   = "running" // between the dates
	PhaseOverdue   = "overdue" // the decision date passed and nobody decided
	PhaseConverted = "converted"
	PhaseEnded     = "ended"
)

// Metrics of a criterion.
const (
	MetricCases      = "cases"              // finished requests (volume)                      >=
	MetricUnattended = "unattended_pct"     // % delivered with nobody editing or redoing it   >=
	MetricExceptions = "exception_pct"      // % failed, rejected or failed review             <=
	MetricRework     = "rework_pct"         // % sent back                                      <=
	MetricCycle      = "cycle_median_hours" // median hours from request to delivery           <=
	MetricOnTime     = "on_time_pct"        // % delivered on time                              >=
	MetricActive     = "active_people"      // named people who used it                         >=
	MetricSpend      = "spend_usd"          // AI spent in the departments of the pilot        <=
	MetricManual     = "manual"             // entered by a person (Direction says >= or <=)
)

// MetricKinds in the order of the screen.
var MetricKinds = []string{MetricCases, MetricUnattended, MetricExceptions, MetricRework, MetricCycle, MetricOnTime, MetricActive, MetricSpend, MetricManual}

// Directions of a target.
const (
	AtLeast = "gte"
	AtMost  = "lte"
)

// DirectionOf is the direction of a metric (for a manual one, the criterion says).
func DirectionOf(metric string) string {
	switch metric {
	case MetricExceptions, MetricRework, MetricCycle, MetricSpend:
		return AtMost
	}
	return AtLeast
}

// Data handling when a pilot ends (what the contract says).
const (
	DataDelete       = "delete"
	DataExportDelete = "export_then_delete"
	DataKeep         = "keep_per_contract"
)

// DataHandlings in the order of the screen.
var DataHandlings = []string{DataDelete, DataExportDelete, DataKeep}

// Decisions.
const (
	DecideExtend  = "extend"
	DecideConvert = "convert"
	DecideEnd     = "end"
)

// Limits.
const (
	NameMax          = 80
	NoteMax          = 400
	MaxOffices       = 10
	MaxParticipants  = 500
	MaxCriteria      = 8
	MinPilotDays     = 7
	MaxPilotDays     = 120 // the first decision date
	MaxTotalDays     = 180 // with the extensions
	MaxExtensions    = 2
	MaxStartAheadDay = 90
	MaxBudgetUSD     = 1_000_000
	BaselineDays     = 30
	DefaultKeepDays  = 30
	MaxKeepDays      = 365
)

// Errors (wrapping domain's, so the API picks the status).
var (
	ErrInvalid   = domain.ErrInvalid
	ErrNotFound  = domain.ErrNotFound
	ErrForbidden = domain.ErrForbidden
	ErrConflict  = domain.ErrConflict
)

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", ErrInvalid, fmt.Sprintf(format, a...))
}

var errNotOpen = fmt.Errorf("%w: the pilot was already decided", ErrConflict)

// ErrNotOpen is returned when a decided pilot is changed.
var ErrNotOpen = errNotOpen

// Person is a named participant.
type Person struct {
	UserID string `json:"user_id"`
	Name   string `json:"name"`
}

// Criterion is one success criterion written before the pilot starts.
type Criterion struct {
	ID        string  `json:"id"`
	Name      string  `json:"name"`
	Metric    string  `json:"metric"`
	Direction string  `json:"direction"` // gte | lte
	Target    float64 `json:"target"`
	// Manual measures: the last value a person entered.
	ManualValue *float64   `json:"manual_value,omitempty"`
	ManualNote  string     `json:"manual_note,omitempty"`
	ManualBy    string     `json:"manual_by,omitempty"`
	ManualAt    *time.Time `json:"manual_at,omitempty"`
}

// Decision is what the committee decided.
type Decision struct {
	Outcome string    `json:"outcome"` // extend | convert | end
	By      string    `json:"by"`
	At      time.Time `json:"at"`
	Note    string    `json:"note"`
	// Report is the dashboard frozen at that moment (convert and end).
	Report *Dashboard `json:"report,omitempty"`
	// Data is what the contract says about the data, done at the moment of ending the pilot (end only).
	Data *DataResult `json:"data,omitempty"`
}

// EndPlan is what ending the pilot would do with the data (the preview) and, after it, what was done.
type EndPlan struct {
	Handling string `json:"handling"` // delete | export_then_delete | keep_per_contract
	KeepDays int    `json:"keep_days"`
	// Export: the customer's administrators can download the export package (GET /org/export) until the deletion.
	Export bool `json:"export"`
	// DeleteAt is when the organization's data is erased by the purge janitor, never before the cancellation window.
	DeleteAt time.Time `json:"delete_at"`
	// Held: a legal hold is open, so nothing is scheduled and nothing is erased until Compliance closes it.
	Held bool `json:"held"`
	// AlreadyPending: a deletion was already scheduled (by the owner); it is left as it is.
	AlreadyPending bool `json:"already_pending"`
	// Available: the platform can schedule deletions (false in the demo without a database).
	Available bool `json:"available"`
	// Deletes: the contract's data handling deletes data (needs the owner, the typed name and a company with no other use).
	Deletes bool `json:"deletes"`
	// Blockers: why the deletion would be refused (see the Block constants); empty when it may go ahead.
	Blockers []string `json:"blockers"`
}

// DataResult is the outcome recorded with the decision.
type DataResult struct {
	EndPlan
	Scheduled bool   `json:"scheduled"`
	Error     string `json:"error,omitempty"`
}

// Pilot is a bounded pilot.
type Pilot struct {
	ID             string      `json:"id"`
	Name           string      `json:"name"`
	SponsorID      string      `json:"sponsor_id"`
	SponsorName    string      `json:"sponsor_name"`
	Status         string      `json:"status"`
	StartDate      string      `json:"start_date"`    // YYYY-MM-DD (UTC)
	DecisionDate   string      `json:"decision_date"` // YYYY-MM-DD (UTC)
	BudgetUSD      float64     `json:"budget_usd"`
	Offices        []string    `json:"offices"`
	Participants   []Person    `json:"participants"`
	Criteria       []Criterion `json:"criteria"`
	RestrictAccess bool        `json:"restrict_access"`
	DataHandling   string      `json:"data_handling"`
	KeepDays       int         `json:"keep_days"` // for keep_per_contract and the export window
	Note           string      `json:"note"`
	Extensions     int         `json:"extensions"`
	Decisions      []Decision  `json:"decisions"`
	CreatedBy      string      `json:"created_by"`
	CreatedAt      time.Time   `json:"created_at"`
	UpdatedAt      time.Time   `json:"updated_at"`
	ClosedAt       *time.Time  `json:"closed_at,omitempty"`
}

// Open reports whether the pilot still waits for a decision to close it.
func (p Pilot) Open() bool { return p.Status == StatusOpen }

// Phase of the pilot at a moment.
func (p Pilot) Phase(now time.Time) string {
	switch p.Status {
	case StatusConverted:
		return PhaseConverted
	case StatusEnded:
		return PhaseEnded
	}
	today := dayOf(now)
	switch {
	case today < p.StartDate:
		return PhasePlanned
	case today > p.DecisionDate:
		return PhaseOverdue
	}
	return PhaseRunning
}

// Named reports whether the person is the sponsor or a participant.
func (p Pilot) Named(user string) bool {
	if user == "" {
		return false
	}
	if p.SponsorID == user {
		return true
	}
	for _, x := range p.Participants {
		if x.UserID == user {
			return true
		}
	}
	return false
}

// DaysLeft until the decision date (negative when overdue).
func (p Pilot) DaysLeft(now time.Time) int {
	d, err := time.Parse(dateLayout, p.DecisionDate)
	if err != nil {
		return 0
	}
	t, _ := time.Parse(dateLayout, dayOf(now))
	return int(d.Sub(t).Hours() / 24)
}

const dateLayout = "2006-01-02"

func dayOf(t time.Time) string { return t.UTC().Format(dateLayout) }

// Progress of one criterion.
type Progress struct {
	Criterion
	Value    *float64 `json:"value"`    // nil: no data yet
	Baseline *float64 `json:"baseline"` // the same measure the month before the start
	Status   string   `json:"status"`   // met | not_met | no_data
	// Few: the sample is too small to judge (fewer than outcomes.MinCases finished requests).
	Few bool `json:"few"`
}

// Statuses of a criterion.
const (
	CriterionMet    = "met"
	CriterionNotMet = "not_met"
	CriterionNoData = "no_data"
)

// Dashboard is the pilot as the sponsor and the direction see it.
type Dashboard struct {
	Pilot      Pilot      `json:"pilot"`
	At         time.Time  `json:"at"`
	Phase      string     `json:"phase"`
	DaysLeft   int        `json:"days_left"`
	DaysTotal  int        `json:"days_total"`
	DaysGone   int        `json:"days_gone"`
	Criteria   []Progress `json:"criteria"`
	Met        int        `json:"met"`
	SpendUSD   float64    `json:"spend_usd"`
	SpendPct   *float64   `json:"spend_pct"` // of the budget (nil without a budget)
	Active     int        `json:"active_people"`
	NamedTotal int        `json:"named_total"`
	Cases      int        `json:"cases"`
	// Recommendation is advice, never a decision: all_met | some_met | none_met | not_enough_data.
	Recommendation string   `json:"recommendation"`
	Reminders      []string `json:"reminders"`
}

// Reminder tiers.
const (
	Tier14 = "t-14"
	Tier7  = "t-7"
	Tier3  = "t-3"
	Tier1  = "t-1"
	Tier0  = "t-0"
)

// TierOf is the reminder due for a pilot with that many days left ("" when none): the nearest threshold already crossed.
// Overdue pilots get a tier per day ("over-YYYY-MM-DD").
func TierOf(daysLeft int, now time.Time) string {
	switch {
	case daysLeft < 0:
		return "over-" + dayOf(now)
	case daysLeft == 0:
		return Tier0
	case daysLeft <= 1:
		return Tier1
	case daysLeft <= 3:
		return Tier3
	case daysLeft <= 7:
		return Tier7
	case daysLeft <= 14:
		return Tier14
	}
	return ""
}
