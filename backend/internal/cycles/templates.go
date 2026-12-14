package cycles

import (
	"embed"
	"encoding/json"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"
)

//go:embed templates/*.json
var tplFiles embed.FS

// TemplateSchema is the schema of templates/*.json.
const TemplateSchema = "aiw.cycle_template/1"

// Professions that have a cycle template: the keys of internal/roles/professions.go.
const (
	ProfFinance   = "accounting"
	ProfHR        = "hr"
	ProfLegal     = "legal"
	ProfSupport   = "support"
	ProfDirection = "direction"
	// Treasury, compliance/risk/internal audit and quality/EHS (professions of internal/roles/professions.go).
	ProfTreasury        = "treasury"
	ProfComplianceAudit = "compliance_audit"
	ProfQualityEHS      = "quality_ehs"
	// Compras, Ventas, Operaciones, Marketing y TI: the keys of internal/roles/professions.go. A department kind whose
	// cycle is still missing (treasury, compliance, quality/EHS) adds its file in templates/ and its words in
	// professionWords (service.go): nothing else has to change.
	ProfProcurement = "procurement"
	ProfSales       = "sales"
	ProfOperations  = "operations"
	ProfMarketing   = "marketing"
	ProfIT          = "it_support"
)

// Audiences of a task: who gets it as a suggestion in the chat.
const (
	AudienceAll    = "all"    // anyone of the department
	AudienceLeader = "leader" // the leader (it is a review, a report, a decision)
)

// EventText is the title and the note of an event in one language.
type EventText struct {
	Title string `json:"title"`
	Note  string `json:"note"`
}

// TaskText is what the agent is asked and what the chat suggests, in one language. The text may use {{mes_anterior}},
// {{mes}} and {{trimestre}}; they are filled with the moment of the cycle when it is shown.
type TaskText struct {
	Text       string `json:"text"`
	Suggestion string `json:"suggestion"`
}

// TaskDef is the work an agent can do at an event: the task fires OffsetBDays business days after the event's own date
// (negative = before: the pre-calculation three business days before the 17th).
type TaskDef struct {
	AgentRole   string              `json:"agent_role"`
	OffsetBDays int                 `json:"offset_bdays"`
	Audience    string              `json:"audience"`
	Hour        int                 `json:"hour"`   // the local hour a recurring task starts
	Folder      string              `json:"folder"` // where the result belongs inside the department's folders
	I18n        map[string]TaskText `json:"i18n"`
}

// EventDef is one date of a department's cycle.
type EventDef struct {
	ID        string   `json:"id"`
	Countries []string `json:"countries"` // empty = every country
	Rule      Rule     `json:"rule"`
	Cadence   string   `json:"cadence"` // daily | weekly | monthly | bimonthly | quarterly | annual
	// Legal: the date comes from a norm. It always has a source and the day it was last reviewed.
	Legal    bool   `json:"legal"`
	Source   string `json:"source,omitempty"`
	Reviewed string `json:"reviewed,omitempty"`
	// Confirm is the «confirm with your advisor» note, present where the sources disagree or were not verified.
	Confirm Names `json:"confirm,omitempty"`
	// Adjustable: a proposal, not a norm; the leader moves it to the real rhythm of the department.
	Adjustable bool                 `json:"adjustable,omitempty"`
	I18n       map[string]EventText `json:"i18n"`
	Task       *TaskDef             `json:"task,omitempty"`
}

// TaskRule is the rule of the event's task: the event's own rule moved by the task's offset.
func (e EventDef) TaskRule() Rule {
	if e.Task == nil {
		return e.Rule
	}
	return e.Rule.Shift(e.Task.OffsetBDays)
}

// AppliesTo tells whether the event belongs to a country ("" = a department with no country yet: only the general ones).
func (e EventDef) AppliesTo(country string) bool {
	if len(e.Countries) == 0 {
		return true
	}
	for _, c := range e.Countries {
		if strings.EqualFold(c, country) {
			return true
		}
	}
	return false
}

// Template is the cycle of one kind of department.
type Template struct {
	Schema     string     `json:"schema"`
	Profession string     `json:"profession"`
	Version    string     `json:"version"`
	Reviewed   string     `json:"reviewed"`
	Events     []EventDef `json:"events"`
}

var (
	tplMu   sync.Mutex
	tplAll  map[string]Template
	tplErr  error
	cadence = map[string]bool{"daily": true, "weekly": true, "monthly": true, "bimonthly": true, "quarterly": true, "annual": true}
)

