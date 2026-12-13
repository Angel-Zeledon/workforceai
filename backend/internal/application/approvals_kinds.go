package application

import (
	"context"
	"fmt"
	"strings"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// KindPolicy says what a person is for the company (employee, contractor, external, auditor: internal/membership) and
// what that lets them decide. An external and an auditor decide no approval at all; a contractor decides everything but
// an approval about money (a payment, an invoice, a transfer, payroll). It fails closed: when the kind cannot be read the
// person does not decide.
type KindPolicy interface {
	// KindOf returns the kind of the person ("" = employee).
	KindOf(ctx context.Context, org, user string) (string, error)
}

type kindBox struct{ p KindPolicy }

// SetKindPolicy installs the kinds of person (nil removes it). Call it before serving.
func (a *Approvals) SetKindPolicy(p KindPolicy) {
	if p == nil {
		a.kinds.Store(nil)
		return
	}
	a.kinds.Store(&kindBox{p})
}

// FinancialApproval reports whether the approval is about money, by the same words the approval rules use.
func FinancialApproval(ap domain.Approval) bool {
	return policy.FinancialText(strings.Join([]string{ap.Action, ap.Title, ap.Details, ap.Tool}, " "))
}

// kindRule refuses the decision of a person whose kind may not take it (audited). Non-person actors keep today's rules.
func (a *Approvals) kindRule(ctx context.Context, ap domain.Approval, actor string) error {
	person := PersonID(actor)
	b := a.kinds.Load()
	if b == nil || person == "" {
		return nil
	}
	kind, err := b.p.KindOf(ctx, a.org(ctx), person)
	if err != nil {
		a.deny(ctx, ap, actor, "kind_unknown")
		return fmt.Errorf("no pudimos comprobar qué tipo de persona eres; inténtalo de nuevo: %w", err)
	}
	switch kind {
	case "", "employee":
		return nil
	case "contractor":
		if FinancialApproval(ap) {
			a.deny(ctx, ap, actor, "contractor_financial")
			return fmt.Errorf("%w: una persona contratista no puede decidir una aprobación de dinero; la decide un empleado", domain.ErrForbidden)
		}
		return nil
	}
	a.deny(ctx, ap, actor, "guest_cannot_decide")
	return fmt.Errorf("%w: una persona externa o auditora no decide aprobaciones", domain.ErrForbidden)
}

// SetKindPolicy installs the kinds of person on the orchestrator's approvals.
func (o *Orchestrator) SetKindPolicy(p KindPolicy) { o.approvals.SetKindPolicy(p) }
