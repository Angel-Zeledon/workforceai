// Package approvalprofiles holds the default approval chain of each kind of department: how that kind of department
// approves today (a finance team: preparer, reviewer, controller; purchasing: requester, budget owner, procurement,
// finance by amount; HR: HR lead and legal for people decisions; legal: contract owner, legal, signatory with powers;
// sales: discount bands; marketing: brand, then legal for claims; IT: change advisory board; operations: shift lead,
// plant manager; direction: area lead, direction, board secretary).
//
// A profile is DATA keyed by profession (internal/roles/professions.go). It is applied once when a department is
// created from its pack (internal/api/department_pack.go): the starting rules of the department (the autonomy level its
// agents start with and "nothing leaves without approval", internal/deptdefaults) and a note with the chain in the
// department's folder, which the leader edits, and its authority rows (Rows: policy.Governance.DeptAuthority), which
// are live: the approvals consult them on top of the company's matrix. It grants nothing and never loosens a rule: a
// profile can only ask for more supervision (the strictest approver of each level wins, so it never lowers the company's
// matrix). The amounts that move an approval up a step start at StartMiddle and StartTop of the company's currency and
// are edited in «Mi departamento» › Reglas.
package approvalprofiles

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

	"aiworkforce/backend/internal/policy"
	"aiworkforce/backend/internal/roles"
)

//go:embed profiles/*.json
var files embed.FS

// Schema is the schema of profiles/*.json.
const Schema = "aiw.approval_profile/1"

// Locales of the texts of a profile.
var Locales = []string{"es", "en", "pt"}

// What a step does.
const (
	KindPrepare = "prepare"
	KindReview  = "review"
	KindApprove = "approve"
	KindSign    = "sign"
)

var kinds = []string{KindPrepare, KindReview, KindApprove, KindSign}

// Band says from which amount (or risk) a step applies, relative to the company's own thresholds.
const (
	BandAny    = "any"
	BandMiddle = "middle" // above the first threshold of the company
	BandTop    = "top"    // above the highest threshold of the company
)

var bands = []string{BandAny, BandMiddle, BandTop}

// ApproverPosition is a position the company names in its rules (controller, signatory with powers): the profile cannot
// know who holds it.
const ApproverPosition = "position"

// StepText is the words of a step in one language.
type StepText struct {
	Label string `json:"label"`
	Note  string `json:"note"`
}

// Step is one step of the chain.
type Step struct {
	ID   string `json:"id"`
	Kind string `json:"kind"`
	// Approver is who decides: a business approver of internal/policy (dept_lead, budget_owner, parent_lead,
	// direction), "position" (the company names it) or "" (nobody decides: the step is the preparation).
	Approver string `json:"approver"`
	Band     string `json:"band"`
	// Amount: the step is also an approval by amount in the department's authority rows (Rows).
	Amount     bool                `json:"amount,omitempty"`
	Commitment string              `json:"commitment,omitempty"`
	Consult    []string            `json:"consult,omitempty"` // the kinds of department consulted (legal, accounting)
	I18n       map[string]StepText `json:"i18n"`
}

// Defaults are the starting rules of the department (internal/deptdefaults).
type Defaults struct {
	DefaultLevel  string `json:"default_level"`
	NothingLeaves bool   `json:"nothing_leaves"`
}

// Profile is the approval chain of one kind of department.
type Profile struct {
	Schema     string            `json:"schema"`
	Profession string            `json:"profession"`
	Version    string            `json:"version"`
	Defaults   Defaults          `json:"defaults"`
	Summary    map[string]string `json:"summary"`
	Steps      []Step            `json:"steps"`
}

var (
	once    sync.Once
	all     map[string]Profile
	loadErr error
)

