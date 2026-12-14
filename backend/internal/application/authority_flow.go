package application

import (
	"context"
	"encoding/json"
	"fmt"
	"math"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// The authority matrix at work (policy/authority.go): when a call commits the company (a purchase, a payment, a
// contract, an expense) the approvals ask the matrix who approves it, by type, amount and department, and the
// approval card says why in plain words.
//
// The matrix is judged on the SUM of what the same person, supplier or order already committed inside the window
// (30 days by default), kept in a ledger per organization: a purchase cut into small pieces lands in the band of the
// whole. Pending and approved commitments count; the ledger only ever makes the chain stricter.

const (
	scopeCommitments = "authority.commitments"
	maxCommitments   = 20000
)

type commitRecord struct {
	Kind     string    `json:"kind"`
	Subjects []string  `json:"subjects,omitempty"`
	Amount   float64   `json:"amount"`
	Currency string    `json:"currency"`
	At       time.Time `json:"at"`
	Person   string    `json:"person,omitempty"`
	Task     string    `json:"task,omitempty"`
}

type commitState struct {
	Records []commitRecord `json:"records"`
}

func (p *PolicyService) loadCommitments(ctx context.Context, org string) commitState {
	var st commitState
	if p.Counters == nil {
		return commitState{Records: p.memCommits[org]}
	}
	if b, err := p.Counters.LoadCounters(ctx, org, scopeCommitments); err == nil && len(b) > 0 {
		_ = json.Unmarshal(b, &st)
	}
	return st
}

func (p *PolicyService) saveCommitments(ctx context.Context, org string, st commitState) {
	if len(st.Records) > maxCommitments {
		st.Records = st.Records[len(st.Records)-maxCommitments:]
	}
	if p.Counters == nil {
		if p.memCommits == nil {
			p.memCommits = map[string][]commitRecord{}
		}
		p.memCommits[org] = st.Records
		return
	}
	if b, err := json.Marshal(st); err == nil {
		_ = p.Counters.SaveCounters(context.WithoutCancel(ctx), org, scopeCommitments, b)
	}
}

// applyAuthority adds what the matrix asks: approval by the approver of the band (and a second one when the matrix
// names a second level). It never lowers a decision. Called with p.mu held.
func (p *PolicyService) applyAuthority(ctx context.Context, org string, v *PolicyVerdict, g *policy.Governance, in PolicyInput) {
	if g == nil || g.EffectiveAuthority().IsZero() || v.Denied() || policy.IsReadOnly(in.Action) {
		return
	}
	kind := policy.CommitmentOfCall(in.Tool, in.Action, in.Args)
	if kind == "" {
		return
	}
	amount, ok := policy.MaxAmount(in.Args)
	if !ok {
		return // no amount: nothing to compare against the bands (the tiers still judge an unreadable one)
	}
	m := g.EffectiveAuthority()
	cur := policy.CurrencyOf(in.Args)
	orgCur := g.OrgCurrency()
	if cur == "" {
		cur = orgCur
	}
	cur = policy.NormalizeCurrency(cur)
	subjects := policy.CommitmentSubjects(in.Args)
	now := time.Now().UTC()
	st := p.loadCommitments(ctx, org)
	cutoff := now.AddDate(0, 0, -m.Window())
	var prior float64
	kept := st.Records[:0]
	for _, r := range st.Records {
		if r.At.Before(cutoff) {
			continue // out of the window
		}
		kept = append(kept, r)
		if r.Kind != kind || !policy.OverlapSubjects(r.Subjects, subjects) {
			continue
		}
		if conv, ok := m.ConvertTo(r.Amount, r.Currency, cur, orgCur); ok {
			prior += conv
		}
	}
	st.Records = kept
	var path []string
	if sub := p.accessSubject(ctx, org, in); len(sub.Requester.AgentDeptPath) > 0 {
		path = sub.Requester.AgentDeptPath
	} else {
		path = sub.Requester.DeptPath
	}
	chain := m.Resolve(policy.AuthorityQuery{Commitment: kind, Amount: amount, Prior: prior, Currency: cur, DeptPath: path}, orgCur)
	if len(subjects) > 0 {
		st.Records = append(st.Records, commitRecord{Kind: kind, Subjects: subjects, Amount: amount, Currency: cur, At: now, Person: in.RequestedBy, Task: in.TaskID})
		p.saveCommitments(ctx, org, st)
	}
	if len(chain.Steps) == 0 || (chain.Fallback && !g.HasOwnMatrix()) {
		return // a company with no matrix of its own is only judged where a department added rows
	}
	reason := strings.Join(chain.Explanation, " ")
	if v.Allowed() {
		v.Effect, v.RuleID, v.Reason = string(policy.EffectRequireApproval), "org.authority_matrix", reason
	}
	v.Trace = append(v.Trace, "org.authority_matrix")
	v.NoSelfApproval = g.SelfApprovalForbidden()
	first := chain.Steps[0].Approver
	have := policy.Approver{Kind: policy.ApproverKind(v.ApproverKind), Ref: v.ApproverRef}
	if first.Rank() >= have.Rank() {
		v.ApproverKind, v.ApproverRef = string(first.Kind), first.Ref
		if v.RuleID == "org.authority_matrix" || v.Reason == "" {
			v.Reason = reason
		}
	}
	if len(chain.Steps) > 1 {
		// every level is decided by an approver who matches THAT level, in order (domain.Approval.Chain); when a more
		// senior approver was already named by another rule, the first level is that one (the chain never lowers it)
		levels := make([]domain.ApprovalLevel, 0, len(chain.Steps))
		for i, st := range chain.Steps {
			lv := domain.ApprovalLevel{Kind: string(st.Approver.Kind), Ref: st.Approver.Ref, Label: st.Label}
			if i == 0 && have.Rank() > first.Rank() {
				lv = domain.ApprovalLevel{Kind: string(have.Kind), Ref: have.Ref, Label: st.Label}
			}
			levels = append(levels, lv)
		}
		v.Chain = levels
		v.RequiredApprovals = max(v.RequiredApprovals, min(len(levels), 9))
		v.NoSelfApproval = true
	}
	v.RequiredApprovals = max(v.RequiredApprovals, 1)
}

// WhoApproves answers «¿Quién aprobaría esto?» for the screen: type, amount, currency and department, with the
// related commitments of the window (when a supplier is named) added up.
func (p *PolicyService) WhoApproves(ctx context.Context, org string, commitment string, amount float64, currency, supplier string, deptPath []string) (policy.AuthorityChain, error) {
	if p.Store == nil {
		return policy.AuthorityChain{}, fmt.Errorf("las reglas de la empresa no están disponibles")
	}
	st, err := p.Store.GetOrgSettings(ctx, org)
	if err != nil {
		return policy.AuthorityChain{}, err
	}
	g := st.Rules.Governance
	if g == nil {
		g = &policy.Governance{}
	}
	m := g.EffectiveAuthority()
	orgCur := g.OrgCurrency()
	cur := orgCur
	if strings.TrimSpace(currency) != "" {
		cur = policy.NormalizeCurrency(currency)
	}
	kind := policy.CommitmentKind(commitment)
	if kind == "" {
		return policy.AuthorityChain{}, fmt.Errorf("no reconozco el tipo de compromiso «%s»: usa compra, pago, contrato, gasto o contratación", strings.TrimSpace(commitment))
	}
	if math.IsNaN(amount) || amount < 0 {
		return policy.AuthorityChain{}, fmt.Errorf("el monto no es válido")
	}
	var prior float64
	if strings.TrimSpace(supplier) != "" && !m.IsZero() {
		subj := policy.CommitmentSubjects(map[string]any{"supplier": supplier})
		p.mu.Lock()
		recs := p.loadCommitments(ctx, org).Records
		p.mu.Unlock()
		cutoff := time.Now().UTC().AddDate(0, 0, -m.Window())
		for _, r := range recs {
			if r.At.After(cutoff) && r.Kind == kind && policy.OverlapSubjects(r.Subjects, subj) {
				if conv, ok := m.ConvertTo(r.Amount, r.Currency, cur, orgCur); ok {
					prior += conv
				}
			}
		}
	}
	return m.Resolve(policy.AuthorityQuery{Commitment: kind, Amount: amount, Prior: prior, Currency: cur, DeptPath: deptPath}, orgCur), nil
}

// ForgetCommitments drops what a task committed when its approval ended without approval (rejected, cancelled or
// expired): a purchase that was never made must not push the next one into a higher band.
func (p *PolicyService) ForgetCommitments(ctx context.Context, org, taskID string) {
	if p == nil || taskID == "" {
		return
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	st := p.loadCommitments(ctx, org)
	kept := make([]commitRecord, 0, len(st.Records))
	for _, r := range st.Records {
		if r.Task != taskID {
			kept = append(kept, r)
		}
	}
	if len(kept) != len(st.Records) {
		st.Records = kept
		p.saveCommitments(ctx, org, st)
	}
}
