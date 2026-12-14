// Package deptstart is what makes a department find its own work ready on its first day (audit 2026-12-13, #9, #10, #22, #23):
//
//   - the department's TYPE (its profession: accounting, hr, support...), recorded when the department is built, which decides
//     everything below;
//   - «Tu primera semana»: five guided quick wins per department type, each with its sample file, a done mark per person and a
//     lesson of the academy; the leader sees the team's progress;
//   - the «modo práctica»: the department's sample files, in their own clearly labeled folder, removable in one click. A request
//     started from a practice step carries a tag, and work with that tag is NEVER counted in outcomes, pilots, adoption or the
//     success criteria, so practice cannot flatter a report;
//   - the success criteria preloaded for the department type (measured with the data the platform already has, editable);
//   - the champions: a flag on a member of ONE department, with a small board of that department only.
//
// Nothing here grants access: who may see what is decided by the API with the offices model and the rollout gate; this package
// keeps the data, the catalogs and the rules that can be tested without a server.
package deptstart

import (
	"context"
	"embed"
	"encoding/json"
	"fmt"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/demodata"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/requestlib"
)

//go:embed data/*.json
var dataFS embed.FS

// Locales of the texts.
var Locales = []string{"es", "en", "pt"}

// Locale normalizes to es (default), en or pt.
func Locale(loc string) string {
	l := strings.ToLower(loc)
	switch {
	case strings.HasPrefix(l, "en"):
		return "en"
	case strings.HasPrefix(l, "pt"):
		return "pt"
	}
	return "es"
}

// ---- week one ----

// WinText is the text of a quick win in one language.
type WinText struct {
	Title string `json:"title"`
	In    string `json:"in"`
	Out   string `json:"out"`
}

type winDef struct {
	Academy string             `json:"academy"`
	I18n    map[string]WinText `json:"i18n"`
}

type plan struct {
	Reviewer map[string]string `json:"reviewer"`
	Lesson   map[string]string `json:"lesson"`
	Wins     []winDef          `json:"wins"`
}

// Win is a quick win, resolved for a language.
type Win struct {
	ID       string `json:"id"` // «<profession>.<n>»
	N        string `json:"n"`  // «1»..«5»: the step, and the key of its sample files
	Title    string `json:"title"`
	In       string `json:"in"`
	Out      string `json:"out"`
	Academy  string `json:"academy"` // the unit of the academy that explains it
	Reviewer string `json:"reviewer"`
}

// WinsPerDepartment is how many quick wins a department has.
const WinsPerDepartment = 5

// Plan is the first week of a department type.
type Plan struct {
	Profession string `json:"profession"`
	Lesson     string `json:"lesson"`
	Wins       []Win  `json:"wins"`
}

// ---- success criteria ----

// Metrics a criterion may use: the ones of the pilots (internal/pilots) plus «manual» (a person enters it).
var Metrics = []string{"cases", "unattended_pct", "exception_pct", "rework_pct", "cycle_median_hours", "on_time_pct", "active_people", "spend_usd", "manual"}

type critText struct {
	Name string `json:"name"`
	Hint string `json:"hint"`
}

// CriterionDef is a default success criterion of a department type.
type CriterionDef struct {
	ID        string              `json:"id"`
	Metric    string              `json:"metric"`
	Direction string              `json:"direction"` // gte | lte
	Target    float64             `json:"target"`
	Unit      string              `json:"unit"` // days | hours | pct | count | people
	I18n      map[string]critText `json:"i18n"`
}

// Criterion is a default criterion resolved for a language.
type Criterion struct {
	ID        string  `json:"id"`
	Metric    string  `json:"metric"`
	Direction string  `json:"direction"`
	Target    float64 `json:"target"`
	Unit      string  `json:"unit"`
	Name      string  `json:"name"`
	Hint      string  `json:"hint,omitempty"`
}

var (
	loadOnce sync.Once
	plans    map[string]plan
	criteria map[string][]CriterionDef
	loadErr  error
)

