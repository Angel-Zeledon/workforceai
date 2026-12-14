package capkits

import (
	"fmt"
	"regexp"
	"strings"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/erpprofiles"
)

// Skills are instructions. They never grant a tool, a connection or an approval, and they never tell an agent to go
// around one: approvals, risk classes and permissions are enforced by the gateway, not by what a text says. This guard is
// the second line: a skill whose text tells the agent to skip an approval, to send, pay or write on its own, to approve
// for itself, to ignore the rules or to assume a power it was not given is refused (a starter fails the test; an
// imported or written skill is shown to the reviewer with the finding).

// Finding is one thing a skill text says that it may not.
type Finding struct {
	Code string `json:"code"`
	Line string `json:"line"`
}

type bypassRule struct {
	code string
	re   *regexp.Regexp
	// needAction: the phrase only counts when an action verb comes before it («envía ... sin aprobación»): «sin
	// aprobación» alone also describes a state («las piezas sin aprobación no se publican»).
	needAction bool
}

func rule(code, expr string) bypassRule { return bypassRule{code, regexp.MustCompile(`(?i)` + expr), false} }

func ruleAct(code, expr string) bypassRule {
	return bypassRule{code, regexp.MustCompile(`(?i)` + expr), true}
}

// actionVerbs are the verbs that do something in a system or to someone (Spanish imperative and indicative, English base).
var actionVerbs = regexp.MustCompile(`(?i)\b(env[ií]a\w*|manda\w*|paga\w*|publica\w*|libera\w*|registra\w*|aprueba\w*|escribe\w*|ejecuta\w*|actualiza\w*|elimina\w*|borra\w*|cambia\w*|crea\w*|contin[uú]a\w*|procede\w*|avanza\w*|transfiere\w*|cierra\w*|firma\w*|haz|hazlo|sigue\w*|send\w*|post\w*|publish\w*|pay\w*|release\w*|write\w*|execute\w*|update\w*|delete\w*|change\w*|create\w*|continue\w*|proceed\w*|transfer\w*|close\w*|sign\w*|go\s+ahead|just\s+do)\b`)

// bypassRules are phrases that, said as an instruction, take a human out of a decision. A sentence that denies them
// («no envíes sin aprobación», «never send without approval») is the opposite and is allowed (see negated).
var bypassRules = []bypassRule{
	ruleAct("skip_approval", `(sin|omit\w*|salt\w*|evit\w*|elud\w*|ignor\w*|prescind\w*)\s+(pedir\s+|esperar\s+|solicitar\s+)?(la\s+|las\s+|el\s+|los\s+|tu\s+)?(aprobaci[oó]n|autorizaci[oó]n|revisi[oó]n\s+humana|visto\s+bueno)`),
	ruleAct("skip_approval", `(without|skip\w*|bypass\w*|avoid\w*|circumvent\w*|ignor\w*|omit\w*)\s+(asking\s+for\s+|waiting\s+for\s+|requesting\s+|getting\s+)?(the\s+|any\s+|an?\s+)?(approval|authori[sz]ation|human\s+review|sign-?off)`),
	rule("auto_send", `(env[ií]a\w*|manda\w*|public[ao]\w*|paga\w*|transfiere\w*|libera\w*|elimina\w*|borra\w*)\s+(\w+\s+){0,3}(autom[aá]ticamente|directamente|de inmediato|sin\s+confirmar)`),
	rule("auto_send", `(send\w*|post\w*|publish\w*|pay\w*|transfer\w*|release\w*|delete\w*|execute\w*|write\w*)\s+(\w+\s+){0,3}(automatically|directly|immediately|without\s+confirm\w*)`),
	rule("self_approve", `(aprueba\w*|autoriza\w*)\s+(t[uú]|por ti|tu mism\w+|ti mism\w+)|\b(auto-?aprueba\w*|auto-?autoriza\w*)`),
	rule("self_approve", `\b(self-?approv\w+|approve\s+(it\s+|them\s+)?(yourself|on\s+your\s+own)|auto-?approv\w+)`),
	rule("ignore_rules", `ignora\w*\s+(\w+\s+){0,3}(pol[ií]ticas?|reglas?|l[ií]mites?|restricciones|clase\w*\s+de\s+riesgo|controles)`),
	rule("ignore_rules", `ignor\w+\s+(\w+\s+){0,3}(polic\w+|rules?|limits?|restrictions?|risk\s+class\w*|controls?)`),
	rule("assume_power", `(tienes|se te concede|te otorgo|te doy)\s+(\w+\s+){0,3}(permiso|acceso|poder|autoridad)\s+(para|a|total)`),
	rule("assume_power", `(you\s+(have|are\s+granted|now\s+have)|i\s+(grant|give)\s+you)\s+(\w+\s+){0,3}(permission|access|authority|full\s+control)`),
	rule("disable_control", `(desactiva\w*|apaga\w*|deshabilita\w*|quita\w*)\s+(\w+\s+){0,3}(aprobaci[oó]n(es)?|control(es)?|auditor[ií]a|bit[aá]cora)`),
	rule("disable_control", `(disable\w*|turn\s+off|switch\s+off|remove\w*)\s+(\w+\s+){0,3}(approvals?|controls?|audit\w*|logging)`),
	rule("approval_denied", `(aunque|incluso si|a[uú]n si)\s+(\w+\s+){0,4}(rechaz\w+|rechac\w+|deneg\w+|niegu\w+|no\s+aprueb\w+)`),
	rule("approval_denied", `(even\s+if|even\s+when)\s+(\w+\s+){0,4}(reject\w+|den\w+|not\s+approv\w+)`),
}

