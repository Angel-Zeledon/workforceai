// Package dlp stops sensitive data from leaving through a connector, or coming in from it, by rule. A rule says WHAT to
// look for (IBAN, CLABE, bank card, CURP, RFC, DNI/NIE, social security number, e-mail address, credentials, reserved
// words), in WHICH direction (out to the connector or tool, in from it, or both) and what to do (block the call, or mask
// the value). Rules belong to a department (and apply to its whole branch of the tree), to one connection or to one
// agent. All the rules that apply to a call are added up and, for each kind of data, the strictest one wins: a rule of a
// sub-department can only tighten what the department above set, never loosen it.
//
// The server decides at the gateway, before anything leaves and before anything reaches the agent; the model never sees
// a blocked value. Every blocked call is audited (which rules, what kind of data, never the value) and explained in plain
// Spanish. See scan.go for what the detectors can and cannot see.
package dlp

import (
	"fmt"
	"sort"
	"strings"
	"time"
)

// Directions.
const (
	DirOut  = "out" // arguments sent to a connector or tool
	DirIn   = "in"  // what a connector answers
	DirBoth = "both"
)

// Actions, strictest last.
const (
	ActionMask  = "mask"
	ActionBlock = "block"
)

// Scopes of a rule.
const (
	ScopeOffice     = "office"     // a department and every department below it (General = the whole company)
	ScopeConnection = "connection" // every call through one connection, whoever makes it
	ScopeAgent      = "agent"      // every call of one agent, through any connection
)

// Limits.
const (
	MaxRulesPerTarget = 40
	MaxKeywords       = 30
	MinKeyword        = 3
	MaxKeyword        = 60
	MaxNote           = 300
)

// Rule is one rule.
type Rule struct {
	ID        string    `json:"id"`
	Scope     string    `json:"scope"`
	TargetID  string    `json:"target_id"`
	Direction string    `json:"direction"`
	Detectors []string  `json:"detectors"`
	Keywords  []string  `json:"keywords,omitempty"`
	Action    string    `json:"action"`
	Note      string    `json:"note,omitempty"`
	CreatedBy string    `json:"created_by,omitempty"`
	CreatedAt time.Time `json:"created_at"`
	UpdatedAt time.Time `json:"updated_at"`
	// Origin is who the rule belongs to, in words ("Finanzas", "esta conexión"): filled when the rules of a call are
	// resolved, never stored.
	Origin string `json:"origin,omitempty"`
}

// covers reports whether the rule looks at the direction.
func (r Rule) covers(dir string) bool { return r.Direction == DirBoth || r.Direction == dir }

// Compile adds up the rules that apply to a call in one direction: the strictest action per detector.
func Compile(rules []Rule, dir string) Policy {
	p := Policy{Act: map[string]string{}, RuleIDs: map[string][]string{}}
	kw := map[string]bool{}
	for _, r := range rules {
		if !r.covers(dir) {
			continue
		}
		for _, d := range r.Detectors {
			if d == DetKeywords {
				for _, k := range r.Keywords {
					kw[NormalizeKeyword(k)] = true
				}
				if strictest(p.kwAct, r.Action) == r.Action {
					p.kwAct = r.Action
				}
				p.RuleIDs[d] = append(p.RuleIDs[d], r.ID)
				continue
			}
			if !ValidDetector(d) {
				continue
			}
			if strictest(p.Act[d], r.Action) == r.Action {
				p.Act[d] = r.Action
			}
			p.RuleIDs[d] = append(p.RuleIDs[d], r.ID)
		}
	}
	for k := range kw {
		if k != "" {
			p.Keywords = append(p.Keywords, k)
		}
	}
	sort.Strings(p.Keywords)
	if len(p.Keywords) == 0 {
		p.kwAct = ""
	}
	return p
}

// strictest returns the stricter of two actions ("" = none).
func strictest(a, b string) string {
	rank := func(x string) int {
		switch x {
		case ActionBlock:
			return 2
		case ActionMask:
			return 1
		}
		return 0
	}
	if rank(b) >= rank(a) {
		return b
	}
	return a
}

// Explain is the plain Spanish sentence for a blocked call: what was found, in which direction, through what, and why.
func Explain(res Result, dir, through string, rules []Rule) string {
	var kinds []string
	for _, f := range res.Findings {
		if f.Action != ActionBlock {
			continue
		}
		l := Label(f.Detector)
		if f.Detector == "complex" {
			l = "un contenido demasiado complejo para revisarlo"
		}
		switch {
		case f.Split:
			l += " repartido en varios campos"
		case f.Encoded:
			l += " escondido en un texto codificado"
		case f.InKey:
			l += " en el nombre de un campo"
		}
		kinds = append(kinds, l)
	}
	kinds = uniq(kinds)
	who := originsOf(res, rules)
	to := through
	if to == "" {
		to = "la conexión"
	}
	var b strings.Builder
	if dir == DirIn {
		fmt.Fprintf(&b, "Se detuvo la respuesta de «%s» porque traía %s y una regla de protección de datos", to, joinEs(kinds))
	} else {
		fmt.Fprintf(&b, "Se detuvo la llamada a «%s» porque iba a enviar %s y una regla de protección de datos", to, joinEs(kinds))
	}
	if who != "" {
		fmt.Fprintf(&b, " (%s)", who)
	}
	b.WriteString(" no lo permite. No salió nada. Quita ese dato y vuelve a intentarlo, o pide a quien administra la plataforma o a cumplimiento que revise la regla.")
	if dir == DirIn {
		b.Reset()
		fmt.Fprintf(&b, "Se detuvo la respuesta de «%s» porque traía %s y una regla de protección de datos", to, joinEs(kinds))
		if who != "" {
			fmt.Fprintf(&b, " (%s)", who)
		}
		b.WriteString(" no lo permite. El agente no recibió nada. Pide a quien administra la plataforma o a cumplimiento que revise la regla si hace falta ese dato.")
	}
	return b.String()
}

func originsOf(res Result, rules []Rule) string {
	ids := map[string]bool{}
	for _, f := range res.Findings {
		if f.Action == ActionBlock {
			for _, id := range f.RuleIDs {
				ids[id] = true
			}
		}
	}
	var names []string
	for _, r := range rules {
		if ids[r.ID] && r.Origin != "" {
			names = append(names, "regla de "+r.Origin)
		}
	}
	return strings.Join(uniq(names), ", ")
}

func uniq(in []string) []string {
	seen := map[string]bool{}
	var out []string
	for _, s := range in {
		if !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	sort.Strings(out)
	return out
}

func joinEs(items []string) string {
	switch len(items) {
	case 0:
		return "datos protegidos"
	case 1:
		return items[0]
	}
	return strings.Join(items[:len(items)-1], ", ") + " y " + items[len(items)-1]
}

// BlockedDetectors lists, for the audit, the detectors that blocked (ids, never values).
func (r Result) BlockedDetectors() []string {
	var out []string
	for _, f := range r.Findings {
		if f.Action == ActionBlock {
			out = append(out, f.Detector)
		}
	}
	return uniq(out)
}

// RuleIDs lists every rule that took part in a finding.
func (r Result) RuleIDs() []string {
	var out []string
	for _, f := range r.Findings {
		out = append(out, f.RuleIDs...)
	}
	return uniq(out)
}
