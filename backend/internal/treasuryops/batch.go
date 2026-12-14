package treasuryops

import (
	"context"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Batch statuses.
const (
	BatchDraft     = "draft"
	BatchSubmitted = "submitted" // waiting for the approvals its amount needs
	BatchApproved  = "approved"  // waiting for a third person to release it in the bank's own channel
	BatchReleased  = "released"
	BatchRejected  = "rejected"
)

// BatchLine is one payment of a batch.
type BatchLine struct {
	BeneficiaryID string `json:"beneficiary_id"`
	Amount        int64  `json:"amount"` // cents, positive
	Currency      string `json:"currency,omitempty"`
	Due           string `json:"due,omitempty"`
	Ref           string `json:"ref,omitempty"` // the invoice or document it pays
}

// Approval is the approval of one signatory.
type Approval struct {
	By    string    `json:"by"`
	At    time.Time `json:"at"`
	Class string    `json:"class,omitempty"`
}

// Batch is a proposal of payments: prepared by one person, approved by the signatories its amount needs and released by a
// third one. The system never writes to the bank.
type Batch struct {
	bizrec.Meta
	Name          string      `json:"name"`
	AccountID     string      `json:"account_id"`
	Currency      string      `json:"currency"`
	International bool        `json:"international,omitempty"`
	Lines         []BatchLine `json:"lines"`
	Total         int64       `json:"total"`
	PreparedBy    string      `json:"prepared_by"`
	Approvals     []Approval  `json:"approvals,omitempty"`
	Required      int         `json:"required,omitempty"` // approvals the amount needs
	ReleasedBy    string      `json:"released_by,omitempty"`
	ReleasedAt    *time.Time  `json:"released_at,omitempty"`
	ReleaseRef    string      `json:"release_ref,omitempty"` // the reference the bank's own channel gave
	RejectNote    string      `json:"reject_note,omitempty"`
}

// BatchInput prepares or changes a draft.
type BatchInput struct {
	OfficeID      string      `json:"office_id"`
	Name          string      `json:"name"`
	AccountID     string      `json:"account_id"`
	International bool        `json:"international"`
	Lines         []BatchLine `json:"lines"`
}

// Issue is something wrong in a batch: a block stops it, a warn asks for a look.
type Issue struct {
	Level string `json:"level"` // block | warn
	Code  string `json:"code"`
	Line  int    `json:"line"` // 1-based, 0 = the whole batch
}

const maxBatchLines = 500

func (b Batch) scope() string {
	if b.International {
		return ScopeInternational
	}
	return ScopePayments
}

func (s *Service) account(ctx context.Context, org string, a bizrec.Actor, office, id string) (Account, error) {
	acc, _, err := bizrec.ReadTyped[Account](ctx, s.Core, org, a, KindAccount, id)
	if err != nil || acc.OfficeID != office {
		return Account{}, bizrec.Missing("ofi_not_found")
	}
	if acc.Status != "active" {
		return Account{}, bizrec.Clash("tre_account_closed")
	}
	return acc, nil
}

func (s *Service) fillBatch(ctx context.Context, org string, a bizrec.Actor, b *Batch, in BatchInput) error {
	var err error
	if b.Name, err = s.Text(in.Name, 120, true); err != nil {
		return err
	}
	if len(in.Lines) == 0 {
		return bizrec.BadInput("tre_no_lines")
	}
	if len(in.Lines) > maxBatchLines {
		return bizrec.BadInput("ofi_too_many")
	}
	acc, err := s.account(ctx, org, a, b.OfficeID, in.AccountID)
	if err != nil {
		return err
	}
	b.AccountID, b.Currency, b.International = acc.ID, acc.Currency, in.International
	b.Lines, b.Total = make([]BatchLine, 0, len(in.Lines)), 0
	for _, l := range in.Lines {
		if l.Amount <= 0 {
			return bizrec.BadInput("ofi_bad_amount")
		}
		if l.Due != "" {
			if _, ok := parseDay(l.Due); !ok {
				return bizrec.BadInput("ofi_bad_date")
			}
		}
		if l.Ref, err = s.Text(l.Ref, 80, false); err != nil {
			return err
		}
		l.Currency = strings.ToUpper(strings.TrimSpace(l.Currency))
		b.Lines = append(b.Lines, l)
		b.Total += l.Amount
	}
	b.Required = 1
	if acc.JointOver > 0 && b.Total > acc.JointOver {
		b.Required = 2
	}
	return nil
}

// CreateBatch prepares a draft. Whoever prepares it is recorded: that person approves nothing and releases nothing of it.
func (s *Service) CreateBatch(ctx context.Context, org string, a bizrec.Actor, in BatchInput) (Batch, error) {
	var b Batch
	if _, err := s.RequireOffice(ctx, org, a, in.OfficeID); err != nil {
		return b, err
	}
	b.Meta = s.NewMeta(a, in.OfficeID, BatchDraft)
	b.PreparedBy = a.ID
	if err := s.fillBatch(ctx, org, a, &b, in); err != nil {
		return b, err
	}
	if err := s.Save(ctx, org, KindBatch, &b); err != nil {
		return b, err
	}
	s.Log(ctx, org, a, "treasury.batch_prepared", b.ID, map[string]any{"office": b.OfficeID, "lines": len(b.Lines), "total": b.Total, "currency": b.Currency})
	return b, nil
}

// UpdateBatch changes a draft (only its preparer does).
func (s *Service) UpdateBatch(ctx context.Context, org string, a bizrec.Actor, id string, in BatchInput) (Batch, error) {
	b, _, err := bizrec.ReadTyped[Batch](ctx, s.Core, org, a, KindBatch, id)
	if err != nil {
		return b, err
	}
	if b.Status != BatchDraft {
		return b, bizrec.Clash("ofi_bad_state")
	}
	if a.ID == "" || a.ID != b.PreparedBy {
		return b, bizrec.NotAllowed("tre_sod")
	}
	if err := s.fillBatch(ctx, org, a, &b, in); err != nil {
		return b, err
	}
	if err := s.Save(ctx, org, KindBatch, &b); err != nil {
		return b, err
	}
	s.Log(ctx, org, a, "treasury.batch_changed", b.ID, map[string]any{"lines": len(b.Lines), "total": b.Total})
	return b, nil
}

// Issues checks a batch against the beneficiaries and the batches already released. Nothing is changed.
func (s *Service) Issues(ctx context.Context, org string, a bizrec.Actor, b Batch) ([]Issue, error) {
	bens, _, err := bizrec.ListTyped[Beneficiary](ctx, s.Core, org, a, KindBeneficiary)
	if err != nil {
		return nil, err
	}
	byID := map[string]Beneficiary{}
	for _, x := range bens {
		if x.OfficeID == b.OfficeID {
			byID[x.ID] = x
		}
	}
	out := []Issue{}
	seen := map[string]int{}
	for i, l := range b.Lines {
		n := i + 1
		ben, ok := byID[l.BeneficiaryID]
		switch {
		case !ok:
			out = append(out, Issue{"block", "tre_ben_unknown", n})
		case ben.Status == BenBlocked:
			out = append(out, Issue{"block", "tre_ben_blocked", n})
		case ben.Status != BenVerified:
			out = append(out, Issue{"block", "tre_ben_unverified", n})
		case ben.Currency != b.Currency && !b.International:
			out = append(out, Issue{"block", "tre_currency", n})
		}
		key := l.BeneficiaryID + "|" + strings.ToLower(l.Ref) + "|" + itoa(l.Amount)
		if p, dup := seen[key]; dup {
			out = append(out, Issue{"block", "tre_duplicate_in_batch", n})
			_ = p
		}
		seen[key] = n
	}
	// the same payment already released in the last 30 days (the same beneficiary, amount and document)
	recent, _, err := bizrec.ListTyped[Batch](ctx, s.Core, org, a, KindBatch)
	if err != nil {
		return nil, err
	}
	cut := s.Clock().AddDate(0, 0, -30)
	released := map[string]bool{}
	for _, r := range recent {
		if r.ID == b.ID || r.OfficeID != b.OfficeID || r.Status != BatchReleased || r.ReleasedAt == nil || r.ReleasedAt.Before(cut) {
			continue
		}
		for _, l := range r.Lines {
			released[l.BeneficiaryID+"|"+strings.ToLower(l.Ref)+"|"+itoa(l.Amount)] = true
		}
	}
	for i, l := range b.Lines {
		if l.Ref != "" && released[l.BeneficiaryID+"|"+strings.ToLower(l.Ref)+"|"+itoa(l.Amount)] {
			out = append(out, Issue{"warn", "tre_duplicate_recent", i + 1})
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].Line < out[j].Line })
	return out, nil
}

