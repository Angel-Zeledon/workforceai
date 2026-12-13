package application

import (
	"context"
	"encoding/json"
	"fmt"
	"regexp"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
	"aiworkforce/backend/internal/policy"
)

// Controls of collections, client onboarding, expense audit and hiring (auditoría de negocio 2026-12-09, tabla 2).
//
// A text in a template is not a control: a model can ignore it. These controls live in the system, on the single
// path every tool request goes through (decideTool) and on the steps that carry a duty (the audit of expenses): they
// refuse or ask for a person whatever the agent wrote, the tool it used or the name it was given. Their state (the
// invoices in dispute, the promises to pay, the clients with their credit limit and screening, who recorded the
// expenses) is kept next to the matrix of incompatible functions, in the same persistent store of the organization.

const (
	scopeReceivables = "fin.receivables"
	scopeCustomers   = "fin.customers"
	scopeScreenLists = "fin.screening.lists"
	scopeFinConfig   = "fin.config"
	scopeExpenseRec  = "fin.expense.recorders"
	scopeAuditSteps  = "fin.audit.steps"
)

// FinDecision is what a control says about a tool request. Effect "" means it has nothing to say.
type FinDecision struct {
	Effect string // "" | "deny" | "require_approval"
	RuleID string
	Reason string // plain words, for the person
}

func (d FinDecision) denied() bool        { return d.Effect == string(policy.EffectDeny) }
func (d FinDecision) needsApproval() bool { return d.Effect == string(policy.EffectRequireApproval) }

func finDeny(rule, reason string) FinDecision {
	return FinDecision{Effect: string(policy.EffectDeny), RuleID: rule, Reason: reason}
}

func finAsk(rule, reason string) FinDecision {
	return FinDecision{Effect: string(policy.EffectRequireApproval), RuleID: rule, Reason: reason}
}

// merge keeps the stricter of two decisions (a refusal beats a request for approval, which beats nothing).
func (d FinDecision) merge(o FinDecision) FinDecision {
	switch {
	case d.denied():
		return d
	case o.denied():
		return o
	case d.needsApproval():
		if o.needsApproval() && o.Reason != "" && !strings.Contains(d.Reason, o.Reason) {
			d.Reason += " " + o.Reason
		}
		return d
	}
	return o
}

// FinConfig is what the company configures about these controls.
type FinConfig struct {
	// RescreenDays is the interval of the periodic sanctions/PEP review of a client (default 365).
	RescreenDays int `json:"rescreen_days,omitempty"`
	// RescreenHighRiskDays is the interval for a client with a PEP or sanctions history (default 180).
	RescreenHighRiskDays int `json:"rescreen_high_risk_days,omitempty"`
	// Hiring is the pay-transparency configuration.
	Hiring HiringRules `json:"hiring"`
}

// HiringRules is the pay-transparency configuration of the company.
type HiringRules struct {
	// RangeBeforeInterview: the salary range reaches the candidate before the interview. Default true; a company
	// that does not operate where the pay-transparency rules apply turns it off.
	RangeBeforeInterview *bool `json:"range_before_interview,omitempty"`
	// PostingRangeCountries are the countries (ISO 3166-1 alpha-2) where the posting must state the range.
	PostingRangeCountries []string `json:"posting_range_countries,omitempty"`
	// DefaultCountry is where the company hires when a call does not say it.
	DefaultCountry string `json:"default_country,omitempty"`
}

func (h HiringRules) rangeBeforeInterview() bool {
	return h.RangeBeforeInterview == nil || *h.RangeBeforeInterview
}

func (c FinConfig) rescreenDays(high bool) int {
	d := c.RescreenDays
	if d <= 0 {
		d = 365
	}
	if high {
		h := c.RescreenHighRiskDays
		if h <= 0 {
			h = 180
		}
		return min(d, h)
	}
	return d
}

// ---- persistence ----

// finRead loads one scope under the lock of the ledger.
func (s *SoD) finRead(ctx context.Context, scope string, into any) {
	s.mu.Lock()
	defer s.mu.Unlock()
	_ = s.load(ctx, s.org(ctx), scope, into)
}

// finUpdate loads a scope, lets fn change it and saves it back, all under the lock (a failure of fn saves nothing).
func (s *SoD) finUpdate(ctx context.Context, scope string, into any, fn func() error) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	org := s.org(ctx)
	if err := s.load(ctx, org, scope, into); err != nil {
		return err
	}
	if err := fn(); err != nil {
		return err
	}
	return s.save(ctx, org, scope, into)
}

// FinConfig returns the configuration of the controls.
func (s *SoD) FinConfig(ctx context.Context) FinConfig {
	var c FinConfig
	if s != nil {
		s.finRead(ctx, scopeFinConfig, &c)
	}
	return c
}

// SetFinConfig replaces the configuration.
func (s *SoD) SetFinConfig(ctx context.Context, c FinConfig, by string) error {
	for i, cc := range c.Hiring.PostingRangeCountries {
		cc = strings.ToUpper(strings.TrimSpace(cc))
		if len(cc) != 2 {
			return fmt.Errorf("%w: el país «%s» debe ser un código de dos letras (por ejemplo ES o MX)", domain.ErrInvalid, cc)
		}
		c.Hiring.PostingRangeCountries[i] = cc
	}
	c.Hiring.DefaultCountry = strings.ToUpper(strings.TrimSpace(c.Hiring.DefaultCountry))
	if c.RescreenDays < 0 || c.RescreenHighRiskDays < 0 {
		return fmt.Errorf("%w: los días de revisión no pueden ser negativos", domain.ErrInvalid)
	}
	var cur FinConfig
	if err := s.finUpdate(ctx, scopeFinConfig, &cur, func() error { cur = c; return nil }); err != nil {
		return err
	}
	s.audit(ctx, by, "fin.config_changed", "config", "fin", map[string]any{"posting_range_countries": c.Hiring.PostingRangeCountries})
	return nil
}

