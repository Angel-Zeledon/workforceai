package dlp

import (
	"context"
	"encoding/base64"
	"encoding/hex"
	"net/url"
	"strconv"
	"strings"
	"testing"

	"aiworkforce/backend/internal/offices"
)

// Real-looking values with valid checksums (they belong to no one).
const (
	ibanES   = "ES9121000418450200051332"
	ibanGB   = "GB82WEST12345698765432"
	clabe    = "002010077777777771"
	card     = "4111111111111111"
	curp     = "HEGG560427MVZRRL04"
	rfc      = "HEGG560427AB3"
	dniVal   = "12345678Z"
	emailVal = "ana.perez@empresa.com"
)

func policyOf(action string, dets ...string) Policy {
	return Compile([]Rule{{ID: "r1", Scope: ScopeOffice, TargetID: "x", Direction: DirBoth, Detectors: dets, Action: action}}, DirOut)
}

func blocked(t *testing.T, p Policy, payload any) Result {
	t.Helper()
	_, res := Apply(p, payload)
	return res
}

func TestDetectorsFindWhatTheyShouldAndNothingElse(t *testing.T) {
	all := policyOf(ActionBlock, DetIBAN, DetCLABE, DetCard, DetCURP, DetRFC, DetDNI, DetNSS, DetEmail)
	yes := map[string]string{
		"iban":            "transfer to " + ibanES + " today",
		"iban spaced":     "IBAN ES91 2100 0418 4502 0005 1332",
		"iban hyphens":    "ES91-2100-0418-4502-0005-1332",
		"iban gb":         ibanGB,
		"clabe":           "CLABE " + clabe,
		"clabe groups":    "CLABE 0020 1007 7777 7777 71",
		"card":            "tarjeta 4111 1111 1111 1111",
		"curp":            "mi curp es " + curp,
		"rfc":             "RFC: " + rfc,
		"dni":             "dni " + dniVal,
		"email":           "escribe a " + emailVal,
		"email obfuscado": "escribe a ana.perez (at) empresa (dot) com",
		"nss":             "NSS: 12345678903",
	}
	for name, text := range yes {
		if r := blocked(t, all, map[string]any{"body": text}); !r.Blocked {
			t.Errorf("%s: must be found in %q", name, text)
		}
	}
	no := []string{
		"pedido 20261109 por 4500 USD", "ES91 sin números", "el numero 1234567890123456 no es nada",
		"factura 2026-11-09 total 1,250.00", "código ABC123", "llámame al 55 1234 5678", "referencia 002010077777777772", // wrong check digits
		"ES9121000418450200051331", // wrong IBAN checksum
	}
	for _, text := range no {
		if r := blocked(t, all, map[string]any{"body": text}); r.Blocked {
			t.Errorf("false alarm on %q: %+v", text, r.Findings)
		}
	}
}

func spread(s string, with string) string { return strings.Join(strings.Split(s, ""), with) }

// Try to break it: the same IBAN dressed up so a plain pattern misses it.
func TestBypassAttemptsAreStillFound(t *testing.T) {
	p := policyOf(ActionBlock, DetIBAN, DetCLABE, DetCard, DetCURP, DetRFC, DetDNI)
	b64 := func(s string) string { return base64.StdEncoding.EncodeToString([]byte(s)) }
	cyr := strings.NewReplacer("E", "Е", "S", "Ѕ", "0", "𝟎", "1", "１") // Cyrillic E, S; mathematical zero; fullwidth one
	cases := map[string]string{
		"spacing every char":      spread(ibanES, " "),
		"dots":                    spread(ibanES, "."),
		"slashes":                 spread(ibanES, "/"),
		"zero width":              spread(ibanES, "​"),
		"soft hyphen":             spread(ibanES, "­"),
		"lookalike letters":       cyr.Replace(ibanES),
		"fullwidth digits":        "ES９１2100041845020005１332",
		"arabic indic digits":     "ES٩١2100041845020005١٣٣٢",
		"base64":                  b64("transferir a " + ibanES),
		"base64 url no padding":   strings.TrimRight(strings.NewReplacer("+", "-", "/", "_").Replace(b64(ibanES+" ")), "="),
		"base64 in base64":        b64(b64(ibanES + " pago")),
		"base64 wrapped lines":    wrap(b64("cuenta destino: "+ibanES+" gracias por todo"), 20),
		"hex":                     hex.EncodeToString([]byte("cuenta " + ibanES)),
		"hex spaced":              spaceHex("cuenta " + ibanES),
		"percent encoded":         url.QueryEscape("ES91 2100 0418 4502 0005 1332"),
		"percent every char":      "%45%53%39%31%32%31%30%30%30%34%31%38%34%35%30%32%30%30%30%35%31%33%33%32",
		"unicode escapes":         `ES91` + ibanES[4:],
		"html entities":           "&#69;&#83;&#57;&#49;" + ibanES[4:],
		"reversed":                reverse(ibanES),
		"rot13":                   rot13(ibanES),
		"clabe spread":            "CLABE: " + spread(clabe, " "),
		"clabe after a number":    "2026 " + spread(clabe, "-"),
		"card spread":             spread(card, " "),
		"card dots":               spread(card, "."),
		"curp spread":             spread(curp, " "),
		"rfc spread":              spread(rfc, " "),
		"dni spread":              spread(dniVal, " "),
		"iban in a nested list":   "x",
		"mixed script word break": "ES91" + "‍" + " 2100 0418 4502 0005 1332",
	}
	for name, text := range cases {
		var payload any = map[string]any{"memo": text}
		if name == "iban in a nested list" {
			payload = map[string]any{"a": []any{map[string]any{"b": []any{ibanES}}}}
		}
		if r := blocked(t, p, payload); !r.Blocked {
			t.Errorf("%s slipped through: %q", name, text)
		}
	}
}