func itoa(n int64) string {
	if n == 0 {
		return "0"
	}
	neg := n < 0
	if neg {
		n = -n
	}
	var d []byte
	for n > 0 {
		d = append([]byte{byte('0' + n%10)}, d...)
		n /= 10
	}
	if neg {
		d = append([]byte{'-'}, d...)
	}
	return string(d)
}

func blocking(is []Issue) bool {
	for _, i := range is {
		if i.Level == "block" {
			return true
		}
	}
	return false
}

// Submit sends the draft to approval. A block (unverified beneficiary, changed bank account, duplicate) stops it.
func (s *Service) Submit(ctx context.Context, org string, a bizrec.Actor, id string) (Batch, error) {
	b, _, err := bizrec.ReadTyped[Batch](ctx, s.Core, org, a, KindBatch, id)
	if err != nil {
		return b, err
	}
	if b.Status != BatchDraft {
		return b, bizrec.Clash("ofi_bad_state")
	}
	if a.ID == "" || a.ID != b.PreparedBy {
		return b, bizrec.NotAllowed("tre_sod")
	}
	is, err := s.Issues(ctx, org, a, b)
	if err != nil {
		return b, err
	}
	if blocking(is) {
		return b, bizrec.Clash("tre_blocked")
	}
	b.Status = BatchSubmitted
	if err := s.Save(ctx, org, KindBatch, &b); err != nil {
		return b, err
	}
	s.Log(ctx, org, a, "treasury.batch_submitted", b.ID, map[string]any{"total": b.Total, "required": b.Required})
	return b, nil
}

