// Package capkits holds the capability kits: what each kind of department's agents start with, so they are complete
// without anyone building them one by one, and how a company adjusts it.
//
//   - A KIT per profession (data/kits/<profession>.json): the mandatory workflows of the department, the skills that
//     cover each one, the tools, and the vendor systems the department usually works with (CONTPAQi, Salesforce,
//     ServiceNow, Workday, DocuSign...), each with the reason we recommend it. A new profession plugs in by adding its
//     file; the test in internal/deptcomplete fails until it has one.
//   - A CATALOG of connection profiles (data/catalog/<id>.json): the company's own MCP and the well-known vendor
//     systems, each with what it does, the data it touches, a risk class per tool (READ, WRITE, DESTRUCTIVE) and the
//     professions that benefit. Nothing here is a live integration: a profile configures the company's own endpoint and
//     account, through the existing connections machinery (credentials in the vault, approved tool list, department,
//     administrator approval).
//   - An INHERITANCE of choices company, department (the tree), agent (resolve.go): items can be turned off or locked
//     (forbidden) for everything below; the strictest wins, and nothing below can lift a lock.
//   - A GUARD (guard.go): skills are instructions, never powers. Text that tells an agent to skip an approval is
//     refused, a catalog tool can never be weaker than the facts say, and a choice can only take capabilities away from
//     an agent, never give it one.
//
// Suggested connections are never active: they stay suggestions until a person connects them.
package capkits

import (
	"embed"
	"encoding/json"
	"fmt"
	"io/fs"
	"slices"
	"sort"
	"strings"
	"sync"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/erpprofiles"
	"aiworkforce/backend/internal/roles"
)

//go:embed data/kits/*.json data/catalog/*.json
var files embed.FS

// Locales of the texts of the data.
var Locales = []string{"es", "en", "pt"}

// Kinds of item a kit, a policy or a choice is about.
const (
	KindSkill      = "skill"
	KindTool       = "tool"
	KindConnection = "connection"
)

// Ref names one item: a skill (by name), a tool (by label) or a connection (by catalog id).
type Ref struct {
	Kind string `json:"kind"`
	ID   string `json:"id"`
}

// Key is the stable text of a Ref ("skill:bank-reconciliation").
func (r Ref) Key() string { return r.Kind + ":" + r.ID }

// ParseRef reads a Key.
func ParseRef(s string) (Ref, bool) {
	k, id, ok := strings.Cut(strings.TrimSpace(s), ":")
	r := Ref{Kind: k, ID: id}
	return r, ok && r.Valid()
}

// Valid reports whether the kind is known and the id is a plain name.
func (r Ref) Valid() bool {
	if r.Kind != KindSkill && r.Kind != KindTool && r.Kind != KindConnection {
		return false
	}
	if r.ID == "" || len(r.ID) > 80 {
		return false
	}
	for _, c := range r.ID {
		if !(c >= 'a' && c <= 'z' || c >= '0' && c <= '9' || c == '-' || c == '_' || c == '.') {
			return false
		}
	}
	return true
}

// Workflow is one mandatory workflow of a department and the skills that cover it.
type Workflow struct {
	ID     string            `json:"id"`
	Skills []string          `json:"skills"`
	Role   string            `json:"role,omitempty"` // the role template that carries it ("" = the primary role of the kit)
	I18n   map[string]string `json:"i18n"`
	// Platform: the workflow is a feature of the platform itself (a screen or a setting), not something an agent does.
	Platform bool `json:"platform,omitempty"`
}

// KitConnection is a vendor system a department usually works with and why.
type KitConnection struct {
	Catalog string            `json:"catalog"`
	Why     map[string]string `json:"why"`
}

