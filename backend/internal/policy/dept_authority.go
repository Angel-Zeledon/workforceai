package policy

import (
	"fmt"
	"math"
	"sort"
	"strings"
)

// Authority tiers of a department: the rows of the authority matrix that a department adds for itself, on top of the
// company's matrix (Governance.Authority). They live in Governance.DeptAuthority, keyed by department id, so a new import
// of the company's sheet never erases them.
//
//   - A department's rows apply to it and to every department below it (the tree, as the company's rows do).
//   - They only ADD supervision: when several rows apply the STRICTEST approver of each level wins (Resolve), so a
//     department can never lower what the company or a department above asks; it can ask a more senior approver or
//     an additional level.
//   - The direction sets anything; the leader of a department may only tighten (TightenOnly).
//   - The company without a matrix of its own is not affected: the rows of a department only judge that department
//     (see Governance.EffectiveAuthority and applyAuthority).

// MaxDeptRows bounds the rows of one department.
const MaxDeptRows = 30

// EffectiveAuthority is the company's matrix plus the rows of every department, the one the approvals consult. nil when
// there is neither. The company's matrix is not modified.
func (g *Governance) EffectiveAuthority() *AuthorityMatrix {
	if g == nil {
		return nil
	}
	if len(g.DeptAuthority) == 0 {
		return g.Authority
	}
	var m AuthorityMatrix
	if g.Authority != nil {
		m = *g.Authority
		m.Rows = append([]AuthorityRow(nil), g.Authority.Rows...)
	}
	depts := make([]string, 0, len(g.DeptAuthority))
	for d := range g.DeptAuthority {
		depts = append(depts, d)
	}
	sort.Strings(depts)
	n := 1_000_000 // row numbers of the departments' rows never meet the sheet's
	for _, d := range depts {
		for _, r := range g.DeptAuthority[d] {
			n++
			r.Dept, r.Source = d, n
			m.Rows = append(m.Rows, r)
		}
	}
	return &m
}

// HasOwnMatrix reports whether the company loaded its own matrix.
func (g *Governance) HasOwnMatrix() bool { return g != nil && !g.Authority.IsZero() }

// CleanDeptRows validates and normalizes the rows a person wrote for a department.
func CleanDeptRows(dept, deptName string, rows []AuthorityRow, orgCurrency string) ([]AuthorityRow, error) {
	if strings.TrimSpace(dept) == "" {
		return nil, fmt.Errorf("governance: a department's rows need the department")
	}
	if len(rows) > MaxDeptRows {
		return nil, fmt.Errorf("governance: a department has at most %d authority rows", MaxDeptRows)
	}
	out := make([]AuthorityRow, 0, len(rows))
	for i, r := range rows {
		r.Commitment = strings.TrimSpace(r.Commitment)
		if r.Commitment == "" {
			r.Commitment = AuthAny
		}
		if _, ok := commitWords[r.Commitment]; !ok {
			return nil, fmt.Errorf("governance: authority row %d: unknown type of commitment %q", i+1, r.Commitment)
		}
		if strings.TrimSpace(r.Currency) == "" {
			r.Currency = orgCurrency
		}
		r.Currency = NormalizeCurrency(r.Currency)
		if !validCurrency(r.Currency) || r.Min < 0 || math.IsNaN(r.Min) || math.IsInf(r.Min, 0) || (!r.Unlimited && (r.Max < r.Min || math.IsNaN(r.Max) || math.IsInf(r.Max, 0))) || r.Level < 1 || r.Level > 9 {
			return nil, fmt.Errorf("governance: authority row %d is not valid", i+1)
		}
		if err := validApprover("", r.Approver); err != nil {
			return nil, fmt.Errorf("governance: authority row %d: %w", i+1, err)
		}
		if r.Approver.IsZero() {
			return nil, fmt.Errorf("governance: authority row %d: choose who approves", i+1)
		}
		r.Dept, r.DeptText, r.Source = dept, deptName, i+1
		r.CommitText = ""
		out = append(out, r)
	}
	if HasErrors(validateAuthorityRows(out)) {
		return nil, fmt.Errorf("governance: the department's authority rows have gaps or overlaps")
	}
	return out, nil
}

// TightenOnly checks that the rows a leader wrote only ask for more than what already applies to the department. eff is
// the matrix WITHOUT the department's own rows (the company's and the departments above), deptPath the departments from
// the root down to this one. A row loosens when, at the amount it starts at, the chain already has a more senior approver
// at its level, or when nothing above covers that amount (the direction decides today, and a lower approver would be
// lowering it). A row at a level the chain does not reach yet is an additional approval: always allowed.
func TightenOnly(eff *AuthorityMatrix, deptPath []string, rows []AuthorityRow, orgCurrency string) error {
	for _, r := range rows {
		commits := []string{r.Commitment}
		if r.Commitment == AuthAny {
			commits = []string{AuthPayment, AuthPurchase, AuthContract}
		}
		for _, c := range commits {
			chain := eff.Resolve(AuthorityQuery{Commitment: c, Amount: r.Min, Currency: r.Currency, DeptPath: deptPath}, orgCurrency)
			if chain.Fallback {
				if eff.IsZero() {
					continue // the company has no matrix: nothing above to lower
				}
				if r.Level == 1 && r.Approver.Rank() < (Approver{Kind: ApproverDirection}).Rank() {
					return fmt.Errorf("governance: a leader cannot set an approver below the direction where the company's matrix does not cover the amount")
				}
				continue
			}
			for _, st := range chain.Steps {
				if st.Level == r.Level && st.Approver.Rank() > r.Approver.Rank() {
					return fmt.Errorf("governance: a leader can only make the approval stricter: level %d is already decided by a more senior approver", r.Level)
				}
			}
		}
	}
	return nil
}