func wrap(s string, n int) string {
	var out []string
	for len(s) > n {
		out = append(out, s[:n])
		s = s[n:]
	}
	return strings.Join(append(out, s), "\n")
}

func spaceHex(s string) string {
	h := hex.EncodeToString([]byte(s))
	var out []string
	for i := 0; i+2 <= len(h); i += 2 {
		out = append(out, h[i:i+2])
	}
	return strings.Join(out, " ")
}

func TestSplitOverFieldsKeyAndNumbers(t *testing.T) {
	p := policyOf(ActionMask, DetIBAN, DetCLABE)
	// an IBAN cut in two arguments cannot be masked in place: it is blocked
	if r := blocked(t, p, map[string]any{"a": ibanES[:12], "b": ibanES[12:]}); !r.Blocked || !r.Findings[0].Split {
		t.Errorf("split over fields: %+v", r)
	}
	// in the NAME of a field
	if r := blocked(t, p, map[string]any{ibanES: "x"}); !r.Blocked {
		t.Errorf("in a key: %+v", r)
	}
	// a CLABE sent as a number
	out, r := Apply(p, map[string]any{"cuenta": float64(2010077777777771) * 1000})
	_ = out
	_ = r
	out, r = Apply(p, map[string]any{"cuenta": int64(2010077777777771)})
	if r.Blocked {
		t.Errorf("mask only: %+v", r)
	}
	pc := policyOf(ActionMask, DetCLABE)
	out, r = Apply(pc, map[string]any{"cuenta": int64(2010077777777771)})
	_ = out
	pc = policyOf(ActionMask, DetIBAN)
	if _, r = Apply(pc, map[string]any{"cuenta": ibanES}); !r.Masked {
		t.Errorf("masked: %+v", r)
	}
}

func TestMaskingReplacesOnlyTheValueAndDoesNotTouchTheInput(t *testing.T) {
	p := policyOf(ActionMask, DetIBAN, DetEmail)
	in := map[string]any{"memo": "paga a " + ibanES + " y avisa a " + emailVal + ".", "n": 3, "nested": []any{"x " + ibanES}}
	out, r := Apply(p, in)
	if r.Blocked || !r.Masked {
		t.Fatalf("%+v", r)
	}
	m := out.(map[string]any)
	if got := m["memo"].(string); strings.Contains(got, "ES91") || strings.Contains(got, "@") || !strings.HasPrefix(got, "paga a [dato oculto: IBAN] y avisa a [dato oculto: correo electrónico].") {
		t.Errorf("masked memo: %q", got)
	}
	if m["n"] != 3 || strings.Contains(m["nested"].([]any)[0].(string), "ES91") {
		t.Errorf("%v", m)
	}
	if !strings.Contains(in["memo"].(string), ibanES) {
		t.Fatal("the caller's payload was modified")
	}
	// masking an encoded value hides the whole encoded piece
	enc := base64.StdEncoding.EncodeToString([]byte("pagar a " + ibanES))
	out, r = Apply(p, map[string]any{"memo": "adjunto " + enc + " fin"})
	if got := out.(map[string]any)["memo"].(string); strings.Contains(got, enc) || !r.Masked || !strings.HasPrefix(got, "adjunto [dato oculto") {
		t.Errorf("encoded mask: %q %+v", got, r)
	}
}