// Kit is what the agents of one kind of department start with.
type Kit struct {
	Profession string `json:"profession"`
	// Pending: the profession is being added elsewhere; the kit waits for it (it is checked all the same).
	Pending     bool            `json:"pending,omitempty"`
	Role        string          `json:"role,omitempty"` // the primary role when the profession does not exist yet
	Tools       []string        `json:"tools"`
	Workflows   []Workflow      `json:"workflows"`
	ExtraSkills []string        `json:"extra_skills"`
	Connections []KitConnection `json:"connections"`
}

// PrimaryRole is the role template that carries the workflows that name no role.
func (k Kit) PrimaryRole() string {
	if p, ok := roles.ProfessionOf(k.Profession); ok && len(p.Roles) > 0 {
		return p.Roles[0]
	}
	return k.Role
}

// SkillsForRole are the skills of the kit that role carries, in workflow order, without repeats.
func (k Kit) SkillsForRole(role string) []string {
	primary := k.PrimaryRole()
	var out []string
	add := func(s string) {
		if !slices.Contains(out, s) {
			out = append(out, s)
		}
	}
	for _, w := range k.Workflows {
		wr := w.Role
		if wr == "" {
			wr = primary
		}
		if wr == role {
			for _, s := range w.Skills {
				add(s)
			}
		}
	}
	if role == primary {
		for _, s := range k.ExtraSkills {
			add(s)
		}
	}
	return out
}

// AllSkills are every skill of the kit.
func (k Kit) AllSkills() []string {
	var out []string
	for _, w := range k.Workflows {
		for _, s := range w.Skills {
			if !slices.Contains(out, s) {
				out = append(out, s)
			}
		}
	}
	for _, s := range k.ExtraSkills {
		if !slices.Contains(out, s) {
			out = append(out, s)
		}
	}
	return out
}

// WhyFor is the reason a skill is recommended: the workflow it covers, in the language.
func (k Kit) WhyFor(skill, loc string) string {
	for _, w := range k.Workflows {
		if slices.Contains(w.Skills, skill) {
			return w.I18n[Loc(loc)]
		}
	}
	return ""
}

// Text is the words of a catalog entry in one language.
type Text struct {
	Name string `json:"name,omitempty"` // optional: the generic cards (company MCP and database) have a name per language
	What string `json:"what"`
	Data string `json:"data"`
}

// Tool is one tool an entry offers, with its risk class (connections.Class*).
type Tool struct {
	Name string            `json:"name"`
	Risk string            `json:"risk"`
	Desc map[string]string `json:"i18n,omitempty"`
}

// Entry is one profile of the catalog.
type Entry struct {
	ID     string `json:"id"`
	Kind   string `json:"kind"` // erp | crm | itsm | support | hris | esign | procurement | documents | generic
	Name   string `json:"name"`
	Vendor string `json:"vendor"`
	// Transport: mcp (the company's own MCP endpoint, created as a connection), provider (an existing provider of the
	// platform, e.g. the read-only database) or integration (an integration that has its own setup screen).
	Transport   string          `json:"transport"`
	Profile     string          `json:"profile"` // the ERP/CRM profile of internal/erpprofiles ("" = none)
	Provider    string          `json:"provider,omitempty"`
	Integration string          `json:"integration,omitempty"`
	Auth        string          `json:"auth,omitempty"`
	Professions []string        `json:"professions"`
	I18n        map[string]Text `json:"i18n"`
	Tools       []Tool          `json:"tools"`
	// ToolsFromProfile: the tools come from the profile of internal/erpprofiles, classified by the same rule the gateway uses.
	ToolsFromProfile bool `json:"tools_from_profile,omitempty"`
}

// NameIn is the name of the card in a language: vendor systems keep their own name; the generic cards have one per language.
func (e Entry) NameIn(loc string) string {
	if n := e.I18n[Loc(loc)].Name; n != "" {
		return n
	}
	return e.Name
}

// Concrete reports whether the entry points at a real system: a vendor profile, a vendor integration or a vendor API
// with its tools. The company's own MCP and database are generic: the company configures them.
func (e Entry) Concrete() bool { return e.Kind != "generic" && (e.Profile != "" || len(e.Tools) > 0) }

