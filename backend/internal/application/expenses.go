package application

import (
	"context"
	"fmt"
	"strings"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
)

const scopeExpensePolicy = "expenses.policy"

type expensePolicies struct {
	ByCountry map[string]finrules.ExpensePolicy `json:"by_country"`
}

// ExpensePolicy is the policy of the country: the company's own when it saved one, otherwise the starting point.
func (s *SoD) ExpensePolicy(ctx context.Context, country string) finrules.ExpensePolicy {
	country = strings.ToUpper(strings.TrimSpace(country))
	var st expensePolicies
	s.mu.Lock()
	err := s.load(ctx, s.org(ctx), scopeExpensePolicy, &st)
	s.mu.Unlock()
	if err == nil {
		if p, ok := st.ByCountry[country]; ok {
			return p
		}
	}
	return finrules.DefaultExpensePolicy(country)
}

// SetExpensePolicy saves the policy of one country (audited).
func (s *SoD) SetExpensePolicy(ctx context.Context, by string, p finrules.ExpensePolicy) error {
	p.Country = strings.ToUpper(strings.TrimSpace(p.Country))
	if len(p.Country) != 2 {
		return fmt.Errorf("%w: el país va con dos letras, por ejemplo MX", domain.ErrInvalid)
	}
	if err := p.Validate(); err != nil {
		return fmt.Errorf("%w: %v", domain.ErrInvalid, err)
	}
	s.mu.Lock()
	var st expensePolicies
	_ = s.load(ctx, s.org(ctx), scopeExpensePolicy, &st)
	if st.ByCountry == nil {
		st.ByCountry = map[string]finrules.ExpensePolicy{}
	}
	st.ByCountry[p.Country] = p
	err := s.save(ctx, s.org(ctx), scopeExpensePolicy, st)
	s.mu.Unlock()
	if err == nil && s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: by, Action: "expenses.policy_changed", Entity: "expenses", EntityID: p.Country, Details: map[string]any{"rules": len(p.Rules), "currency": p.Currency}})
	}
	return err
}

// ExpenseReview is the outcome of a report: what was read and what the independent auditor must look at.
type ExpenseReview struct {
	Policy   finrules.ExpensePolicy `json:"policy"`
	Result   finrules.ExpenseResult `json:"result"`
	Blocking int                    `json:"blocking"`
	Review   int                    `json:"review"`
}

// ReviewExpenseReport applies the policy and writes the flags to the audit chain so the independent auditor (and the
// auditor's pack) find them: one entry per report, and one per violation that blocks.
func (s *SoD) ReviewExpenseReport(ctx context.Context, by, country, file string, lines []finrules.ExpenseLine, rates map[string]float64) (ExpenseReview, error) {
	p := s.ExpensePolicy(ctx, country)
	if len(p.Rules) == 0 {
		return ExpenseReview{}, fmt.Errorf("%w: no hay política de gastos para ese país; guárdala primero", domain.ErrInvalid)
	}
	res := finrules.ReviewExpenses(p, lines, rates)
	out := ExpenseReview{Policy: p, Result: res}
	for _, f := range res.Findings {
		if f.Severity == "block" {
			out.Blocking++
		} else {
			out.Review++
		}
	}
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: by, Action: "expenses.reviewed", Entity: "expenses", EntityID: file,
			Details: map[string]any{"country": p.Country, "lines": res.Lines, "total": res.Total, "blocking": out.Blocking, "review": out.Review, "for": "independent_auditor"}})
		for _, f := range res.Findings {
			if f.Severity == "block" {
				s.Rec.Audit(ctx, domain.AuditLog{Actor: by, Action: "expenses.violation", Entity: "expenses", EntityID: file,
					Details: map[string]any{"row": f.Row, "person": f.Person, "kind": f.Kind, "amount": f.Amount, "limit": f.Limit, "message": f.Message}})
			}
		}
	}
	return out, nil
}
