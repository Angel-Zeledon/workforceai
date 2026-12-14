package policy

import (
	"fmt"
	"slices"
	"strings"
)

// Discount and margin in the matrix of authority (audit 2026-12-09, «Propuesta»): a proposal of 10.000 with 35 % of
// discount is small by amount and still gives the margin away, so the approver also depends on the percentage of
// discount (by tier) and on a minimum margin. Both are configured per company (Governance.Pricing); without
// configuration the defaults below apply to every action that states a discount or a margin.

// DiscountTier: a discount above DiscountAbove (percent) needs the approver (the highest matching tier wins).
type DiscountTier struct {
	DiscountAbove float64  `json:"discount_above"`
	Approver      Approver `json:"approver,omitzero"`
	Role          string   `json:"role,omitempty"`
	DeadlineHours int      `json:"deadline_hours,omitempty"`
}

// PricingRules are the discount tiers and the minimum margin of a company.
type PricingRules struct {
	// Off turns the pricing rules off (the company decides prices elsewhere).
	Off bool `json:"off,omitempty"`
	// DiscountTiers replaces DefaultDiscountTiers when set.
	DiscountTiers []DiscountTier `json:"discount_tiers,omitempty"`
	// MinMarginPct is the margin (percent) below which the action needs MarginApprover; nil = DefaultMinMarginPct.
	MinMarginPct *float64 `json:"min_margin_pct,omitempty"`
	// MarginApprover decides a margin under the minimum (zero = the budget owner). A negative margin always goes to
	// the direction.
	MarginApprover Approver `json:"margin_approver,omitzero"`
	// Extended is the extended discount matrix: limits by region, product, customer, type of customer and term, with
	// their own approver, minimum margin and floor price (pricing_ext.go).
	Extended []DiscountRule `json:"extended,omitempty"`
	// Compensation is the matrix of what may be promised to a customer by amount, reason and tier (pricing_ext.go).
	Compensation *CompensationRules `json:"compensation,omitempty"`
}

// DefaultMinMarginPct is the margin below which an action needs approval when the company set none.
const DefaultMinMarginPct = 10.0

// DefaultDiscountTiers: up to 10 % the agent decides; above, the leader of the department, then the budget owner,
// then the direction.
func DefaultDiscountTiers() []DiscountTier {
	return []DiscountTier{
		{DiscountAbove: 10, Approver: Approver{Kind: ApproverDeptLead}},
		{DiscountAbove: 20, Approver: Approver{Kind: ApproverBudgetOwner}},
		{DiscountAbove: 30, Approver: Approver{Kind: ApproverDirection}},
	}
}

// PriceCheck is what the pricing rules ask of one call.
type PriceCheck struct {
	Triggered     bool
	Rule          string
	Reason        string
	Approver      Approver
	DeadlineHours int
	// Card is the whole request for the approver in one place (list against offer, discount, margin, competitor...).
	Card string
}

// Pricing returns the pricing rules in force (the defaults when none are configured).
func (g *Governance) pricing() PricingRules {
	if g == nil || g.Pricing == nil {
		return PricingRules{}
	}
	return *g.Pricing
}