// Loc normalizes a locale to es, en or pt.
func Loc(l string) string {
	l = strings.ToLower(l)
	switch {
	case strings.HasPrefix(l, "en"):
		return "en"
	case strings.HasPrefix(l, "pt"):
		return "pt"
	}
	return "es"
}

var (
	once    sync.Once
	kits    map[string]Kit
	catalog map[string]Entry
	loadErr error
)

func load() {
	kits, catalog = map[string]Kit{}, map[string]Entry{}
	read := func(dir string, each func(raw []byte, name string) error) {
		ents, err := fs.ReadDir(files, dir)
		if err != nil {
			loadErr = err
			return
		}
		for _, e := range ents {
			raw, err := fs.ReadFile(files, dir+"/"+e.Name())
			if err == nil {
				err = each(raw, e.Name())
			}
			if err != nil && loadErr == nil {
				loadErr = fmt.Errorf("capkits: %s/%s: %w", dir, e.Name(), err)
			}
		}
	}
	read("data/kits", func(raw []byte, name string) error {
		var k Kit
		if err := json.Unmarshal(raw, &k); err != nil {
			return err
		}
		if k.Profession+".json" != name {
			return fmt.Errorf("the file name must be the profession")
		}
		kits[k.Profession] = k
		return nil
	})
	read("data/catalog", func(raw []byte, name string) error {
		var e Entry
		if err := json.Unmarshal(raw, &e); err != nil {
			return err
		}
		if e.ID+".json" != name {
			return fmt.Errorf("the file name must be the id")
		}
		if e.ToolsFromProfile {
			e.Tools = profileTools(e.Profile)
		}
		catalog[e.ID] = e
		return nil
	})
}

// profileTools are the tools an ERP or CRM profile expects, each with the class the gateway gives it: reads READ, the
// rest as ClassifyMCPTool reads them (a payment or anything destructive is DESTRUCTIVE, the other writes WRITE).
func profileTools(profile string) []Tool {
	p, ok := erpprofiles.Get(profile)
	if !ok {
		return nil
	}
	var out []Tool
	for _, t := range p.Tools {
		name := t.ID
		if len(t.Aliases) > 0 {
			name = t.Aliases[0]
		}
		risk := connections.ClassRead
		if t.Kind != erpprofiles.Read {
			risk = connections.ClassifyMCPTool(profile, name, "", false)
		}
		out = append(out, Tool{Name: name, Risk: risk})
	}
	return out
}

// LoadError is why the data could not be read ("" when it can); the tests fail on it.
func LoadError() error { once.Do(load); return loadErr }

// KitFor returns the kit of a profession.
func KitFor(profession string) (Kit, bool) {
	once.Do(load)
	k, ok := kits[profession]
	return k, ok
}

// Kits returns every kit, sorted by profession.
func Kits() []Kit {
	once.Do(load)
	out := make([]Kit, 0, len(kits))
	for _, k := range kits {
		out = append(out, k)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Profession < out[j].Profession })
	return out
}

// Catalog returns every profile, sorted by name.
func Catalog() []Entry {
	once.Do(load)
	out := make([]Entry, 0, len(catalog))
	for _, e := range catalog {
		out = append(out, e)
	}
	sort.Slice(out, func(i, j int) bool { return strings.ToLower(out[i].Name) < strings.ToLower(out[j].Name) })
	return out
}

// Get returns one profile.
func Get(id string) (Entry, bool) {
	once.Do(load)
	e, ok := catalog[id]
	return e, ok
}

// Approval says who must look at a call of a tool of this class: nobody (READ), the person is told (DRAFT) or a person
// approves it (WRITE, DESTRUCTIVE: every time, whatever the autonomy).
func Approval(risk string) string {
	switch connections.NormalizeClass(risk) {
	case connections.ClassRead:
		return "none"
	case connections.ClassDraft:
		return "notify"
	case connections.ClassDestructive:
		return "always"
	}
	return "person"
}