func load() {
	var wk struct {
		Schema      string          `json:"schema"`
		Departments map[string]plan `json:"departments"`
	}
	var cr struct {
		Schema      string                    `json:"schema"`
		Departments map[string][]CriterionDef `json:"departments"`
	}
	for name, dst := range map[string]any{"data/weekone.json": &wk, "data/criteria.json": &cr} {
		raw, err := dataFS.ReadFile(name)
		if err != nil {
			loadErr = err
			return
		}
		if err := json.Unmarshal(raw, dst); err != nil {
			loadErr = fmt.Errorf("%s: %w", name, err)
			return
		}
	}
	for prof, p := range wk.Departments {
		if len(p.Wins) != WinsPerDepartment {
			loadErr = fmt.Errorf("%s: a department has %d quick wins, got %d", prof, WinsPerDepartment, len(p.Wins))
			return
		}
		for _, l := range Locales {
			if strings.TrimSpace(p.Lesson[l]) == "" || strings.TrimSpace(p.Reviewer[l]) == "" {
				loadErr = fmt.Errorf("%s: lesson or reviewer lacks %s", prof, l)
				return
			}
			for i, w := range p.Wins {
				x := w.I18n[l]
				if strings.TrimSpace(x.Title) == "" || strings.TrimSpace(x.In) == "" || strings.TrimSpace(x.Out) == "" || strings.TrimSpace(w.Academy) == "" {
					loadErr = fmt.Errorf("%s: win %d lacks the %s text", prof, i+1, l)
					return
				}
			}
		}
	}
	for prof, defs := range cr.Departments {
		if len(defs) < 3 || len(defs) > 6 {
			loadErr = fmt.Errorf("%s: a department has 3 to 6 criteria", prof)
			return
		}
		seen := map[string]bool{}
		for _, d := range defs {
			if !slices.Contains(Metrics, d.Metric) || (d.Direction != "gte" && d.Direction != "lte") || d.Target < 0 || d.ID == "" || seen[d.ID] {
				loadErr = fmt.Errorf("%s: criterion %q is not valid", prof, d.ID)
				return
			}
			seen[d.ID] = true
			for _, l := range Locales {
				if strings.TrimSpace(d.I18n[l].Name) == "" {
					loadErr = fmt.Errorf("%s: criterion %q lacks the %s name", prof, d.ID, l)
					return
				}
			}
		}
	}
	plans, criteria = wk.Departments, cr.Departments
}

func ensure() {
	loadOnce.Do(load)
	if loadErr != nil {
		panic("deptstart: invalid builtin data: " + loadErr.Error()) // embedded data: a bad file is a build bug
	}
}

