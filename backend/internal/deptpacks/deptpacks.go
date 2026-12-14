// Package deptpacks holds the department packs: what a standard department of a company starts with besides its agents
// (docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md, change 3). A pack is DATA that only points at what already
// exists, keyed by profession (the department's kind, internal/roles/professions.go):
//
//   - the agents (specialties) and their default skills come from the role templates of the profession (internal/roles);
//   - the folder tree comes from the profession's office folders (internal/roles/professions.go);
//   - the example requests are published in the request library at department level (internal/requestlib);
//   - the suggested recurring tasks are only suggestions: the schedule system runs workflow templates by organization,
//     not free-text tasks per department, so nothing is scheduled on its own (the text is left in the department's
//     folder for its lead to pick from).
//
// A pack grants nothing: no connection, no permission, no autonomy.
package deptpacks

import (
	"embed"
	"encoding/json"
	"fmt"
	"io/fs"
	"path"
	"slices"
	"sort"
	"strings"
	"sync"

	"aiworkforce/backend/internal/requestlib"
	"aiworkforce/backend/internal/roles"
)

//go:embed packs/*.json
var files embed.FS

// Schema is the schema of packs/*.json.
const Schema = "aiw.department_pack/1"

// Locales of the texts of a pack.
var Locales = []string{"es", "en", "pt"}

// A pack has this many example requests: every department starts with a full library, each one a guided form.
const (
	MinRequests = 8
	MaxRequests = 10
)

// Cadences a suggested task may have.
var Cadences = []string{"daily", "weekly", "monthly", "quarterly"}

// Text is the title and the text of an entry in one language.
type Text struct {
	Title string `json:"title"`
	Text  string `json:"text"`
}

// FieldText is the words of one guided field in one language: its label, the help shown under it and, for a choice,
// the options a person picks from (the same number in every language: the value sent is the option of the language).
type FieldText struct {
	Label   string   `json:"label"`
	Help    string   `json:"help"`
	Options []string `json:"options,omitempty"`
}

// rawField is one blank of a request as a typed form field (requestlib.Field), with its words in every language.
type rawField struct {
	Name     string               `json:"name"`
	Type     string               `json:"type"`
	Required bool                 `json:"required"`
	Min      *float64             `json:"min,omitempty"`
	Max      *float64             `json:"max,omitempty"`
	MaxLen   int                  `json:"max_len,omitempty"`
	I18n     map[string]FieldText `json:"i18n"`
}

type rawRequest struct {
	AgentRole string          `json:"agent_role"`
	Fields    []rawField      `json:"fields"`
	I18n      map[string]Text `json:"i18n"`
}

type rawTask struct {
	AgentRole string          `json:"agent_role"`
	Cadence   string          `json:"cadence"`
	I18n      map[string]Text `json:"i18n"`
}

type rawPack struct {
	Schema     string       `json:"schema"`
	Profession string       `json:"profession"`
	Requests   []rawRequest `json:"requests"`
	Tasks      []rawTask    `json:"tasks"`
}

// Request is an example request of the department's library, resolved for a locale.
type Request struct {
	AgentRole string `json:"agent_role"` // the specialty that does it best ("" = any)
	Title     string `json:"title"`
	Text      string `json:"text"`
	// Fields is the guided form of the request: one typed field per blank, with its label and help in the locale.
	Fields []requestlib.Field `json:"fields"`
}

// Task is a suggested recurring task, resolved for a locale.
type Task struct {
	AgentRole string `json:"agent_role"`
	Cadence   string `json:"cadence"`
	Title     string `json:"title"`
	Text      string `json:"text"`
}

// Pack is a department pack.
type Pack struct {
	Profession string
	raw        rawPack
}

// Agents are the specialties (role templates) the department starts with, the assistant excluded.
func (p Pack) Agents() []string {
	prof, _ := roles.ProfessionOf(p.Profession)
	return slices.Clone(prof.Roles)
}

// Folders is the folder tree of the department (es, en, pt; Spanish otherwise).
func (p Pack) Folders(loc string) []string {
	prof, _ := roles.ProfessionOf(p.Profession)
	return prof.Folders(loc)
}

// DefaultSkills are the skills the department's specialties bring (names; they come from the role templates).
func (p Pack) DefaultSkills() map[string][]string {
	out := map[string][]string{}
	for _, r := range p.Agents() {
		if t, ok := roles.Get(r); ok {
			out[r] = slices.Clone(t.DefaultSkills)
		}
	}
	return out
}