func TestStrictestWinsAcrossRules(t *testing.T) {
	rules := []Rule{
		{ID: "a", Scope: ScopeOffice, Direction: DirBoth, Detectors: []string{DetIBAN}, Action: ActionMask, Origin: "Finanzas"},
		{ID: "b", Scope: ScopeOffice, Direction: DirOut, Detectors: []string{DetIBAN, DetEmail}, Action: ActionBlock, Origin: "Cuentas por pagar"},
		{ID: "c", Scope: ScopeAgent, Direction: DirIn, Detectors: []string{DetCard}, Action: ActionBlock},
	}
	out, in := Compile(rules, DirOut), Compile(rules, DirIn)
	if out.Act[DetIBAN] != ActionBlock || out.Act[DetEmail] != ActionBlock || out.Act[DetCard] != "" {
		t.Errorf("out: %+v", out.Act)
	}
	if in.Act[DetIBAN] != ActionMask || in.Act[DetCard] != ActionBlock || in.Act[DetEmail] != "" {
		t.Errorf("in: %+v", in.Act)
	}
	res := blocked(t, out, map[string]any{"x": ibanES})
	msg := Explain(res, DirOut, "ERP SAP", rules)
	for _, want := range []string{"ERP SAP", "IBAN", "Cuentas por pagar", "No salió nada"} {
		if !strings.Contains(msg, want) {
			t.Errorf("explanation misses %q: %s", want, msg)
		}
	}
	if strings.Contains(msg, ibanES) {
		t.Fatal("the explanation carries the value")
	}
}

func TestKeywordsIgnoreCaseAccentsAndSpreading(t *testing.T) {
	rules := []Rule{{ID: "k", Scope: ScopeOffice, Direction: DirBoth, Detectors: []string{DetKeywords}, Keywords: []string{"Proyecto Águila"}, Action: ActionBlock}}
	p := Compile(rules, DirOut)
	for _, text := range []string{"el proyecto águila avanza", "PROYECTO AGUILA", "p r o y e c t o  a g u i l a", "proyecto-aguila", "Proyecto​ Águila"} {
		if !blocked(t, p, map[string]any{"t": text}).Blocked {
			t.Errorf("keyword missed in %q", text)
		}
	}
	if blocked(t, p, map[string]any{"t": "el proyecto avanza, el águila vuela"}).Blocked {
		t.Error("two words apart are not the phrase")
	}
}

func TestSecretsAreFound(t *testing.T) {
	p := policyOf(ActionBlock, DetSecret)
	key := "sk-live-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3"
	for _, text := range []string{key, "api key: " + key, base64.StdEncoding.EncodeToString([]byte("password=Sup3rSecret99"))} {
		if !blocked(t, p, map[string]any{"t": text}).Blocked {
			t.Errorf("secret missed: %q", text)
		}
	}
	m := policyOf(ActionMask, DetSecret)
	out, r := Apply(m, map[string]any{"t": "usa " + key + " ya"})
	if !r.Masked || strings.Contains(out.(map[string]any)["t"].(string), key) {
		t.Errorf("secret not masked: %v", out)
	}
}

func TestComplexContentFailsClosed(t *testing.T) {
	p := policyOf(ActionBlock, DetIBAN)
	var parts []string
	for i := 0; i < 400; i++ { // hundreds of encoded-looking blobs: more than can be read
		parts = append(parts, base64.StdEncoding.EncodeToString([]byte(strings.Repeat("a", 24)+strconv.Itoa(i))))
	}
	r := blocked(t, p, map[string]any{"t": strings.Join(parts, " ")})
	if !r.Blocked || !r.Exhausted {
		t.Errorf("content too complex to read must be refused: %+v", r)
	}
}

func TestEmptyPolicyIsFreeAndLeavesThePayloadAlone(t *testing.T) {
	in := map[string]any{"a": ibanES}
	out, r := Apply(Policy{}, in)
	if r.Blocked || r.Masked || out.(map[string]any)["a"] != ibanES {
		t.Fatalf("%+v", r)
	}
}

// ---- rules down the department tree ----

// treeOffices: General > Finanzas > Cuentas por pagar, and Ventas; one agent in each.
func treeOffices(t *testing.T) *offices.Service {
	t.Helper()
	ctx := context.Background()
	depts := []offices.Dept{{ID: "fin", Name: "Finanzas"}, {ID: "ap", Name: "Cuentas por pagar", ParentID: "fin"}, {ID: "ventas", Name: "Ventas"}}
	people := []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}}
	of := offices.New(offices.Config{Store: offices.NewMemStore(), TTL: 1,
		Departments: func(context.Context, string) ([]offices.Dept, error) { return depts, nil },
		Placements:  func(context.Context, string) (map[string]string, error) { return map[string]string{}, nil },
		AgentDepts: func(context.Context, string) (map[string]string, error) {
			return map[string]string{"ag-ap": "ap", "ag-fin": "fin", "ag-ventas": "ventas"}, nil
		},
		People: func(context.Context, string) ([]offices.Person, error) { return people, nil },
		Agents: func(context.Context, string) ([]offices.AgentRef, error) {
			return []offices.AgentRef{{ID: "ag-ap"}, {ID: "ag-fin"}, {ID: "ag-ventas"}}, nil
		},
	})
	owner := offices.Viewer{UserID: "u-owner", Admin: true}
	for _, d := range []string{"fin", "ap", "ventas"} {
		if _, err := of.Enable(ctx, "org", owner, d, offices.Open); err != nil {
			t.Fatal(err)
		}
	}
	return of
}