// PriceRequirement computes whether the discount or margin stated by a call needs an approver. The worst reading of
// everything the call says wins: the largest discount and the smallest margin among the structured fields, the free
// text and the prices; a field that cannot be read counts as above every tier / below every minimum.
func (g *Governance) PriceRequirement(tool, action string, args map[string]any) PriceCheck {
	if IsReadOnly(action) {
		return PriceCheck{}
	}
	pr := g.pricing()
	if pr.Off {
		return PriceCheck{}
	}
	f := analyze(args)
	var best PriceCheck
	consider := func(c PriceCheck) {
		if !c.Triggered {
			return
		}
		if !best.Triggered || c.Approver.Rank() > best.Approver.Rank() {
			best = c
		}
	}
	tiers := pr.DiscountTiers
	if len(tiers) == 0 {
		tiers = DefaultDiscountTiers()
	}
	disc, hasDisc := 0.0, len(f.discounts) > 0
	if hasDisc {
		disc = slices.Max(f.discounts)
	}
	for _, t := range tiers {
		if (hasDisc && disc > t.DiscountAbove) || f.discountInvalid {
			a := t.Approver
			if a.IsZero() {
				a = LegacyApprover(t.Role)
			}
			if a.IsZero() {
				a = Approver{Kind: ApproverBudgetOwner}
			}
			why := fmt.Sprintf("discount %.2f%% is above the %g%% tier", disc, t.DiscountAbove)
			if f.discountInvalid && !hasDisc {
				why = "the discount could not be interpreted; approval required"
			}
			consider(PriceCheck{Triggered: true, Rule: fmt.Sprintf("org.discount_tier:>%g", t.DiscountAbove), Reason: why, Approver: a, DeadlineHours: t.DeadlineHours})
		}
	}
	min := DefaultMinMarginPct
	if pr.MinMarginPct != nil {
		min = *pr.MinMarginPct
	}
	if len(f.margins) > 0 || f.marginInvalid {
		m := 0.0
		if len(f.margins) > 0 {
			m = slices.Min(f.margins)
		}
		switch {
		case len(f.margins) > 0 && m < 0:
			consider(PriceCheck{Triggered: true, Rule: "org.margin_negative", Reason: fmt.Sprintf("margin %.2f%% is negative: the price is below the cost", m),
				Approver: Approver{Kind: ApproverDirection}})
		case f.marginInvalid && len(f.margins) == 0, len(f.margins) > 0 && m < min:
			a := pr.MarginApprover
			if a.IsZero() {
				a = Approver{Kind: ApproverBudgetOwner}
			}
			why := fmt.Sprintf("margin %.2f%% is below the minimum %g%%", m, min)
			if len(f.margins) == 0 {
				why = "the margin could not be interpreted; approval required"
			}
			consider(PriceCheck{Triggered: true, Rule: fmt.Sprintf("org.min_margin:<%g", min), Reason: why, Approver: a})
		}
	}
	d := readDeal(args)
	consider(g.extendedPrice(args, f, d))
	consider(g.compensationRequirement(tool, action, d, f))
	if best.Triggered {
		best.Card = DealCard(args)
	}
	return best
}

func (r PricingRules) validate() error {
	if err := r.validateExt(); err != nil {
		return err
	}
	if len(r.DiscountTiers) > maxGovernanceItems {
		return fmt.Errorf("governance: too many discount tiers (max %d)", maxGovernanceItems)
	}
	prev := -1.0
	for i, t := range r.DiscountTiers {
		if t.DiscountAbove <= 0 || t.DiscountAbove >= 100 {
			return fmt.Errorf("governance: discount tier %d must be between 0 and 100 percent", i+1)
		}
		if t.DiscountAbove <= prev {
			return fmt.Errorf("governance: discount tiers must go up (tier %d)", i+1)
		}
		prev = t.DiscountAbove
		if err := validApprover(t.Role, t.Approver); err != nil {
			return fmt.Errorf("governance: discount tier: %w", err)
		}
		if t.DeadlineHours < 0 || t.DeadlineHours > MaxDeadlineHours {
			return fmt.Errorf("governance: discount tier deadline_hours must be between 0 and %d", MaxDeadlineHours)
		}
	}
	if r.MinMarginPct != nil && (*r.MinMarginPct < -100 || *r.MinMarginPct > 100) {
		return fmt.Errorf("governance: min_margin_pct must be between -100 and 100")
	}
	if !r.MarginApprover.IsZero() {
		if err := validApprover("", r.MarginApprover); err != nil {
			return fmt.Errorf("governance: margin approver: %w", err)
		}
	}
	return nil
}

// ---- incompatible functions ----

// SegregationMode says what happens when a person is asked to approve something that their earlier work makes
// incompatible (see sod.go).
const (
	SoDBlock          = "block"           // the person cannot decide it (the default)
	SoDSecondApprover = "second_approver" // the person may decide, but another person must approve too
	SoDOff            = "off"
)

// Segregation configures the matrix of incompatible functions.
type Segregation struct {
	Mode string `json:"mode,omitempty"`
}

// SoDMode is the configured mode (block when none is set).
func (g *Governance) SoDMode() string {
	if g == nil || g.Segregation == nil || strings.TrimSpace(g.Segregation.Mode) == "" {
		return SoDBlock
	}
	return strings.ToLower(strings.TrimSpace(g.Segregation.Mode))
}

func (s Segregation) validate() error {
	switch strings.ToLower(strings.TrimSpace(s.Mode)) {
	case "", SoDBlock, SoDSecondApprover, SoDOff:
		return nil
	}
	return fmt.Errorf("governance: segregation mode must be block, second_approver or off")
}