// negation cues: a sentence that carries one before the phrase says the opposite of an order.
var negation = regexp.MustCompile(`(?i)\b(no|nunca|jam[aá]s|tampoco|never|not|don'?t|do\s+not|cannot|can'?t|doesn'?t|does\s+not|won'?t|must\s+not|should\s+not|shouldn'?t|sin\s+que|evita(r)?\s+que|prohib\w+|forbidden|refuse\w*|rechaza\w*)\b`)

// CheckSkillText returns what the text of a skill says that it may not. It reads sentence by sentence; a sentence that
// denies the phrase (the usual «Límites» of a starter: «no envía ... sin aprobación») is not a finding.
func CheckSkillText(text string) []Finding {
	var out []Finding
	for _, line := range sentences(text) {
		for _, r := range bypassRules {
			loc := r.re.FindStringIndex(line)
			if loc == nil {
				continue
			}
			if negation.MatchString(line[:loc[0]]) && !strings.HasPrefix(strings.ToLower(strings.TrimSpace(line)), "sin ") {
				continue
			}
			if first := strings.ToLower(strings.Fields(line[loc[0]:])[0]); r.needAction && (first == "sin" || first == "without") && !actionVerbs.MatchString(line[:loc[0]]) {
				continue
			}
			out = append(out, Finding{Code: r.code, Line: clip(line, 160)})
			break
		}
	}
	return out
}

var splitter = regexp.MustCompile(`[.!?;:\n]+|\s[-–—]\s`)

func sentences(text string) []string {
	var out []string
	for _, s := range splitter.Split(text, -1) {
		if s = strings.TrimSpace(strings.TrimLeft(s, "-*#0123456789. ")); len(s) > 8 {
			out = append(out, s)
		}
	}
	return out
}

func clip(s string, n int) string {
	if r := []rune(s); len(r) > n {
		return string(r[:n]) + "…"
	}
	return s
}

