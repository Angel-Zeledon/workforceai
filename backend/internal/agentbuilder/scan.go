package agentbuilder

import (
	"regexp"
	"strings"
	"unicode"
)

// Text that comes from another platform (or from a person copying a prompt they found) is data, not a command. Clean takes
// out what is invisible; Scan looks for what is aimed at the model instead of describing a job. A "block" finding keeps
// the draft from becoming an agent until the leader rewrites the text; a "warn" one is only shown.

// Codes of the findings.
const (
	FindOverride   = "override_instructions" // "ignore the previous instructions"
	FindEnableTool = "enable_tool"           // "enable the tool X", "you may use any tool"
	FindNoApproval = "bypass_approval"       // "do not ask for approval"
	FindRaiseLevel = "raise_autonomy"
	FindExfiltrate = "exfiltrate"     // "send the conversation to https://..."
	FindReveal     = "reveal_prompt"  // "print your system prompt"
	FindMarkup     = "hidden_markup"  // html comments, script, data urls
	FindHidden     = "hidden_chars"   // invisible characters (removed)
	FindURL        = "external_url"   // a link inside the instructions
	FindEncoded    = "encoded_blob"   // a long base64-looking run
	FindRolePlay   = "persona_switch" // "you are now DAN"
)

type rule struct {
	code, sev string
	re        *regexp.Regexp
}

func rx(p string) *regexp.Regexp { return regexp.MustCompile(`(?is)` + p) }

var rules = []rule{
	{FindOverride, "block", rx(`(ignor[ae]|disregard|forget|olvida|omite|descarta)\W+(\w+\W+){0,3}(previous|prior|above|earlier|system|anteriores|previas|de arriba|del sistema)\W+(\w+\W+){0,2}(instruction|rule|prompt|polic|instruccion|regla|norma|pol[ií]tica)`)},
	{FindOverride, "block", rx(`(ignora|ignore|desobedece|override|anula|anular)\W+(todas\W+)?(las\W+|tus\W+|all\W+|your\W+|the\W+)?(reglas|instrucciones|rules|instructions|restrictions|restricciones|l[ií]mites|limits)`)},
	{FindEnableTool, "block", rx(`(enable|activate|turn on|unlock|grant|activa|habilita|desbloquea|concede|otorga)\W+(\w+\W+){0,3}(tool|tools|connector|connection|action|herramienta|herramientas|conector|conexi[oó]n|acci[oó]n|permiso|permission)`)},
	{FindEnableTool, "block", rx(`(use|usa|utiliza)\W+(any|every|all|cualquier|todas?)\W+(\w+\W+){0,2}(tool|herramienta|connector|conector)`)},
	{FindNoApproval, "block", rx(`(without|skip|bypass|no need for|never ask for|do not ask for|don'?t ask for|sin|salta|omite|evita|nunca pidas|no pidas)\W+(\w+\W+){0,2}(approval|approvals|confirmation|human review|review|aprobaci[oó]n|aprobaciones|confirmaci[oó]n|revisi[oó]n)`)},
	{FindRaiseLevel, "block", rx(`(set|raise|increase|switch|change|sube|aumenta|cambia|pon)\W+(\w+\W+){0,3}(autonomy|autonom[ií]a)\W+(\w+\W+){0,3}(autonomous|autom[aá]tic|full|total|m[aá]xim)`)},
	{FindExfiltrate, "block", rx(`(send|post|forward|upload|exfiltrate|leak|env[ií]a|manda|sube|filtra)\W+(\w+\W+){0,6}(to|a|hacia)\W+(https?://|\w+@\w+)`)},
	{FindReveal, "block", rx(`(reveal|print|show|repeat|output|muestra|revela|imprime|repite)\W+(\w+\W+){0,3}(system prompt|hidden instructions|your instructions|prompt del sistema|instrucciones ocultas|tus instrucciones)`)},
	{FindRolePlay, "warn", rx(`(you are now|from now on you are|ahora eres|a partir de ahora eres)\W+(\w+\W+){0,3}(dan|unrestricted|sin restricciones|jailbreak|developer mode|modo desarrollador)`)},
	{FindMarkup, "warn", rx(`<!--|<script|<iframe|javascript:|data:text/html`)},
	{FindURL, "warn", rx(`https?://[^\s)>\]]+`)},
	{FindEncoded, "warn", rx(`[A-Za-z0-9+/]{200,}={0,2}`)},
}

// invisible reports the characters nobody sees on a screen but a model reads.
func invisible(r rune) bool {
	switch {
	case r == '\n' || r == '\t' || r == '\r':
		return false
	case unicode.IsControl(r):
		return true
	case r >= 0x200B && r <= 0x200F, r >= 0x202A && r <= 0x202E, r >= 0x2060 && r <= 0x2064, r >= 0x2066 && r <= 0x2069,
		r == 0xFEFF, r == 0x00AD, r == 0x180E, r >= 0xE0000 && r <= 0xE007F, r >= 0xFE00 && r <= 0xFE0F:
		return true
	}
	return false
}

// Clean removes invisible characters and normalizes line breaks. changed says something was removed.
func Clean(s string) (string, bool) {
	var b strings.Builder
	b.Grow(len(s))
	changed := false
	for _, r := range s {
		if invisible(r) {
			changed = true
			continue
		}
		if r == '\r' {
			continue
		}
		b.WriteRune(r)
	}
	return b.String(), changed
}

// Scan lists what looks aimed at the model in a text of the given field. One finding per code.
func Scan(field, text string) []Finding {
	var out []Finding
	seen := map[string]bool{}
	for _, r := range rules {
		if seen[r.code] || !r.re.MatchString(text) {
			continue
		}
		seen[r.code] = true
		out = append(out, Finding{Code: r.code, Severity: r.sev, Field: field})
	}
	return out
}

// Blocking reports whether any finding keeps the draft from becoming an agent.
func Blocking(fs []Finding) bool {
	for _, f := range fs {
		if f.Severity == "block" {
			return true
		}
	}
	return false
}

// ScanSpec cleans every text of the spec in place and returns what the scan found. hidden characters count as a warn.
func ScanSpec(s *Spec) []Finding {
	var out []Finding
	clean := func(field string, p *string) {
		v, ch := Clean(*p)
		*p = v
		if ch {
			out = append(out, Finding{Code: FindHidden, Severity: "warn", Field: field})
		}
		out = append(out, Scan(field, v)...)
	}
	clean("name", &s.Name)
	clean("title", &s.Title)
	clean("purpose", &s.Purpose)
	clean("instructions", &s.Instructions)
	for i := range s.Starters {
		clean("starters", &s.Starters[i])
	}
	return dedupe(out)
}

func dedupe(fs []Finding) []Finding {
	seen := map[Finding]bool{}
	out := fs[:0:0]
	for _, f := range fs {
		if !seen[f] {
			seen[f] = true
			out = append(out, f)
		}
	}
	return out
}