func validate(p Profile) error {
	if p.Schema != Schema || p.Version == "" {
		return fmt.Errorf("%s: schema and version", p.Profession)
	}
	if _, ok := roles.ProfessionOf(p.Profession); !ok {
		return fmt.Errorf("%s: unknown profession", p.Profession)
	}
	if p.Defaults.DefaultLevel != "" && roles.AutonomyRank(p.Defaults.DefaultLevel) == 0 {
		return fmt.Errorf("%s: unknown autonomy level %q", p.Profession, p.Defaults.DefaultLevel)
	}
	for _, l := range Locales {
		if strings.TrimSpace(p.Summary[l]) == "" {
			return fmt.Errorf("%s: no %s summary", p.Profession, l)
		}
	}
	if len(p.Steps) < 3 {
		return fmt.Errorf("%s: a chain has at least three steps (prepare, review or approve, and a last decision)", p.Profession)
	}
	seen := map[string]bool{}
	decides, amounts := false, 0
	for i, s := range p.Steps {
		if s.ID == "" || seen[s.ID] {
			return fmt.Errorf("%s: step %d: id empty or repeated", p.Profession, i)
		}
		seen[s.ID] = true
		if !slices.Contains(kinds, s.Kind) || !slices.Contains(bands, s.Band) {
			return fmt.Errorf("%s: step %s: kind or band", p.Profession, s.ID)
		}
		switch policy.ApproverKind(s.Approver) {
		case "":
			if s.Kind != KindPrepare && s.Kind != KindReview {
				return fmt.Errorf("%s: step %s: a step that approves or signs names who", p.Profession, s.ID)
			}
		case policy.ApproverDirection, policy.ApproverBudgetOwner, policy.ApproverDeptLead, policy.ApproverParentLead:
		default:
			if s.Approver != ApproverPosition {
				return fmt.Errorf("%s: step %s: unknown approver %q", p.Profession, s.ID, s.Approver)
			}
		}
		if s.Commitment != "" && !slices.Contains(policy.Commitments, s.Commitment) {
			return fmt.Errorf("%s: step %s: unknown commitment %q", p.Profession, s.ID, s.Commitment)
		}
		for _, c := range s.Consult {
			if _, ok := roles.ProfessionOf(c); !ok {
				return fmt.Errorf("%s: step %s: consults an unknown department kind %q", p.Profession, s.ID, c)
			}
		}
		for _, l := range Locales {
			if strings.TrimSpace(s.I18n[l].Label) == "" || strings.TrimSpace(s.I18n[l].Note) == "" {
				return fmt.Errorf("%s: step %s: no %s text", p.Profession, s.ID, l)
			}
		}
		decides = decides || s.Kind == KindApprove || s.Kind == KindSign
		if s.Amount {
			if s.Approver == "" || s.Approver == ApproverPosition {
				return fmt.Errorf("%s: step %s: an approval by amount names a business approver, not a position", p.Profession, s.ID)
			}
			if amounts == 0 && s.Band != BandAny {
				return fmt.Errorf("%s: step %s: the first approval by amount applies to every amount (a lower amount would have nobody)", p.Profession, s.ID)
			}
			amounts++
		}
	}
	if amounts > 9 {
		return fmt.Errorf("%s: too many approvals by amount", p.Profession)
	}
	if p.Steps[0].Kind != KindPrepare {
		return fmt.Errorf("%s: the chain starts with the preparation", p.Profession)
	}
	if !decides {
		return fmt.Errorf("%s: no step approves", p.Profession)
	}
	return nil
}

func load() {
	all = map[string]Profile{}
	entries, err := fs.ReadDir(files, "profiles")
	if err != nil {
		loadErr = err
		return
	}
	for _, e := range entries {
		raw, err := files.ReadFile(path.Join("profiles", e.Name()))
		if err != nil {
			loadErr = err
			return
		}
		var p Profile
		if err := json.Unmarshal(raw, &p); err != nil {
			loadErr = fmt.Errorf("%s: %w", e.Name(), err)
			return
		}
		if p.Profession+".json" != e.Name() {
			loadErr = fmt.Errorf("%s: profession %q does not match the file name", e.Name(), p.Profession)
			return
		}
		if err := validate(p); err != nil {
			loadErr = err
			return
		}
		all[p.Profession] = p
	}
}