func (s *Service) holds(acc Account, person string, b Batch, on time.Time) (Signatory, bool) {
	for _, g := range acc.Signatories {
		if g.Holds(person, b.Total, b.scope(), on) {
			return g, true
		}
	}
	return Signatory{}, false
}

// Approve is the approval of a signatory. It refuses the preparer, a person without a valid power for the amount, the
// person who registered or changed the bank account of one of its beneficiaries, and a second approval of the same person.
func (s *Service) Approve(ctx context.Context, org string, a bizrec.Actor, id string) (Batch, error) {
	b, v, err := bizrec.ReadTyped[Batch](ctx, s.Core, org, a, KindBatch, id)
	if err != nil {
		return b, err
	}
	if !v.Member(a, b.OfficeID) {
		return b, bizrec.NotAllowed("ofi_other_office")
	}
	if b.Status != BatchSubmitted {
		return b, bizrec.Clash("ofi_bad_state")
	}
	if a.ID == "" || a.ID == b.PreparedBy {
		return b, bizrec.NotAllowed("tre_sod")
	}
	for _, p := range b.Approvals {
		if p.By == a.ID {
			return b, bizrec.Clash("tre_already_approved")
		}
	}
	acc, err := s.account(ctx, org, a, b.OfficeID, b.AccountID)
	if err != nil {
		return b, err
	}
	g, ok := s.holds(acc, a.ID, b, s.Clock())
	if !ok {
		return b, bizrec.NotAllowed("tre_no_power")
	}
	bens, _, err := bizrec.ListTyped[Beneficiary](ctx, s.Core, org, a, KindBeneficiary)
	if err != nil {
		return b, err
	}
	changed := map[string]bool{}
	for _, x := range bens {
		if x.ChangedBy == a.ID {
			changed[x.ID] = true
		}
	}
	for _, l := range b.Lines {
		if changed[l.BeneficiaryID] {
			return b, bizrec.NotAllowed("tre_sod") // who changed the account of a beneficiary does not approve its payments
		}
	}
	is, err := s.Issues(ctx, org, a, b)
	if err != nil {
		return b, err
	}
	if blocking(is) {
		return b, bizrec.Clash("tre_blocked")
	}
	b.Approvals = append(b.Approvals, Approval{By: a.ID, At: s.Clock(), Class: g.Class})
	if len(b.Approvals) >= b.Required {
		b.Status = BatchApproved
	}
	if err := s.Save(ctx, org, KindBatch, &b); err != nil {
		return b, err
	}
	s.Log(ctx, org, a, "treasury.batch_approved", b.ID, map[string]any{"approvals": len(b.Approvals), "required": b.Required, "status": b.Status})
	return b, nil
}