// Professions lists the department types that have a first week, sorted.
func Professions() []string {
	ensure()
	out := make([]string, 0, len(plans))
	for k := range plans {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// PlanFor is the first week of a department type in a language (false: that type has none).
func PlanFor(profession, loc string) (Plan, bool) {
	ensure()
	p, ok := plans[profession]
	if !ok {
		return Plan{}, false
	}
	l := Locale(loc)
	out := Plan{Profession: profession, Lesson: p.Lesson[l]}
	for i, w := range p.Wins {
		x := w.I18n[l]
		out.Wins = append(out.Wins, Win{ID: WinID(profession, i+1), N: fmt.Sprint(i + 1), Title: x.Title, In: x.In, Out: x.Out, Academy: w.Academy, Reviewer: p.Reviewer[l]})
	}
	return out, true
}

// WinID is the id of the n-th quick win (1-based) of a department type.
func WinID(profession string, n int) string { return fmt.Sprintf("%s.%d", profession, n) }

// ValidWin reports whether id is a quick win of that department type.
func ValidWin(profession, id string) bool {
	ensure()
	p, ok := plans[profession]
	if !ok {
		return false
	}
	for i := range p.Wins {
		if id == WinID(profession, i+1) {
			return true
		}
	}
	return false
}

// CriteriaFor are the default success criteria of a department type in a language (nil: none).
func CriteriaFor(profession, loc string) []Criterion {
	ensure()
	l := Locale(loc)
	var out []Criterion
	for _, d := range criteria[profession] {
		x := d.I18n[l]
		out = append(out, Criterion{ID: d.ID, Metric: d.Metric, Direction: d.Direction, Target: d.Target, Unit: d.Unit, Name: x.Name, Hint: x.Hint})
	}
	return out
}

// CriterionByID finds a default criterion of a department type.
func CriterionByID(profession, id string) (CriterionDef, bool) {
	ensure()
	for _, d := range criteria[profession] {
		if d.ID == id {
			return d, true
		}
	}
	return CriterionDef{}, false
}

// ---- practice mode ----

// The tag the prompt of a practice step starts with (only to be read: reports go by domain.Request.Practice).
var practiceTags = []string{"[Práctica]", "[Practice]", "[Prática]"}

// PracticeTag is the tag in a language.
func PracticeTag(loc string) string { return practiceTags[slices.Index(Locales, Locale(loc))] }

// PracticeRequests are the ids of the practice requests among reqs: the ones the SERVER marked when they were created
// (domain.Request.Practice). What a person wrote in the text decides nothing.
func PracticeRequests(reqs []domain.Request) map[string]bool {
	out := map[string]bool{}
	for _, r := range reqs {
		if r.Practice {
			out[r.ID] = true
		}
	}
	return out
}

// Classifier is the server's decision at creation: a request is practice work when its department has the practice mode on and
// the request names one of that department's sample files (in any language). The tag of the prompt is only for reading.
func Classifier(st Store) func(ctx context.Context, org, office, text string) bool {
	return func(ctx context.Context, org, office, text string) bool {
		if st == nil || office == "" || text == "" {
			return false
		}
		state, err := st.Practice(ctx, org, office)
		if err != nil || !state.On {
			return false
		}
		prof, err := st.Profession(ctx, org, office)
		if err != nil || prof == "" {
			return false
		}
		low := strings.ToLower(text)
		for _, n := range demodata.SampleNames(prof) {
			if strings.Contains(low, strings.ToLower(n)) {
				return true
			}
		}
		return false
	}
}

// WithoutPractice drops the tasks of practice requests: what every report must read.
func WithoutPractice(tasks []domain.Task, practice map[string]bool) []domain.Task {
	if len(practice) == 0 {
		return tasks
	}
	out := make([]domain.Task, 0, len(tasks))
	for _, t := range tasks {
		if !practice[t.RequestID] {
			out = append(out, t)
		}
	}
	return out
}

// PracticePrompt is the request a practice step starts: the tag, what to do and the sample files to use.
func PracticePrompt(loc string, w Win, files []string) string {
	l := Locale(loc)
	head := map[string]string{
		"es": "Práctica con datos de ejemplo. Usa solo estos archivos de ejemplo (ficticios): ",
		"en": "Practice with sample data. Use only these sample (fictional) files: ",
		"pt": "Prática com dados de exemplo. Use somente estes arquivos de exemplo (fictícios): ",
	}[l]
	goal := map[string]string{"es": "Objetivo: ", "en": "Goal: ", "pt": "Objetivo: "}[l]
	out := map[string]string{"es": "Resultado esperado: ", "en": "Expected result: ", "pt": "Resultado esperado: "}[l]
	return PracticeTag(l) + " " + head + strings.Join(files, ", ") + ". " + goal + w.Title + ". " + out + w.Out + "."
}

// PracticeFolder is the name of the folder of the sample files, inside the department's folder.
func PracticeFolder(loc string) string {
	return map[string]string{"es": "Práctica (datos de ejemplo)", "en": "Practice (sample data)", "pt": "Prática (dados de exemplo)"}[Locale(loc)]
}

// ---- champions ----

// RetireAfterDays is how long a published request may go without a single use before it is suggested for retirement.
const RetireAfterDays = 90

// RetirementCandidates are the published requests of the department that nobody used and that were not touched for 90 days.
func RetirementCandidates(items []requestlib.Item, office string, now time.Time) []requestlib.Item {
	cut := now.AddDate(0, 0, -RetireAfterDays)
	var out []requestlib.Item
	for _, it := range items {
		if it.OfficeID == office && it.Status == requestlib.Published && it.Uses == 0 && it.UpdatedAt.Before(cut) && it.CreatedAt.Before(cut) {
			out = append(out, it)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].UpdatedAt.Before(out[j].UpdatedAt) })
	return out
}

// TopRequests are the n most used published requests of the department (the ones that work well), used at least once.
func TopRequests(items []requestlib.Item, office string, n int) []requestlib.Item {
	var out []requestlib.Item
	for _, it := range items {
		if it.OfficeID == office && it.Status == requestlib.Published && it.Uses > 0 {
			out = append(out, it)
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].Uses > out[j].Uses })
	if len(out) > n {
		out = out[:n]
	}
	return out
}

// Proposals are the requests the department's people proposed and nobody published yet.
func Proposals(items []requestlib.Item, office string) []requestlib.Item {
	var out []requestlib.Item
	for _, it := range items {
		if it.OfficeID == office && it.Status == requestlib.Proposed {
			out = append(out, it)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].UpdatedAt.After(out[j].UpdatedAt) })
	return out
}

// ---- criteria status ----

// Statuses of a criterion.
const (
	StatusMet    = "met"
	StatusNotMet = "not_met"
	StatusNoData = "no_data"
)

// StatusOf compares a measured value (nil = no data) with a target.
func StatusOf(direction string, target float64, value *float64) string {
	if value == nil {
		return StatusNoData
	}
	if (direction == "gte" && *value >= target) || (direction == "lte" && *value <= target) {
		return StatusMet
	}
	return StatusNotMet
}