// Requests are the example requests for the request library, in the locale.
func (p Pack) Requests(loc string) []Request {
	l := Locale(loc)
	out := make([]Request, 0, len(p.raw.Requests))
	for _, r := range p.raw.Requests {
		x := r.I18n[l]
		out = append(out, Request{AgentRole: r.AgentRole, Title: x.Title, Text: x.Text, Fields: fieldsFor(r.Fields, l)})
	}
	return out
}

// fieldsFor resolves the typed fields of a request for a locale.
func fieldsFor(raw []rawField, l string) []requestlib.Field {
	out := make([]requestlib.Field, 0, len(raw))
	for _, f := range raw {
		t := f.I18n[l]
		out = append(out, requestlib.Field{Name: f.Name, Label: t.Label, Help: t.Help, Type: f.Type, Required: f.Required,
			Options: slices.Clone(t.Options), Min: f.Min, Max: f.Max, MaxLen: f.MaxLen})
	}
	return out
}

// Tasks are the suggested recurring tasks, in the locale.
func (p Pack) Tasks(loc string) []Task {
	l := Locale(loc)
	out := make([]Task, 0, len(p.raw.Tasks))
	for _, r := range p.raw.Tasks {
		x := r.I18n[l]
		out = append(out, Task{AgentRole: r.AgentRole, Cadence: r.Cadence, Title: x.Title, Text: x.Text})
	}
	return out
}

// Locale normalizes to "es" (default), "en" or "pt".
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

var (
	loadOnce sync.Once
	packs    map[string]Pack
	loadErr  error
)

func validate(p rawPack) error {
	prof, ok := roles.ProfessionOf(p.Profession)
	if p.Schema != Schema || !ok {
		return fmt.Errorf("%s: schema or profession is not valid", p.Profession)
	}
	if n := len(p.Requests); n < MinRequests || n > MaxRequests {
		return fmt.Errorf("%s: a pack has %d to %d example requests, got %d", p.Profession, MinRequests, MaxRequests, n)
	}
	if n := len(p.Tasks); n < 3 || n > 5 {
		return fmt.Errorf("%s: a pack has 3 to 5 suggested tasks, got %d", p.Profession, n)
	}
	inDept := func(role string) bool { return role == "" || slices.Contains(prof.Roles, role) }
	text := func(i18n map[string]Text, what string) error {
		for _, l := range Locales {
			x, ok := i18n[l]
			if !ok || strings.TrimSpace(x.Title) == "" || strings.TrimSpace(x.Text) == "" {
				return fmt.Errorf("%s: %s lacks the %s text", p.Profession, what, l)
			}
		}
		return nil
	}
	titles := map[string]bool{}
	for i, r := range p.Requests {
		if !inDept(r.AgentRole) {
			return fmt.Errorf("%s: request %d is for %q, which is not a specialty of the department", p.Profession, i, r.AgentRole)
		}
		if err := text(r.I18n, fmt.Sprintf("request %d", i)); err != nil {
			return err
		}
		for _, l := range Locales {
			x := r.I18n[l]
			if _, err := requestlib.Clean(requestlib.Input{Title: x.Title, Text: x.Text}); err != nil {
				return fmt.Errorf("%s: request %d (%s): %w", p.Profession, i, l, err)
			}
			// the same blanks in every language: a person fills them in whatever language the screen is in
			if !slices.Equal(sorted(requestlib.Fields(x.Text)), sorted(requestlib.Fields(r.I18n["es"].Text))) {
				return fmt.Errorf("%s: request %d (%s) has other blanks than the Spanish one", p.Profession, i, l)
			}
		}
		if err := validateFields(p.Profession, i, r); err != nil {
			return err
		}
		if titles[r.I18n["es"].Title] {
			return fmt.Errorf("%s: duplicate request %q", p.Profession, r.I18n["es"].Title)
		}
		titles[r.I18n["es"].Title] = true
	}
	for i, tk := range p.Tasks {
		if !inDept(tk.AgentRole) || !slices.Contains(Cadences, tk.Cadence) {
			return fmt.Errorf("%s: task %d has an unknown specialty or cadence", p.Profession, i)
		}
		if err := text(tk.I18n, fmt.Sprintf("task %d", i)); err != nil {
			return err
		}
	}
	return nil
}