// Release records that the bank's own channel released the batch. A third person does it: neither the preparer nor any of the
// approvers. The powers of the approvers are checked again on the day (one may have ended since).
func (s *Service) Release(ctx context.Context, org string, a bizrec.Actor, id, ref string) (Batch, error) {
	b, v, err := bizrec.ReadTyped[Batch](ctx, s.Core, org, a, KindBatch, id)
	if err != nil {
		return b, err
	}
	if !v.Member(a, b.OfficeID) {
		return b, bizrec.NotAllowed("ofi_other_office")
	}
	if b.Status != BatchApproved {
		return b, bizrec.Clash("ofi_bad_state")
	}
	if a.ID == "" || a.ID == b.PreparedBy {
		return b, bizrec.NotAllowed("tre_sod")
	}
	for _, p := range b.Approvals {
		if p.By == a.ID {
			return b, bizrec.NotAllowed("tre_sod")
		}
	}
	if b.ReleaseRef, err = s.Text(ref, 80, true); err != nil {
		return b, err
	}
	acc, err := s.account(ctx, org, a, b.OfficeID, b.AccountID)
	if err != nil {
		return b, err
	}
	now := s.Clock()
	for _, p := range b.Approvals {
		if _, ok := s.holds(acc, p.By, b, now); !ok {
			return b, bizrec.Clash("tre_power_expired")
		}
	}
	is, err := s.Issues(ctx, org, a, b)
	if err != nil {
		return b, err
	}
	if blocking(is) {
		return b, bizrec.Clash("tre_blocked")
	}
	b.Status, b.ReleasedBy, b.ReleasedAt = BatchReleased, a.ID, &now
	if err := s.Save(ctx, org, KindBatch, &b); err != nil {
		return b, err
	}
	s.Log(ctx, org, a, "treasury.batch_released", b.ID, map[string]any{"total": b.Total, "lines": len(b.Lines)})
	return b, nil
}

// Reject stops a batch before it is released.
func (s *Service) Reject(ctx context.Context, org string, a bizrec.Actor, id, note string) (Batch, error) {
	b, v, err := bizrec.ReadTyped[Batch](ctx, s.Core, org, a, KindBatch, id)
	if err != nil {
		return b, err
	}
	if !v.Member(a, b.OfficeID) {
		return b, bizrec.NotAllowed("ofi_other_office")
	}
	if b.Status == BatchReleased || b.Status == BatchRejected {
		return b, bizrec.Clash("ofi_bad_state")
	}
	if b.RejectNote, err = s.Text(note, 300, true); err != nil {
		return b, err
	}
	b.Status = BatchRejected
	if err := s.Save(ctx, org, KindBatch, &b); err != nil {
		return b, err
	}
	s.Log(ctx, org, a, "treasury.batch_rejected", b.ID, nil)
	return b, nil
}

// Batches lists the batches of the departments of the actor.
func (s *Service) Batches(ctx context.Context, org string, a bizrec.Actor, office string) ([]Batch, error) {
	all, _, err := bizrec.ListTyped[Batch](ctx, s.Core, org, a, KindBatch)
	if err != nil {
		return nil, err
	}
	return inOffice(all, office, func(x Batch) string { return x.OfficeID }), nil
}

// GetBatch returns a batch with its issues.
func (s *Service) GetBatch(ctx context.Context, org string, a bizrec.Actor, id string) (Batch, []Issue, error) {
	b, _, err := bizrec.ReadTyped[Batch](ctx, s.Core, org, a, KindBatch, id)
	if err != nil {
		return b, nil, err
	}
	is, err := s.Issues(ctx, org, a, b)
	return b, is, err
}