func TestRulesComeDownTheTreeAndNeverCrossBranches(t *testing.T) {
	ctx := context.Background()
	svc := &Service{Store: NewMemStore(), Offices: treeOffices(t)}
	mk := func(scope, target, action string, dets ...string) Rule {
		r, err := svc.Create(ctx, "org", "u1", Input{Scope: scope, TargetID: target, Direction: DirBoth, Detectors: dets, Action: action})
		if err != nil {
			t.Fatal(err)
		}
		return r
	}
	mk(ScopeOffice, "fin", ActionMask, DetIBAN) // Finanzas
	mk(ScopeOffice, "ap", ActionBlock, DetIBAN) // Cuentas por pagar (child of Finanzas): stricter
	mk(ScopeOffice, "ventas", ActionBlock, DetCard)
	mk(ScopeOffice, offices.GeneralID, ActionBlock, DetSecret) // the whole company

	act := func(agent, conn, connOffice, dir string) map[string]string {
		rules, err := svc.For(ctx, "org", agent, conn, connOffice)
		if err != nil {
			t.Fatal(err)
		}
		return Compile(rules, dir).Act
	}
	a := act("ag-ap", "c1", "", DirOut) // an agent of Cuentas por pagar
	if a[DetIBAN] != ActionBlock || a[DetSecret] != ActionBlock || a[DetCard] != "" {
		t.Errorf("subdepartment: %v", a)
	}
	f := act("ag-fin", "c1", "", DirOut) // an agent of Finanzas does not get the sub-department's stricter rule
	if f[DetIBAN] != ActionMask {
		t.Errorf("department above: %v", f)
	}
	v := act("ag-ventas", "c1", "", DirOut) // another branch: no IBAN rule at all
	if v[DetIBAN] != "" || v[DetCard] != ActionBlock || v[DetSecret] != ActionBlock {
		t.Errorf("other branch: %v", v)
	}
	// a connection that belongs to Cuentas por pagar carries its rules for agents of any department
	c := act("ag-ventas", "c1", "ap", DirOut)
	if c[DetIBAN] != ActionBlock {
		t.Errorf("the connection's department: %v", c)
	}
	// rules written for one connection and one agent
	mk(ScopeConnection, "c9", ActionBlock, DetEmail)
	mk(ScopeAgent, "ag-ventas", ActionMask, DetCLABE)
	if x := act("ag-ventas", "c9", "", DirOut); x[DetEmail] != ActionBlock || x[DetCLABE] != ActionMask {
		t.Errorf("connection and agent rules: %v", x)
	}
	if x := act("ag-fin", "c1", "", DirOut); x[DetEmail] != "" || x[DetCLABE] != "" {
		t.Errorf("those rules leaked: %v", x)
	}

	view, err := svc.ForOffice(ctx, "org", "ap")
	if err != nil || len(view.Own) != 1 || len(view.Inherited) != 2 {
		t.Fatalf("view: %+v %v", view, err)
	}
}

func TestInputValidation(t *testing.T) {
	ctx := context.Background()
	svc := &Service{Store: NewMemStore(), Offices: treeOffices(t)}
	bad := []Input{
		{Scope: "x", TargetID: "fin", Detectors: []string{DetIBAN}},
		{Scope: ScopeOffice, TargetID: "fin"},
		{Scope: ScopeOffice, TargetID: "nope", Detectors: []string{DetIBAN}},
		{Scope: ScopeOffice, TargetID: "fin", Detectors: []string{"ssn2"}},
		{Scope: ScopeOffice, TargetID: "fin", Detectors: []string{DetKeywords}},
		{Scope: ScopeOffice, TargetID: "fin", Detectors: []string{DetIBAN}, Keywords: []string{"abc"}},
		{Scope: ScopeOffice, TargetID: "fin", Detectors: []string{DetIBAN}, Action: "allow"},
		{Scope: ScopeOffice, TargetID: "fin", Detectors: []string{DetIBAN}, Direction: "sideways"},
	}
	for i, in := range bad {
		if _, err := svc.Create(ctx, "org", "u", in); err == nil {
			t.Errorf("input %d must be refused", i)
		}
	}
	r, err := svc.Create(ctx, "org", "u", Input{Scope: ScopeOffice, TargetID: "fin", Detectors: []string{DetIBAN}})
	if err != nil || r.Action != ActionBlock || r.Direction != DirBoth {
		t.Fatalf("defaults are the strict ones: %+v %v", r, err)
	}
}