func loadTemplates() (map[string]Template, error) {
	tplMu.Lock()
	defer tplMu.Unlock()
	if tplAll != nil || tplErr != nil {
		return tplAll, tplErr
	}
	ents, err := tplFiles.ReadDir("templates")
	if err != nil {
		tplErr = err
		return nil, err
	}
	out := map[string]Template{}
	seen := map[string]bool{}
	for _, e := range ents {
		raw, err := tplFiles.ReadFile("templates/" + e.Name())
		if err != nil {
			tplErr = err
			return nil, err
		}
		var t Template
		if err := json.Unmarshal(raw, &t); err != nil {
			tplErr = fmt.Errorf("%s: %w", e.Name(), err)
			return nil, tplErr
		}
		if err := validateTemplate(t, e.Name(), seen); err != nil {
			tplErr = err
			return nil, err
		}
		out[t.Profession] = t
	}
	tplAll = out
	return out, nil
}

func validateTemplate(t Template, name string, seen map[string]bool) error {
	bad := func(id, format string, a ...any) error {
		return fmt.Errorf("%s: %s: %s", name, id, fmt.Sprintf(format, a...))
	}
	if t.Schema != TemplateSchema || t.Profession+".json" != name || t.Version == "" {
		return fmt.Errorf("%s: schema, profession and version", name)
	}
	for _, e := range t.Events {
		if e.ID == "" || seen[e.ID] {
			return bad(e.ID, "id empty or repeated")
		}
		seen[e.ID] = true
		if err := e.Rule.Validate(); err != nil {
			return bad(e.ID, "%v", err)
		}
		if !cadence[e.Cadence] {
			return bad(e.ID, "cadence %q", e.Cadence)
		}
		for _, l := range []string{"es", "en", "pt"} {
			if e.I18n[l].Title == "" {
				return bad(e.ID, "no %s title", l)
			}
		}
		if e.Legal && (e.Source == "" || e.Reviewed == "") {
			return bad(e.ID, "a legal date needs its source and review date")
		}
		if e.Reviewed != "" {
			if _, err := ParseDay(e.Reviewed); err != nil {
				return bad(e.ID, "%v", err)
			}
		}
		if e.Task != nil {
			k := e.Task
			if k.Hour < 0 || k.Hour > 23 || (k.Audience != AudienceAll && k.Audience != AudienceLeader) || k.AgentRole == "" {
				return bad(e.ID, "task hour, audience or role")
			}
			if err := e.TaskRule().Validate(); err != nil {
				return bad(e.ID, "task: %v", err)
			}
			for _, l := range []string{"es", "en", "pt"} {
				if k.I18n[l].Text == "" || k.I18n[l].Suggestion == "" {
					return bad(e.ID, "task has no %s text", l)
				}
			}
		}
	}
	return nil
}

// TemplateFor gives the cycle of a profession (ok=false: none, the department has the generic suggestions only).
func TemplateFor(profession string) (Template, bool) {
	all, err := loadTemplates()
	if err != nil {
		return Template{}, false
	}
	t, ok := all[profession]
	return t, ok
}

// Professions lists the professions that have a template.
func Professions() []string {
	all, err := loadTemplates()
	if err != nil {
		return nil
	}
	out := make([]string, 0, len(all))
	for k := range all {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// EventFor finds an event of a profession.
func EventFor(profession, id string) (EventDef, bool) {
	t, ok := TemplateFor(profession)
	if !ok {
		return EventDef{}, false
	}
	for _, e := range t.Events {
		if e.ID == id {
			return e, true
		}
	}
	return EventDef{}, false
}

// EventsFor lists the events of a profession that apply to a country.
func EventsFor(profession, country string) []EventDef {
	t, ok := TemplateFor(profession)
	if !ok {
		return nil
	}
	var out []EventDef
	for _, e := range t.Events {
		if e.AppliesTo(country) {
			out = append(out, e)
		}
	}
	return out
}

// ---- text ----

var monthNames = map[string][12]string{
	"es": {"enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"},
	"en": {"January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"},
	"pt": {"janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"},
}

// Loc normalizes a language to es (default), en or pt.
func Loc(l string) string {
	l = strings.ToLower(strings.TrimSpace(l))
	switch {
	case strings.HasPrefix(l, "en"):
		return "en"
	case strings.HasPrefix(l, "pt"):
		return "pt"
	}
	return "es"
}

// Render fills {{mes}}, {{mes_anterior}} and {{trimestre}} for the day the text is about: «mes» is the month of the day,
// «mes_anterior» the one before (the month that is being closed), «trimestre» the quarter that has just closed.
func Render(text string, day time.Time, loc string) string {
	loc = Loc(loc)
	day = Day(day)
	prev := D(day.Year(), day.Month(), 1).AddDate(0, -1, 0)
	q := (int(prev.Month())-1)/3 + 1
	qs := fmt.Sprintf("T%d %d", q, prev.Year())
	if loc == "en" {
		qs = fmt.Sprintf("Q%d %d", q, prev.Year())
	}
	names := monthNames[loc]
	r := strings.NewReplacer(
		"{{mes}}", names[day.Month()-1],
		"{{mes_anterior}}", names[prev.Month()-1],
		"{{trimestre}}", qs,
	)
	return r.Replace(text)
}