func (s *SoD) audit(ctx context.Context, actor, action, entity, id string, d map[string]any) {
	if s == nil || s.Rec == nil {
		return
	}
	s.Rec.Audit(ctx, domain.AuditLog{Actor: actor, Action: action, Entity: entity, EntityID: id, Details: d})
}

// ---- reading what a tool request says ----

var emailRe = regexp.MustCompile(`[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}`)

// invoiceKeys are the fields that carry an invoice number: their numbers count as text too.
var invoiceFieldKeys = map[string]bool{"invoice": true, "invoice_id": true, "invoice_number": true, "invoice_no": true, "invoices": true, "factura": true, "facturas": true,
	"folio": true, "numero_factura": true, "factura_id": true, "uuid": true, "fatura": true, "faturas": true, "numero_fatura": true, "documento": true, "document_number": true,
	"reference": true, "referencia": true, "ref": true}

// argText flattens every text of a tool request (the strings of its arguments at any depth and the numbers of the
// fields that name an invoice) into one string.
func argText(tr ToolRequest) string {
	var parts []string
	var walk func(v any, key string, depth int)
	walk = func(v any, key string, depth int) {
		if depth > 8 {
			return
		}
		switch t := v.(type) {
		case string:
			parts = append(parts, t)
		case float64, int, int64, json.Number:
			if invoiceFieldKeys[strings.ToLower(key)] {
				parts = append(parts, fmt.Sprint(t))
			}
		case map[string]any:
			for k, vv := range t {
				walk(vv, k, depth+1)
			}
		case []any:
			for _, vv := range t {
				walk(vv, key, depth+1)
			}
		case []string:
			parts = append(parts, t...)
		}
	}
	walk(tr.Args, "", 0)
	return strings.Join(parts, "\n")
}

// numArg reads the first numeric field among keys.
func numArg(args map[string]any, keys ...string) (float64, bool) {
	var found float64
	ok := false
	var walk func(v any, depth int)
	walk = func(v any, depth int) {
		if depth > 6 || ok {
			return
		}
		m, isMap := v.(map[string]any)
		if !isMap {
			return
		}
		for _, k := range keys {
			for kk, vv := range m {
				if strings.EqualFold(kk, k) {
					switch n := vv.(type) {
					case float64:
						found, ok = n, true
						return
					case int:
						found, ok = float64(n), true
						return
					case string:
						if f, err := parseAmount(n); err == nil {
							found, ok = f, true
							return
						}
					}
				}
			}
		}
		for _, vv := range m {
			walk(vv, depth+1)
		}
	}
	walk(args, 0)
	return found, ok
}

func parseAmount(s string) (float64, error) {
	t := strings.Map(func(r rune) rune {
		if (r >= '0' && r <= '9') || r == '.' {
			return r
		}
		return -1
	}, strings.ReplaceAll(s, ",", ""))
	var f float64
	_, err := fmt.Sscanf(t, "%f", &f)
	return f, err
}

// strArgs reads the string values of the fields named keys, at any depth.
func strArgs(args map[string]any, keys map[string]bool) []string {
	var out []string
	var walk func(v any, key string, depth int)
	walk = func(v any, key string, depth int) {
		if depth > 6 {
			return
		}
		switch t := v.(type) {
		case string:
			if keys[strings.ToLower(key)] && strings.TrimSpace(t) != "" {
				out = append(out, t)
			}
		case map[string]any:
			for k, vv := range t {
				walk(vv, k, depth+1)
			}
		case []any:
			for _, vv := range t {
				walk(vv, key, depth+1)
			}
		}
	}
	walk(args, "", 0)
	return out
}

// collapse is the form in which two spellings of one invoice number compare equal («F-1234», «f 1234», «F1234»).
func collapse(s string) string {
	var b strings.Builder
	for _, r := range finrules.Fold(s) {
		if r != ' ' {
			b.WriteRune(r)
		}
	}
	return b.String()
}

// mentions says whether the text names the reference (an invoice number, up to four words long once collapsed).
func mentions(text, ref string) bool {
	want := collapse(ref)
	if len(want) < 3 {
		return false
	}
	toks := strings.Fields(finrules.Fold(text))
	for i := range toks {
		cat := ""
		for n := 0; n < 5 && i+n < len(toks); n++ {
			cat += toks[i+n]
			if cat == want {
				return true
			}
			if len(cat) > len(want) {
				break
			}
		}
	}
	return false
}

// mentionsName says whether the folded text contains the (folded) name as whole words.
func mentionsName(text, name string) bool {
	n := finrules.Fold(name)
	if len(n) < 3 {
		return false
	}
	return strings.Contains(" "+finrules.Fold(text)+" ", " "+n+" ")
}

func (s *SoD) today() time.Time {
	n := s.now()
	return time.Date(n.Year(), n.Month(), n.Day(), 0, 0, 0, 0, time.UTC)
}