// validateFields checks the guided form of a request: one typed field for EVERY blank (a non-technical person fills a
// form, never a prompt), with its label and help in the three languages and, for a choice, the same options in each.
func validateFields(profession string, i int, r rawRequest) error {
	blanks := requestlib.Fields(r.I18n["es"].Text)
	if len(r.Fields) != len(blanks) {
		return fmt.Errorf("%s: request %d has %d guided fields for %d blanks", profession, i, len(r.Fields), len(blanks))
	}
	for _, f := range r.Fields {
		if !slices.Contains(blanks, f.Name) {
			return fmt.Errorf("%s: request %d: the field %q is not a blank of the text", profession, i, f.Name)
		}
		for _, l := range Locales {
			t, ok := f.I18n[l]
			if !ok || strings.TrimSpace(t.Label) == "" || strings.TrimSpace(t.Help) == "" {
				return fmt.Errorf("%s: request %d: the field %q lacks its %s label or help", profession, i, f.Name, l)
			}
			if f.Type == requestlib.FieldChoice && len(t.Options) != len(f.I18n["es"].Options) {
				return fmt.Errorf("%s: request %d: the field %q has other options in %s", profession, i, f.Name, l)
			}
		}
	}
	for _, l := range Locales {
		if _, err := requestlib.CleanSchema(r.I18n[l].Text, fieldsFor(r.Fields, l)); err != nil {
			return fmt.Errorf("%s: request %d (%s): %w", profession, i, l, err)
		}
	}
	return nil
}

func sorted(s []string) []string { s = slices.Clone(s); sort.Strings(s); return s }

func load() {
	packs = map[string]Pack{}
	entries, err := fs.ReadDir(files, "packs")
	if err != nil {
		loadErr = err
		return
	}
	for _, e := range entries {
		raw, err := files.ReadFile(path.Join("packs", e.Name()))
		if err != nil {
			loadErr = err
			return
		}
		var rp rawPack
		if err := json.Unmarshal(raw, &rp); err != nil {
			loadErr = fmt.Errorf("%s: %w", e.Name(), err)
			return
		}
		if rp.Profession+".json" != e.Name() {
			loadErr = fmt.Errorf("%s: profession %q does not match the file name", e.Name(), rp.Profession)
			return
		}
		if err := validate(rp); err != nil {
			loadErr = err
			return
		}
		packs[rp.Profession] = Pack{Profession: rp.Profession, raw: rp}
	}
}

func ensure() {
	loadOnce.Do(load)
	if loadErr != nil {
		panic("deptpacks: invalid builtin pack: " + loadErr.Error()) // embedded data: a bad file is a build bug
	}
}

// For returns the pack of a profession (false when that profession has none: marketing, direction, education, other).
func For(profession string) (Pack, bool) {
	ensure()
	p, ok := packs[profession]
	return p, ok
}

// Keys lists the professions that have a pack, sorted.
func Keys() []string {
	ensure()
	out := make([]string, 0, len(packs))
	for k := range packs {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// TasksNote is the text of the file with the suggested recurring tasks, left in the department's folder.
func (p Pack) TasksNote(loc string) (name, body string) {
	l := Locale(loc)
	head := map[string][3]string{
		"es": {"Tareas sugeridas", "Tareas que conviene repetir en este departamento. Son sugerencias: nada se programa solo. Pídele al agente que las haga cuando las necesites.", "Cuándo"},
		"en": {"Suggested tasks", "Tasks worth repeating in this department. They are suggestions: nothing is scheduled on its own. Ask the agent to do them when you need them.", "When"},
		"pt": {"Tarefas sugeridas", "Tarefas que vale repetir neste departamento. São sugestões: nada é agendado sozinho. Peça ao agente que as faça quando precisar.", "Quando"},
	}[l]
	when := map[string]map[string]string{
		"es": {"daily": "cada día", "weekly": "cada semana", "monthly": "cada mes", "quarterly": "cada trimestre"},
		"en": {"daily": "every day", "weekly": "every week", "monthly": "every month", "quarterly": "every quarter"},
		"pt": {"daily": "todo dia", "weekly": "toda semana", "monthly": "todo mês", "quarterly": "todo trimestre"},
	}[l]
	var b strings.Builder
	b.WriteString("# " + head[0] + "\n\n" + head[1] + "\n")
	for _, t := range p.Tasks(l) {
		b.WriteString("\n## " + t.Title + "\n" + head[2] + ": " + when[t.Cadence] + ".\n\n" + t.Text + "\n")
	}
	return head[0] + ".md", b.String()
}
