package directionops

import (
	"context"
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// RAG lights.
const (
	Green = "green"
	Amber = "amber"
	Red   = "red"
	Done  = "done"
)

// ProjectFacts is what the weekly status needs to know of a project. The API fills it from the projects the person
// sees (D3 applies there); this package does not read projects itself.
type ProjectFacts struct {
	ID         string     `json:"id"`
	Name       string     `json:"name"`
	OfficeID   string     `json:"office_id,omitempty"`
	Owner      string     `json:"owner,omitempty"`
	Status     string     `json:"status"` // running | paused | done | cancelled | draft...
	TasksDone  int        `json:"tasks_done"`
	TasksTotal int        `json:"tasks_total"`
	Failed     int        `json:"failed"`
	Awaiting   int        `json:"awaiting"` // waiting for an approval
	NeedsInput int        `json:"needs_input"`
	BudgetUSD  float64    `json:"budget_usd"`
	SpentUSD   float64    `json:"spent_usd"`
	DeadlineAt *time.Time `json:"deadline_at,omitempty"`
	FinishedAt *time.Time `json:"finished_at,omitempty"`
}

// Why is one reason of a light as a code with its values ("deadline_passed", "failed_many" with the count...): the screens
// word it in the person's language; Spanish() is the sentence for the agents and the audit.
type Why struct {
	Code string   `json:"code"`
	Args []string `json:"args,omitempty"`
}

// Spanish is the reason as a sentence.
func (w Why) Spanish() string {
	arg := func(i int) string {
		if i < len(w.Args) {
			return w.Args[i]
		}
		return ""
	}
	switch w.Code {
	case "deadline_passed":
		return "La fecha límite ya pasó y el proyecto no ha terminado."
	case "over_budget":
		return "Superó su presupuesto."
	case "failed_many":
		return arg(0) + " tareas fallaron."
	case "failed_one":
		return "Una tarea falló."
	case "paused":
		return "El proyecto está en pausa."
	case "needs_input":
		return arg(0) + " tareas esperan datos de una persona."
	case "awaiting_approval":
		return arg(0) + " tareas esperan una aprobación."
	case "budget_80":
		return "Ya usó el " + arg(0) + " % del presupuesto."
	case "deadline_soon":
		return "Faltan menos de 7 días y lleva el " + arg(0) + " % de las tareas."
	}
	return w.Code
}

// WhyOf lists the reasons of the light of a project as codes: the reds first, then the ambers. It is the only place that
// decides them; ComputeRAG takes the light and the Spanish sentences from it.
func WhyOf(f ProjectFacts, now time.Time) []Why {
	red, amber := reasons(f, now)
	return append(red, amber...)
}

func reasons(f ProjectFacts, now time.Time) (red, amber []Why) {
	if f.FinishedAt != nil || f.Status == "done" || f.Status == "completed" {
		return nil, nil
	}
	if f.DeadlineAt != nil && now.After(*f.DeadlineAt) {
		red = append(red, Why{Code: "deadline_passed"})
	}
	if f.BudgetUSD > 0 && f.SpentUSD > f.BudgetUSD {
		red = append(red, Why{Code: "over_budget"})
	}
	if f.Failed >= 2 {
		red = append(red, Why{Code: "failed_many", Args: []string{fmt.Sprint(f.Failed)}})
	} else if f.Failed == 1 {
		amber = append(amber, Why{Code: "failed_one"})
	}
	if f.Status == "paused" {
		amber = append(amber, Why{Code: "paused"})
	}
	if f.NeedsInput > 0 {
		amber = append(amber, Why{Code: "needs_input", Args: []string{fmt.Sprint(f.NeedsInput)}})
	}
	if f.Awaiting > 0 {
		amber = append(amber, Why{Code: "awaiting_approval", Args: []string{fmt.Sprint(f.Awaiting)}})
	}
	if f.BudgetUSD > 0 && f.SpentUSD/f.BudgetUSD >= 0.8 && f.SpentUSD <= f.BudgetUSD {
		amber = append(amber, Why{Code: "budget_80", Args: []string{fmt.Sprint(int(f.SpentUSD / f.BudgetUSD * 100))}})
	}
	if f.DeadlineAt != nil && f.TasksTotal > 0 {
		left := f.DeadlineAt.Sub(now)
		prog := float64(f.TasksDone) / float64(f.TasksTotal)
		if left > 0 && left < 7*24*time.Hour && prog < 0.7 {
			amber = append(amber, Why{Code: "deadline_soon", Args: []string{fmt.Sprint(int(prog * 100))}})
		}
	}
	return red, amber
}

// ComputeRAG is the light the facts deserve and why (Spanish). Deterministic: red = something already failed or is late or
// over budget; amber = something will if nobody acts; green = on track; done = finished.
func ComputeRAG(f ProjectFacts, now time.Time) (string, []string) {
	if f.FinishedAt != nil || f.Status == "done" || f.Status == "completed" {
		return Done, nil
	}
	red, amber := reasons(f, now)
	say := func(ws []Why) []string {
		var out []string
		for _, w := range ws {
			out = append(out, w.Spanish())
		}
		return out
	}
	switch {
	case len(red) > 0:
		return Red, append(say(red), say(amber)...)
	case len(amber) > 0:
		return Amber, say(amber)
	}
	return Green, nil
}

// Declared is what the project owner says of the week: their own light and words. It is saved apart from the
// computed light, so the difference between the two can be measured (C14: declared vs real).
type Declared struct {
	Light     string   `json:"light"` // green | amber | red
	Done      string   `json:"done,omitempty"`
	Next      string   `json:"next,omitempty"`
	Risks     []string `json:"risks,omitempty"`
	Decisions []string `json:"decisions,omitempty"` // what the owner needs decided
}

// StatusLine is one project in the weekly status.
type StatusLine struct {
	ProjectID string    `json:"project_id"`
	Name      string    `json:"name"`
	OfficeID  string    `json:"office_id,omitempty"`
	Owner     string    `json:"owner,omitempty"`
	Light     string    `json:"light"`               // computed
	Why       []string  `json:"why,omitempty"`       // Spanish, for the agents and the audit
	WhyCodes  []Why     `json:"why_codes,omitempty"` // the same reasons as codes the screens word
	Progress  float64   `json:"progress"`
	Previous  string    `json:"previous_light,omitempty"`
	Changed   bool      `json:"changed"`
	Declared  *Declared `json:"declared,omitempty"`
	Mismatch  bool      `json:"mismatch"`  // the owner says one light and the facts say another
	NoUpdate  bool      `json:"no_update"` // nobody declared the week: «quién no entregó»
	Risks     []string  `json:"risks"`
	Decisions []string  `json:"decisions"`
}

// DecisionItem is one thing asked of the committee, with the project it is about.
type DecisionItem struct {
	Project string   `json:"project"`
	Code    string   `json:"code,omitempty"`
	Args    []string `json:"args,omitempty"`
	Text    string   `json:"text,omitempty"`
}

// Portfolio is the weekly status of all projects the person sees, with the totals of a portfolio view.
type Portfolio struct {
	Week      string         `json:"week"` // Monday of the week, YYYY-MM-DD
	Lines     []StatusLine   `json:"lines"`
	Counts    map[string]int `json:"counts"`
	Missing   []string       `json:"missing"`   // names of projects without a declared update this week
	Decisions []string       `json:"decisions"` // everything asked of the committee, with its project (Spanish, for the agents and the markdown)
	// DecisionItems are the same decisions one by one, for the screens: Code names a decision the system derived
	// ("approve_tasks", "give_input") with its Args; when Code is empty, Text is what the owner wrote.
	DecisionItems []DecisionItem `json:"decision_items"`
	MismatchPct   float64        `json:"mismatch_pct"`
	OnTimePct     float64        `json:"on_time_pct"` // projects with a declared update this week
}

// WeekOf returns the Monday of the week of t.
func WeekOf(t time.Time) string {
	t = t.UTC()
	d := time.Date(t.Year(), t.Month(), t.Day(), 0, 0, 0, 0, time.UTC)
	return d.AddDate(0, 0, -((int(d.Weekday()) + 6) % 7)).Format("2006-01-02")
}

type declaredRec struct {
	ProjectID string   `json:"project_id"`
	Week      string   `json:"week"`
	Declared  Declared `json:"declared"`
	By        string   `json:"by"`
	Light     string   `json:"light_then"` // the computed light when it was declared
}

// DeclareInput is the owner's update of a project for the week.
type DeclareInput struct {
	ProjectID string `json:"project_id"`
	OfficeID  string `json:"office_id"`
	Declared
}

// Declare saves the owner's update of the week for a project (one per project and week; the last wins).
func (s *Service) Declare(ctx context.Context, org string, a bizrec.Actor, in DeclareInput, computed string) error {
	v := s.View(ctx, org)
	if !v.Member(a, in.OfficeID) {
		return bizrec.Forbidden("you report the projects of your own office")
	}
	if strings.TrimSpace(in.ProjectID) == "" {
		return bizrec.Invalid("project is required")
	}
	if in.Light != Green && in.Light != Amber && in.Light != Red {
		return bizrec.Invalid("light is green, amber or red")
	}
	d := in.Declared
	var err error
	if d.Done, err = s.Clean("done", d.Done, 800, false); err != nil {
		return err
	}
	if d.Next, err = s.Clean("next", d.Next, 800, false); err != nil {
		return err
	}
	for _, list := range []*[]string{&d.Risks, &d.Decisions} {
		var cl []string
		for _, x := range *list {
			c, err := s.Clean("risk or decision", x, 300, false)
			if err != nil {
				return err
			}
			if c != "" && len(cl) < 20 {
				cl = append(cl, c)
			}
		}
		*list = cl
	}
	now := s.Clock()
	week := WeekOf(now)
	id := "status-" + in.ProjectID + "-" + week
	rec := declaredRec{ProjectID: in.ProjectID, Week: week, Declared: d, By: a.ID, Light: computed}
	r := bizrec.Record{ID: id, Kind: bizrec.KindStatusReport, OfficeID: in.OfficeID, ParentID: in.ProjectID, Status: week, CreatedBy: a.ID, CreatedAt: now, UpdatedAt: now}
	if old, err := s.Store.Get(ctx, org, id); err == nil {
		if old.OfficeID != in.OfficeID {
			return bizrec.Forbidden("this update belongs to another office")
		}
		r.CreatedAt = old.CreatedAt
	}
	if err := r.Encode(rec); err != nil {
		return err
	}
	if err := s.Store.Put(ctx, org, r); err != nil {
		return err
	}
	s.Log(ctx, org, a, "status.declared", in.ProjectID, map[string]any{"light": d.Light, "computed": computed, "week": week})
	return nil
}

func progressOf(f ProjectFacts) float64 {
	if f.TasksTotal == 0 {
		return 0
	}
	return math.Round(float64(f.TasksDone)/float64(f.TasksTotal)*1000) / 1000
}

// Portfolio builds the weekly status and the portfolio view from the facts of the projects the person sees. The
// declared updates are read under the same visibility rules as every record, and the lights of the previous week are
// the ones declared or computed then.
func (s *Service) Portfolio(ctx context.Context, org string, a bizrec.Actor, facts []ProjectFacts) (Portfolio, error) {
	rs, _, err := s.ListVisible(ctx, org, a, bizrec.KindStatusReport)
	if err != nil {
		return Portfolio{}, err
	}
	now := s.Clock()
	week := WeekOf(now)
	prevWeek := WeekOf(now.AddDate(0, 0, -7))
	cur, prev := map[string]declaredRec{}, map[string]declaredRec{}
	for _, r := range rs {
		var d declaredRec
		if r.Decode(&d) != nil {
			continue
		}
		switch d.Week {
		case week:
			cur[d.ProjectID] = d
		case prevWeek:
			prev[d.ProjectID] = d
		}
	}
	p := Portfolio{Week: week, Lines: []StatusLine{}, Counts: map[string]int{}, Missing: []string{}, Decisions: []string{}, DecisionItems: []DecisionItem{}}
	declaredN, mismatch := 0, 0
	for _, f := range facts {
		light, why := ComputeRAG(f, now)
		ln := StatusLine{ProjectID: f.ID, Name: f.Name, OfficeID: f.OfficeID, Owner: f.Owner, Light: light, Why: why, WhyCodes: WhyOf(f, now), Progress: progressOf(f), Risks: []string{}, Decisions: []string{}}
		ln.Risks = append(ln.Risks, why...)
		if f.Awaiting > 0 {
			ln.Decisions = append(ln.Decisions, fmt.Sprintf("Aprobar %d tareas que esperan una decisión.", f.Awaiting))
			p.DecisionItems = append(p.DecisionItems, DecisionItem{Project: f.Name, Code: "approve_tasks", Args: []string{fmt.Sprint(f.Awaiting)}})
		}
		if f.NeedsInput > 0 {
			ln.Decisions = append(ln.Decisions, fmt.Sprintf("Dar datos para %d tareas detenidas.", f.NeedsInput))
			p.DecisionItems = append(p.DecisionItems, DecisionItem{Project: f.Name, Code: "give_input", Args: []string{fmt.Sprint(f.NeedsInput)}})
		}
		if pd, ok := prev[f.ID]; ok {
			ln.Previous = pd.Light
		}
		if d, ok := cur[f.ID]; ok {
			dd := d.Declared
			ln.Declared = &dd
			ln.Risks = append(ln.Risks, dd.Risks...)
			ln.Decisions = append(ln.Decisions, dd.Decisions...)
			for _, x := range dd.Decisions {
				p.DecisionItems = append(p.DecisionItems, DecisionItem{Project: f.Name, Text: x})
			}
			if light != Done && dd.Light != light {
				ln.Mismatch = true
				mismatch++
			}
			declaredN++
		} else if light != Done {
			ln.NoUpdate = true
			p.Missing = append(p.Missing, f.Name)
		}
		ln.Changed = ln.Previous != "" && ln.Previous != light
		p.Counts[light]++
		for _, d := range ln.Decisions {
			p.Decisions = append(p.Decisions, f.Name+": "+d)
		}
		p.Lines = append(p.Lines, ln)
	}
	order := map[string]int{Red: 0, Amber: 1, Green: 2, Done: 3}
	sort.SliceStable(p.Lines, func(i, j int) bool { return order[p.Lines[i].Light] < order[p.Lines[j].Light] })
	active := 0
	for _, ln := range p.Lines {
		if ln.Light != Done {
			active++
		}
	}
	if active > 0 {
		p.OnTimePct = math.Round(float64(declaredN)/float64(active)*1000) / 10
		p.MismatchPct = math.Round(float64(mismatch)/float64(active)*1000) / 10
	}
	return p, nil
}

// Render writes the weekly status as plain markdown, ready to paste in an e-mail or a deck: a draft for the project
// owner or the PMO to read and send; nothing is sent from here.
func (p Portfolio) Render() string {
	var b strings.Builder
	fmt.Fprintf(&b, "# Estado del portafolio, semana del %s\n\n", p.Week)
	fmt.Fprintf(&b, "Rojo: %d · Ámbar: %d · Verde: %d · Terminados: %d\n\n", p.Counts[Red], p.Counts[Amber], p.Counts[Green], p.Counts[Done])
	name := map[string]string{Red: "ROJO", Amber: "ÁMBAR", Green: "VERDE", Done: "TERMINADO"}
	for _, l := range p.Lines {
		fmt.Fprintf(&b, "## %s (%s, %d %% de avance)\n", l.Name, name[l.Light], int(l.Progress*100))
		if l.Changed {
			fmt.Fprintf(&b, "- Cambió desde la semana pasada: antes %s.\n", name[l.Previous])
		}
		if l.Declared != nil {
			if l.Declared.Done != "" {
				fmt.Fprintf(&b, "- Logros: %s\n", l.Declared.Done)
			}
			if l.Declared.Next != "" {
				fmt.Fprintf(&b, "- Siguiente: %s\n", l.Declared.Next)
			}
		}
		if l.Mismatch {
			fmt.Fprintf(&b, "- Atención: el responsable declara %s y los datos del proyecto dicen %s.\n", name[l.Declared.Light], name[l.Light])
		}
		if l.NoUpdate {
			b.WriteString("- Sin actualización del responsable esta semana.\n")
		}
		for _, r := range l.Risks {
			fmt.Fprintf(&b, "- Riesgo: %s\n", r)
		}
		for _, d := range l.Decisions {
			fmt.Fprintf(&b, "- Decisión que se pide: %s\n", d)
		}
		b.WriteString("\n")
	}
	if len(p.Missing) > 0 {
		fmt.Fprintf(&b, "Sin actualización esta semana: %s.\n", strings.Join(p.Missing, ", "))
	}
	return b.String()
}