func ensure() {
	once.Do(load)
	if loadErr != nil {
		panic("approvalprofiles: invalid builtin profile: " + loadErr.Error()) // embedded data: a bad file is a build bug
	}
}

// For returns the profile of a kind of department (false when it has none).
func For(profession string) (Profile, bool) {
	ensure()
	p, ok := all[profession]
	return p, ok
}

// Keys lists the kinds of department that have a profile, sorted.
func Keys() []string {
	ensure()
	out := make([]string, 0, len(all))
	for k := range all {
		out = append(out, k)
	}
	sort.Strings(out)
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

// Note is the file left in the department's folder with its chain: the leader edits it and the company's rules
// (internal/policy) are what is enforced.
func (p Profile) Note(loc string) (name, body string) {
	l := Locale(loc)
	head := map[string][3]string{
		"es": {"Cadena de aprobación", "Así aprueba este departamento. Es un punto de partida que copia cómo suele firmarse este trabajo: edítalo a tu forma de trabajar. Lo que se exige de verdad son las reglas de la empresa y del departamento; esto no concede ningún permiso.", "Cuándo"},
		"en": {"Approval chain", "This is how this department approves. It is a starting point that copies how this kind of work is usually signed off: edit it to your way of working. What is actually enforced is the company's and the department's rules; this grants no permission.", "When"},
		"pt": {"Cadeia de aprovação", "É assim que este departamento aprova. É um ponto de partida que copia como esse trabalho costuma ser assinado: edite-o ao seu jeito de trabalhar. O que é de fato exigido são as regras da empresa e do departamento; isto não concede nenhuma permissão.", "Quando"},
	}[l]
	when := map[string]map[string]string{
		"es": {BandAny: "siempre", BandMiddle: "cuando el monto o el riesgo pasa el primer tope de la empresa", BandTop: "cuando pasa el tope más alto de la empresa"},
		"en": {BandAny: "always", BandMiddle: "when the amount or risk passes the company's first threshold", BandTop: "when it passes the company's highest threshold"},
		"pt": {BandAny: "sempre", BandMiddle: "quando o valor ou o risco passa do primeiro limite da empresa", BandTop: "quando passa do limite mais alto da empresa"},
	}[l]
	var b strings.Builder
	b.WriteString("# " + head[0] + "\n\n" + head[1] + "\n\n" + p.Summary[l] + "\n")
	for i, s := range p.Steps {
		t := s.I18n[l]
		fmt.Fprintf(&b, "\n## %d. %s\n%s: %s.\n\n%s\n", i+1, t.Label, head[2], when[s.Band], t.Note)
	}
	return head[0] + ".md", b.String()
}

// The starting thresholds of the bands, in the company's currency. They are a starting point the direction or the leader
// edits in «Mi departamento» › Reglas (the company's real thresholds are its own); the company's matrix still wins
// wherever it is stricter.
const (
	StartMiddle = 5000.0
	StartTop    = 50000.0
)

// Rows are the authority rows the profile gives a department (policy.Governance.DeptAuthority): one level per step that
// asks a business approver for an amount (Step.Amount), in the order of the chain, each from its band's threshold up.
// Steps that name a position (the company says who holds it) are left out: the company's matrix names those.
func (p Profile) Rows(currency string) []policy.AuthorityRow {
	cur := policy.NormalizeCurrency(currency)
	var out []policy.AuthorityRow
	for _, s := range p.Steps {
		if !s.Amount {
			continue
		}
		r := policy.AuthorityRow{Commitment: policy.AuthAny, Currency: cur, Unlimited: true, Level: len(out) + 1,
			Approver: policy.Approver{Kind: policy.ApproverKind(s.Approver)}, Label: s.I18n["es"].Label}
		switch s.Band {
		case BandMiddle:
			r.Min = StartMiddle
		case BandTop:
			r.Min = StartTop
		}
		out = append(out, r)
	}
	return out
}
