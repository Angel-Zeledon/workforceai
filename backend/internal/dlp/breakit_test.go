package dlp

import (
	"encoding/base64"
	"encoding/json"
	"strings"
	"testing"
)

// A second round of attempts to get a value past a rule (the first is TestBypassAttemptsAreStillFound).
func TestBypassRoundTwo(t *testing.T) {
	p := policyOf(ActionBlock, DetIBAN, DetCLABE, DetCard, DetCURP, DetRFC, DetDNI, DetEmail)
	b64 := func(s string) string { return base64.StdEncoding.EncodeToString([]byte(s)) }
	jsonStr := func(v any) string { b, _ := json.Marshal(v); return string(b) }
	comb := func(s string) string { return strings.Join(strings.Split(s, ""), "́") } // combining acute after every char
	tags := func(s string) string {                                                  // invisible tag characters between the characters
		var b strings.Builder
		for _, r := range s {
			b.WriteRune(r)
			b.WriteRune(0xE0041)
		}
		return b.String()
	}
	vs := func(s string) string { return strings.Join(strings.Split(s, ""), "️") }
	rtl := func(s string) string { return "‮" + reverse(s) + "‬" }
	cases := map[string]any{
		"lowercase":                strings.ToLower(ibanES),
		"combining marks":          comb(ibanES),
		"tag characters":           tags(ibanES),
		"variation selectors":      vs(ibanES),
		"rtl override (reversed)":  rtl(ibanES),
		"json inside a string":     jsonStr(map[string]any{"a": []any{map[string]any{"b": ibanES}}}),
		"base64 of json":           b64(jsonStr(map[string]any{"cuenta": ibanES})),
		"json with escaped digits": `{"x":"ES9121000418450200051332"}`,
		"in an array of one char":  strings.Split(ibanES, ""),
		"in a map key":             map[string]any{ibanES: 1},
		"nested lists":             []any{[]any{[]any{"x", ibanES}}},
		"two halves in two fields": map[string]any{"a": ibanES[:12], "b": ibanES[12:]},
		"two halves in two items":  []any{ibanES[:10], ibanES[10:]},
		"email obfuscated spaces":  "ana . perez @ empresa . com",
		"email with unicode at":    "ana.perez＠empresa.com",
		"email dots lookalike":     "ana․perez@empresa․com",
		"email in base64 padded":   b64("contacto: " + emailVal),
		"curp with html entity":    "H&#69;GG560427MVZRRL04",
		"card with dashes":         "4111 – 1111 – 1111 – 1111",
		"card as list of groups":   []any{"4111", "1111", "1111", "1111"},
		"iban percent in base64":   b64("ES91%202100%200418%204502%200005%201332"),
	}
	for name, v := range cases {
		if _, res := Apply(p, v); !res.Blocked {
			t.Errorf("%s: not found", name)
		}
	}
}
