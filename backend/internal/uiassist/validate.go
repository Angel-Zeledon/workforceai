package uiassist

import (
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode"
)

// Allowed is the set of targets the person may use in this request: the client's registry narrowed by the server's catalog
// and by what the person may open.
type Allowed struct {
	Routes map[string]Target // route id -> the target the client declared
	Tabs   map[string]Target // tab id -> target (its route is allowed too)
	Forms  map[string]Form
}

// Clean trims, strips control characters and bounds the utterance.
func Clean(s string) (string, error) {
	var b strings.Builder
	for _, r := range s {
		if r == '\n' || r == '\t' || r == ' ' {
			b.WriteRune(' ')
		} else if r >= 32 && r != 0x7f {
			b.WriteRune(r)
		}
	}
	out := strings.Join(strings.Fields(b.String()), " ")
	if out == "" {
		return "", ErrEmptyUtterance
	}
	if len([]rune(out)) > MaxUtteranceRunes {
		return "", ErrUtteranceTooLong
	}
	return out, nil
}

var idRe = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$`)

// Narrow keeps what the person may use. Unknown routes (not in the catalog), routes the person cannot open and forms or
// tabs that hang from them are dropped silently: for the model they do not exist.
func Narrow(req Request, who Person) Allowed {
	a := Allowed{Routes: map[string]Target{}, Tabs: map[string]Target{}, Forms: map[string]Form{}}
	open := func(routeID string) bool {
		r, ok := byID[routeID]
		return ok && who.Allows(r.Access)
	}
	n := 0
	for _, t := range req.Targets {
		if n++; n > MaxTargets {
			break
		}
		if !idRe.MatchString(t.ID) {
			continue
		}
		switch t.Kind {
		case "route":
			if open(t.ID) {
				a.Routes[t.ID] = t
			}
		case "tab":
			if idRe.MatchString(t.Tab) && open(t.Route) {
				a.Tabs[t.ID] = t
			}
		}
	}
	// the catalog's own routes are always known to the server even if the client forgot to list them: they are what
	// a fallback navigates to, but only the ones the client declared are offered (so a client without the screen is not sent there)
	for i, f := range req.Forms {
		if i >= MaxForms {
			break
		}
		if !idRe.MatchString(f.ID) || !open(f.Route) {
			continue
		}
		if len(f.Fields) > MaxFields {
			f.Fields = f.Fields[:MaxFields]
		}
		a.Forms[f.ID] = f
	}
	return a
}

// IsSensitive says whether a field may never be filled by voice, whatever the client declared.
func IsSensitive(f Field) bool {
	if f.Sensitive || f.Hidden || f.ReadOnly {
		return true
	}
	n := norm(f.Name + " " + f.Label)
	for _, w := range sensitiveWords {
		if strings.Contains(n, w) {
			return true
		}
	}
	return false
}

var sensitiveWords = []string{"password", "contrasena", "senha", "secret", "secreto", "token", "api key", "apikey", "clave de acceso",
	"clabe", "iban", "swift", "tarjeta", "card number", "cvv", "pin ", "otp", "codigo de verificacion", "curp", "rfc", "nss", "ssn", "private key"}

// Validate checks the steps (from a model or from the rules) against what the person may do. Strict: one bad step
// refuses the whole plan, so a half-obeyed instruction can never run. The result has paths, labels and the trail filled
// in, «*» fills expanded, and values normalized to the field's type.
func Validate(req Request, a Allowed, who Person, steps []Step) (Plan, error) {
	if len(steps) == 0 {
		return Plan{}, ErrBadStep
	}
	if len(steps) > MaxSteps {
		return Plan{}, ErrTooManySteps
	}
	plan := Plan{Intent: IntentUI}
	curRoute := req.Route
	curTab := req.Tab
	for _, s := range steps {
		s.Kind = strings.TrimSpace(s.Kind)
		switch s.Kind {
		case KindNavigate:
			t, ok := a.Routes[s.Target]
			if !ok {
				return Plan{}, classifyMissing(s.Target, who)
			}
			rt := byID[s.Target]
			if err := checkParams(rt, s.Params, who); err != nil {
				return Plan{}, err
			}
			path, err := pathFor(rt, s.Params)
			if err != nil {
				return Plan{}, err
			}
			s.Path, s.Label = path, t.Label
			s.Value, s.Field, s.Form, s.Action = "", "", "", ""
			curRoute, curTab = s.Target, ""
			plan.Trail = append(plan.Trail, labelOr(t.Label, rt.ID))
		case KindOpenTab:
			t, ok := a.Tabs[s.Target]
			if !ok {
				return Plan{}, classifyMissing(s.Target, who)
			}
			if t.Route != curRoute { // a tab opens inside the screen the plan is on: navigate to it first
				return Plan{}, ErrFormNotReachable
			}
			s.Tab, s.Label = t.Tab, t.Label
			s.Value, s.Field, s.Form, s.Action, s.Params = "", "", "", "", nil
			curTab = t.Tab
			plan.Trail = append(plan.Trail, labelOr(t.Label, t.Tab))
		case KindSelect, KindFill:
			f, err := formFor(req, a, s.Form, curRoute, curTab)
			if err != nil {
				return Plan{}, err
			}
			s.Form = f.ID
			if s.Kind == KindFill && (s.Field == "*" || s.Field == "") {
				ex, skipped, err := expandAll(f, s.Value)
				if err != nil {
					return Plan{}, err
				}
				plan.Skipped = append(plan.Skipped, skipped...)
				plan.Steps = append(plan.Steps, ex...)
				continue
			}
			fld, ok := findField(f, s.Field)
			if !ok {
				return Plan{}, ErrUnknownField
			}
			if IsSensitive(fld) {
				return Plan{}, ErrHiddenField
			}
			v, err := coerce(fld, s.Value)
			if err != nil {
				return Plan{}, err
			}
			s.Field, s.Value, s.Label = fld.Name, v, fld.Label
			s.Target, s.Action, s.Params = "", "", nil
			if s.Kind == KindSelect && fld.Type != "select" {
				s.Kind = KindFill
			}
		case KindAskConfirm, KindAct:
			f, err := formFor(req, a, s.Form, curRoute, curTab)
			if err != nil {
				return Plan{}, err
			}
			act, ok := findAction(f, s.Action)
			if !ok {
				return Plan{}, ErrUnknownAction
			}
			if act.Bulk {
				return Plan{}, ErrBulkApproval
			}
			if s.Kind == KindAct {
				// `act` exists for buttons that only read (search, refresh). Anything else must be an askConfirm.
				if act.Risk != RiskRead {
					return Plan{}, ErrUnconfirmedWrite
				}
				s.Risk = RiskRead
			} else {
				s.Risk = act.Risk
				if s.Risk == "" {
					s.Risk = RiskWrite
				}
			}
			s.Form, s.Action, s.Label = f.ID, act.ID, act.Label
			s.Text = trimText(s.Text)
			s.Target, s.Field, s.Value, s.Params = "", "", "", nil
		case KindAnswer:
			t := trimText(s.Text)
			if t == "" {
				return Plan{}, ErrBadStep
			}
			s = Step{Kind: KindAnswer, Text: t}
		default:
			// «submit», «click», «approve», anything else: there is no such step
			return Plan{}, ErrBadStep
		}
		plan.Steps = append(plan.Steps, s)
	}
	if len(plan.Steps) > MaxSteps*MaxFields {
		return Plan{}, ErrTooManySteps
	}
	return plan, nil
}

func classifyMissing(id string, _ Person) error {
	if _, ok := byID[id]; ok {
		return ErrForbiddenTarget
	}
	return ErrUnknownTarget
}

func labelOr(l, fallback string) string {
	if strings.TrimSpace(l) != "" {
		return l
	}
	return fallback
}

func trimText(s string) string {
	s = strings.TrimSpace(s)
	r := []rune(s)
	if len(r) > 400 {
		r = r[:400]
	}
	return strings.Map(func(c rune) rune {
		if c < 32 && c != '\n' || c == 0x7f {
			return -1
		}
		return c
	}, string(r))
}

// checkParams allows only the params the route declares plus «office», and a department only if the person can enter it.
func checkParams(rt Route, params map[string]string, who Person) error {
	for k, v := range params {
		if k == "office" {
			if !rt.OfficeParam {
				return ErrBadParam
			}
			if !who.InOffice(strings.TrimSpace(v)) {
				return ErrCrossDepartment
			}
			continue
		}
		ok := false
		for _, p := range rt.Params {
			if p == k {
				ok = true
			}
		}
		if !ok {
			return ErrBadParam
		}
	}
	if rt.OfficeParam && strings.TrimSpace(params["office"]) == "" {
		return ErrMissingParam
	}
	return nil
}

func formFor(req Request, a Allowed, id, curRoute, curTab string) (Form, error) {
	if id == "" {
		id = req.Visible
	}
	f, ok := a.Forms[id]
	if !ok {
		return Form{}, ErrUnknownForm
	}
	if f.Route != curRoute || f.Tab != "" && f.Tab != curTab {
		return Form{}, ErrFormNotReachable
	}
	return f, nil
}

func findField(f Form, name string) (Field, bool) {
	n := norm(name)
	for _, fl := range f.Fields {
		if fl.Name == name || norm(fl.Name) == n {
			return fl, true
		}
	}
	return Field{}, false
}

func findAction(f Form, id string) (Action, bool) {
	for _, a := range f.Actions {
		if a.ID == id {
			return a, true
		}
	}
	return Action{}, false
}

// expandAll turns «fill every field with v» into one fill per compatible field; the rest are skipped and named.
func expandAll(f Form, v string) ([]Step, []string, error) {
	var out []Step
	var skipped []string
	for _, fl := range f.Fields {
		if IsSensitive(fl) {
			continue // never listed as skipped: it is not even offered
		}
		cv, err := coerce(fl, v)
		if err != nil {
			skipped = append(skipped, fl.Label)
			continue
		}
		out = append(out, Step{Kind: KindFill, Form: f.ID, Field: fl.Name, Value: cv, Label: fl.Label})
	}
	if len(out) == 0 {
		return nil, nil, ErrNothingToFill
	}
	return out, skipped, nil
}

var (
	emailRe = regexp.MustCompile(`^[^@\s]+@[^@\s]+\.[^@\s]+$`)
	phoneRe = regexp.MustCompile(`^[+()\d\s.-]{6,25}$`)
)

// coerce checks the value against the type of the field and returns it in the form the field takes.
func coerce(f Field, v string) (string, error) {
	v = strings.TrimSpace(v)
	if len([]rune(v)) > MaxValueRunes || strings.ContainsRune(v, 0) {
		return "", ErrTypeMismatch
	}
	switch f.Type {
	case "number":
		n, ok := parseNumber(v)
		if !ok {
			return "", ErrTypeMismatch
		}
		return n, nil
	case "email":
		if !emailRe.MatchString(v) {
			return "", ErrTypeMismatch
		}
		return v, nil
	case "date":
		if d, ok := parseDate(v); ok {
			return d, nil
		}
		return "", ErrTypeMismatch
	case "bool":
		switch norm(v) {
		case "true", "si", "yes", "sim", "1", "activado", "on":
			return "true", nil
		case "false", "no", "nao", "0", "desactivado", "off":
			return "false", nil
		}
		return "", ErrTypeMismatch
	case "select":
		nv := norm(v)
		for _, o := range f.Options {
			if o.Value == v || norm(o.Value) == nv || norm(o.Label) == nv {
				return o.Value, nil
			}
		}
		return "", ErrTypeMismatch
	case "url":
		u, err := url.Parse(v)
		if err != nil || u.Host == "" || (u.Scheme != "https" && u.Scheme != "http") {
			return "", ErrTypeMismatch
		}
		return v, nil
	case "phone":
		if !phoneRe.MatchString(v) {
			return "", ErrTypeMismatch
		}
		return v, nil
	case "text", "textarea", "":
		if v == "" {
			return "", ErrTypeMismatch
		}
		return v, nil
	}
	return "", ErrTypeMismatch
}

// parseNumber accepts «1500», «1,500.50», «1.500,50», «$ 2 000», and returns a plain «1500.5».
func parseNumber(v string) (string, bool) {
	v = strings.Map(func(r rune) rune {
		if unicode.IsSpace(r) || r == '$' || r == '€' || r == '%' {
			return -1
		}
		return r
	}, v)
	if v == "" {
		return "", false
	}
	lc, ld := strings.LastIndex(v, ","), strings.LastIndex(v, ".")
	switch {
	case lc >= 0 && ld >= 0:
		if lc > ld { // 1.500,50
			v = strings.ReplaceAll(strings.ReplaceAll(v, ".", ""), ",", ".")
		} else { // 1,500.50
			v = strings.ReplaceAll(v, ",", "")
		}
	case lc >= 0:
		if len(v)-lc-1 == 3 && strings.Count(v, ",") >= 1 && lc > 0 { // 1,500: thousands
			v = strings.ReplaceAll(v, ",", "")
		} else {
			v = strings.ReplaceAll(v, ",", ".")
		}
	}
	f, err := strconv.ParseFloat(v, 64)
	if err != nil || f != f || f > 1e15 || f < -1e15 {
		return "", false
	}
	return strconv.FormatFloat(f, 'f', -1, 64), true
}

func parseDate(v string) (string, bool) {
	for _, layout := range []string{"2006-01-02", "02/01/2006", "2/1/2006"} {
		if t, err := time.Parse(layout, v); err == nil {
			return t.Format("2006-01-02"), true
		}
	}
	return "", false
}

// norm lowercases and removes accents so «Límites» and «limites» are the same word.
func norm(s string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(s) {
		switch r {
		case 'á', 'à', 'â', 'ä', 'ã':
			r = 'a'
		case 'é', 'è', 'ê', 'ë':
			r = 'e'
		case 'í', 'ì', 'î', 'ï':
			r = 'i'
		case 'ó', 'ò', 'ô', 'ö', 'õ':
			r = 'o'
		case 'ú', 'ù', 'û', 'ü':
			r = 'u'
		case 'ñ':
			r = 'n'
		case 'ç':
			r = 'c'
		}
		b.WriteRune(r)
	}
	return strings.TrimSpace(b.String())
}
