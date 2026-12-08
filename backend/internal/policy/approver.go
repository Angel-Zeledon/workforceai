package policy

import (
	"fmt"
	"strings"
	"time"
)

// The delegation-of-authority matrix (DoA): who may approve is a BUSINESS approver, not a platform role. A tier or an
// action rule names one of the kinds below; the approvers are resolved from the organization chart when the approval
// is asked (internal/offices/approvers.go) and, when nobody answers, the approval goes up one level at a time.

// ApproverKind says who approves.
type ApproverKind string

const (
	// ApproverDirection: the owner and the administrators (the top of every chain).
	ApproverDirection ApproverKind = "direction"
	// ApproverBudgetOwner: whoever answers for the budget of the department of the agent (its leader when the
	// department names nobody).
	ApproverBudgetOwner ApproverKind = "budget_owner"
	// ApproverDeptLead: the leader of the department of the agent.
	ApproverDeptLead ApproverKind = "dept_lead"
	// ApproverParentLead: the leader of the department above the agent's.
	ApproverParentLead ApproverKind = "parent_lead"
	// ApproverPerson: one named person (Ref = their user id).
	ApproverPerson ApproverKind = "person"
	// ApproverPosition: whoever holds one position (Ref = the position id).
	ApproverPosition ApproverKind = "position"
)

// Approver is one entry of the matrix: a kind and, for a person or a position, who.
type Approver struct {
	Kind ApproverKind `json:"kind,omitempty"`
	Ref  string       `json:"ref,omitempty"`
}

// IsZero reports whether no approver is named (the default of the agent's department applies).
func (a Approver) IsZero() bool { return a.Kind == "" }

// Rank orders the approvers by how senior they are; a more senior one wins when several rules match.
func (a Approver) Rank() int {
	switch a.Kind {
	case ApproverDeptLead:
		return 1
	case ApproverBudgetOwner:
		return 2
	case ApproverParentLead, ApproverPerson, ApproverPosition:
		return 3
	case ApproverDirection:
		return 4
	}
	return 0
}

// LegacyApprover is what an old rule with only a role (admin or owner) means: the direction.
func LegacyApprover(role string) Approver {
	if strings.TrimSpace(role) == "" {
		return Approver{}
	}
	return Approver{Kind: ApproverDirection}
}

func validApprover(role string, a Approver) error {
	if a.IsZero() {
		if !validApproverRole(role) {
			return fmt.Errorf("choose who approves (the approver)")
		}
		return nil
	}
	if role != "" && !validApproverRole(role) {
		return fmt.Errorf("role %q must be admin or owner", role)
	}
	switch a.Kind {
	case ApproverDirection, ApproverBudgetOwner, ApproverDeptLead, ApproverParentLead:
		if a.Ref != "" {
			return fmt.Errorf("approver %q takes no reference", a.Kind)
		}
	case ApproverPerson, ApproverPosition:
		if strings.TrimSpace(a.Ref) == "" || len(a.Ref) > 200 {
			return fmt.Errorf("approver %q needs who (a person or a position)", a.Kind)
		}
	default:
		return fmt.Errorf("unknown approver %q", a.Kind)
	}
	return nil
}

// Commitments are the kinds of commitment a rule can be limited to. They reuse what the policy already detects in a
// call: a payment (financial words or category), a contract or commitment (legal words or category), an external
// send (it has recipients) and personal data (declared category). No new action class exists.
const (
	CommitmentPayment      = "payment"
	CommitmentContract     = "contract"
	CommitmentExternalSend = "external_send"
	CommitmentPersonalData = "personal_data"
)

// Commitments lists the valid kinds, in the order the screens show them.
var Commitments = []string{CommitmentPayment, CommitmentContract, CommitmentExternalSend, CommitmentPersonalData}

func validTierExtras(currency, commitment string, hours int) error {
	if c := strings.TrimSpace(currency); c != "" && !validCurrency(c) {
		return fmt.Errorf("currency %q must be a three-letter code such as USD", currency)
	}
	if c := strings.TrimSpace(commitment); c != "" {
		ok := false
		for _, k := range Commitments {
			ok = ok || k == c
		}
		if !ok {
			return fmt.Errorf("unknown commitment %q", commitment)
		}
	}
	if hours < 0 || hours > MaxDeadlineHours {
		return fmt.Errorf("deadline_hours must be between 0 and %d", MaxDeadlineHours)
	}
	return nil
}

func validCurrency(c string) bool {
	c = strings.TrimSpace(c)
	if len(c) != 3 {
		return false
	}
	for _, r := range strings.ToUpper(c) {
		if r < 'A' || r > 'Z' {
			return false
		}
	}
	return true
}

// NormalizeCurrency returns the upper-case ISO code, USD when empty.
func NormalizeCurrency(c string) string {
	if c = strings.ToUpper(strings.TrimSpace(c)); c != "" {
		return c
	}
	return "USD"
}

// hasCommitment reports whether the call is of the kind (empty = any).
func (f facts) hasCommitment(kind string) bool {
	switch strings.TrimSpace(kind) {
	case "":
		return true
	case CommitmentPayment:
		return f.categories["financial"] || f.hasCategory([]string{"payment", "pago", "payments", "pagos"})
	case CommitmentContract:
		return f.categories["legal"] || f.hasCategory([]string{"contract", "contrato", "commitment", "compromiso"})
	case CommitmentExternalSend:
		return f.hasRecipientKy || len(f.recipients) > 0
	case CommitmentPersonalData:
		return f.hasCategory([]string{"personal_data", "datos_personales", "pii", "personal-data"})
	}
	return false
}

// Business time. An approval's deadline is counted in business hours: Monday to Friday, UTC, weekends do not count.

func isWeekend(t time.Time) bool { return t.Weekday() == time.Saturday || t.Weekday() == time.Sunday }

func nextMidnight(t time.Time) time.Time {
	y, m, d := t.UTC().Date()
	return time.Date(y, m, d+1, 0, 0, 0, 0, time.UTC)
}

// AddBusiness returns the instant d of business time after from.
func AddBusiness(from time.Time, d time.Duration) time.Time {
	t := from.UTC()
	for guard := 0; guard < 10000; guard++ {
		if isWeekend(t) {
			t = nextMidnight(t)
			continue
		}
		left := nextMidnight(t).Sub(t)
		if d <= left {
			return t.Add(d)
		}
		d -= left
		t = nextMidnight(t)
	}
	return t
}

// BusinessElapsed is the business time between from and to (zero when to is not after from).
func BusinessElapsed(from, to time.Time) time.Duration {
	if !to.After(from) {
		return 0
	}
	t, end := from.UTC(), to.UTC()
	var total time.Duration
	for guard := 0; guard < 100000 && t.Before(end); guard++ {
		next := nextMidnight(t)
		if next.After(end) {
			next = end
		}
		if !isWeekend(t) {
			total += next.Sub(t)
		}
		t = next
	}
	return total
}

// EscalationLevel is the level an approval has reached at now: 0 at first, one more for every perLevel of business
// time without an answer, never above top (the last level, the direction).
func EscalationLevel(created, now time.Time, perLevel time.Duration, top int) int {
	if perLevel <= 0 || top <= 0 {
		return 0
	}
	n := int(BusinessElapsed(created, now) / perLevel)
	return min(max(n, 0), top)
}