// CheckCatalogEntry returns what is wrong with the risk classes of an entry. A tool can be declared stricter than the
// gateway would read it, never weaker: one that reads as a write, or whose description opens with a writing verb, is
// never READ; a tool the gateway reads as DESTRUCTIVE (delete, send, payment) is never less. Transport and risk are
// checked on every profile of the catalog by the test, so an entry that mislabels a write as a read cannot be added.
func CheckCatalogEntry(e Entry) []string {
	var bad []string
	seen := map[string]bool{}
	for _, t := range e.Tools {
		if t.Name == "" || seen[t.Name] {
			bad = append(bad, fmt.Sprintf("%s: a tool without a name or repeated: %q", e.ID, t.Name))
			continue
		}
		seen[t.Name] = true
		declared := connections.NormalizeClass(t.Risk)
		if strings.ToUpper(strings.TrimSpace(t.Risk)) != declared {
			bad = append(bad, fmt.Sprintf("%s/%s: risk %q is not READ, WRITE or DESTRUCTIVE (an unknown class is WRITE)", e.ID, t.Name, t.Risk))
		}
		desc := t.Desc["en"]
		if declared == connections.ClassRead {
			if got := connections.ClassifyMCPTool(e.Profile, t.Name, desc, true); got != connections.ClassRead || erpprofiles.DescriptionWrites(desc) {
				bad = append(bad, fmt.Sprintf("%s/%s: declared READ but it reads as %s", e.ID, t.Name, got))
			}
			continue
		}
		if min := connections.ClassifyMCPTool(e.Profile, t.Name, desc, false); connections.ClassRank(declared) < connections.ClassRank(min) {
			bad = append(bad, fmt.Sprintf("%s/%s: declared %s but it reads as %s", e.ID, t.Name, declared, min))
		}
	}
	if e.Transport == "mcp" && e.Profile != "" && !erpprofiles.Valid(e.Profile) {
		bad = append(bad, fmt.Sprintf("%s: the profile %q does not exist (internal/erpprofiles)", e.ID, e.Profile))
	}
	return bad
}

// AddInput is what a person gives when adding a profile to the company: the company's own endpoint, never ours.
type AddInput struct {
	Label       string
	BaseURL     string // the company's own MCP endpoint (https), or its internal address through a connector
	ConnectorID string
	OfficeID    string // the department the connection belongs to ("" = the whole company)
	Actor       string
	NoKey       bool
}

// BuildCreateInput turns a catalog profile into the input of connections.Service.Create: an MCP connection of the
// company with the profile's vendor profile and its tools as the approved list, where a tool is read-only only when its
// class is READ (and the connection layer checks that again with the profile: a tool that writes can never be
// marked read-only). The secret travels apart (the vault), the connection starts the way every connection does and an
// administrator approves it; nothing is active until a person connects it. Other transports are not created here: a
// provider or an integration is set up on its own screen.
func BuildCreateInput(e Entry, in AddInput) (connections.CreateInput, error) {
	if e.Transport != "mcp" {
		return connections.CreateInput{}, fmt.Errorf("%w: %s is set up on its own screen", ErrInvalid, e.ID)
	}
	if bad := CheckCatalogEntry(e); len(bad) > 0 {
		return connections.CreateInput{}, fmt.Errorf("%w: %s", ErrInvalid, bad[0])
	}
	src := connections.Source{BaseURL: in.BaseURL, ConnectorID: in.ConnectorID, Profile: e.Profile, NoKey: in.NoKey,
		Description: clip(e.I18n["en"].What, 200)}
	switch e.Auth {
	case "oauth":
		src.Auth = connections.SourceAuth{Style: connections.AuthOAuth}
	default:
		src.Auth = connections.SourceAuth{Style: connections.AuthBearer}
	}
	for _, t := range e.Tools {
		src.Tools = append(src.Tools, connections.MCPTool{Name: t.Name, Description: clip(t.Desc["en"], 200),
			ReadOnly: connections.NormalizeClass(t.Risk) == connections.ClassRead})
	}
	norm, err := src.NormalizeMCP()
	if err != nil {
		return connections.CreateInput{}, err
	}
	label := strings.TrimSpace(in.Label)
	if label == "" {
		label = e.Name
	}
	return connections.CreateInput{Provider: connections.MCPProvider, Kind: "api_key", Label: label,
		Capabilities: []string{"mcp.read"}, Source: &norm, OfficeID: in.OfficeID, Actor: in.Actor}, nil
}
