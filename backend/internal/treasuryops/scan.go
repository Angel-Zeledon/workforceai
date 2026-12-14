package treasuryops

import (
	"context"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/bankstmt"
	"aiworkforce/backend/internal/bizrec"
)

// Unusual movements of a statement (audit T4). Deterministic rules over the statement the department imported; each flag
// says which rule fired and over which movements, and a person reviews it. A flag is a reason to look, never a verdict.

// Flag kinds.
const (
	FlagDuplicate   = "duplicate"        // the same amount to the same counterparty within three days
	FlagNonBusiness = "non_business_day" // an outflow booked on a Saturday or Sunday
	FlagNewAccount  = "new_counterparty" // an outflow to somebody who is not a verified beneficiary nor seen before in the statement
	FlagRound       = "round_amount"     // a large outflow that is an exact multiple of a thousand
	FlagOutlier     = "outlier"          // an outflow more than three times the median outflow
)

// Flag review states.
const (
	FlagOpen      = "open"
	FlagReviewed  = "reviewed"
	FlagDismissed = "dismissed"
	FlagEscalated = "escalated"
)

// Flag is one unusual movement.
type Flag struct {
	Index        int    `json:"index"` // position in the statement
	Date         string `json:"date"`
	Amount       int64  `json:"amount"`
	Counterparty string `json:"counterparty,omitempty"`
	Reference    string `json:"reference,omitempty"`
	Kind         string `json:"kind"`
	Other        int    `json:"other,omitempty"` // the other movement of a duplicate
	Status       string `json:"status"`
	By           string `json:"by,omitempty"`
	Note         string `json:"note,omitempty"`
}

// Scan is a saved reading of one statement.
type Scan struct {
	bizrec.Meta
	Account   string `json:"account,omitempty"`
	Currency  string `json:"currency,omitempty"`
	From      string `json:"from,omitempty"`
	To        string `json:"to,omitempty"`
	Movements int    `json:"movements"`
	Flags     []Flag `json:"flags"`
}

// ScanOptions tunes the rules.
type ScanOptions struct {
	RoundFrom int64    // cents; default 1,000,000 (10,000.00)
	Known     []string // verified beneficiaries of the department (folded names)
}

func key(s string) string { return strings.TrimSpace(bizrec.Fold(s)) }

// Detect applies the rules to the movements of a statement. Pure.
func Detect(es []bankstmt.Entry, o ScanOptions) []Flag {
	if o.RoundFrom <= 0 {
		o.RoundFrom = 1_000_000
	}
	known := map[string]bool{}
	for _, k := range o.Known {
		known[key(k)] = true
	}
	var out []Flag
	add := func(i int, kind string, other int) {
		e := es[i]
		out = append(out, Flag{Index: i, Date: e.Date, Amount: e.Amount, Counterparty: e.Counterparty, Reference: e.Reference, Kind: kind, Other: other, Status: FlagOpen})
	}
	var outs []int64
	for _, e := range es {
		if e.Amount < 0 {
			outs = append(outs, -e.Amount)
		}
	}
	sort.Slice(outs, func(i, j int) bool { return outs[i] < outs[j] })
	var median int64
	if len(outs) > 0 {
		median = outs[len(outs)/2]
	}
	seen := map[string]bool{}
	for i, e := range es {
		party := key(e.Counterparty)
		if e.Amount < 0 {
			amt := -e.Amount
			if d, err := time.Parse(day, e.Date); err == nil && (d.Weekday() == time.Saturday || d.Weekday() == time.Sunday) {
				add(i, FlagNonBusiness, 0)
			}
			if party != "" && !known[party] && !seen[party] {
				add(i, FlagNewAccount, 0)
			}
			if amt >= o.RoundFrom && amt%100000 == 0 {
				add(i, FlagRound, 0)
			}
			if median > 0 && len(outs) >= 5 && amt > 3*median && amt >= o.RoundFrom/2 {
				add(i, FlagOutlier, 0)
			}
		}
		if party != "" {
			seen[party] = true
		}
		for j := 0; j < i; j++ {
			f := es[j]
			if f.Amount != e.Amount || key(f.Counterparty) != party || party == "" {
				continue
			}
			d1, e1 := time.Parse(day, e.Date)
			d2, e2 := time.Parse(day, f.Date)
			if e1 == nil && e2 == nil && d1.Sub(d2).Abs() <= 72*time.Hour {
				add(i, FlagDuplicate, j)
				break
			}
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].Index < out[j].Index })
	return out
}

// RunScan reads a statement, detects, and saves the flags for review.
func (s *Service) RunScan(ctx context.Context, org string, a bizrec.Actor, office string, data []byte, roundFrom int64) (Scan, error) {
	var sc Scan
	if _, err := s.RequireOffice(ctx, org, a, office); err != nil {
		return sc, err
	}
	st, err := ReadStatement(data)
	if err != nil {
		return sc, err
	}
	bens, _, err := bizrec.ListTyped[Beneficiary](ctx, s.Core, org, a, KindBeneficiary)
	if err != nil {
		return sc, err
	}
	var known []string
	for _, b := range bens {
		if b.OfficeID == office && b.Status == BenVerified {
			known = append(known, b.Name)
		}
	}
	sc.Meta = s.NewMeta(a, office, "open")
	sc.Account, sc.Currency, sc.From, sc.To, sc.Movements = st.Account, st.Currency, st.OpeningDate, st.ClosingDate, len(st.Entries)
	if len(sc.Account) > 4 {
		sc.Account = "…" + sc.Account[len(sc.Account)-4:] // never keep the full number
	}
	sc.Flags = Detect(st.Entries, ScanOptions{RoundFrom: roundFrom, Known: known})
	if len(sc.Flags) > 500 {
		sc.Flags = sc.Flags[:500]
	}
	if len(sc.Flags) == 0 {
		sc.Status = "clean"
	}
	if err := s.Save(ctx, org, KindScan, &sc); err != nil {
		return sc, err
	}
	s.Log(ctx, org, a, "treasury.scan_run", sc.ID, map[string]any{"office": office, "movements": sc.Movements, "flags": len(sc.Flags)})
	return sc, nil
}

// ReviewFlag records what a person decided about a flag.
func (s *Service) ReviewFlag(ctx context.Context, org string, a bizrec.Actor, scanID string, index int, status, note string) (Scan, error) {
	sc, v, err := bizrec.ReadTyped[Scan](ctx, s.Core, org, a, KindScan, scanID)
	if err != nil {
		return sc, err
	}
	if !v.Member(a, sc.OfficeID) {
		return sc, bizrec.NotAllowed("ofi_other_office")
	}
	switch status {
	case FlagReviewed, FlagDismissed, FlagEscalated:
	default:
		return sc, bizrec.BadInput("ofi_bad_state")
	}
	if note, err = s.Text(note, 300, status != FlagReviewed); err != nil {
		return sc, err
	}
	hit := false
	for i := range sc.Flags {
		if sc.Flags[i].Index == index && sc.Flags[i].Status == FlagOpen {
			sc.Flags[i].Status, sc.Flags[i].By, sc.Flags[i].Note = status, a.ID, note
			hit = true
			break
		}
	}
	if !hit {
		return sc, bizrec.Missing("ofi_not_found")
	}
	open := 0
	for _, f := range sc.Flags {
		if f.Status == FlagOpen {
			open++
		}
	}
	if open == 0 {
		sc.Status = "reviewed"
	}
	if err := s.Save(ctx, org, KindScan, &sc); err != nil {
		return sc, err
	}
	s.Log(ctx, org, a, "treasury.flag_reviewed", sc.ID, map[string]any{"index": index, "status": status})
	return sc, nil
}

// Scans lists the readings of the departments of the actor.
func (s *Service) Scans(ctx context.Context, org string, a bizrec.Actor, office string) ([]Scan, error) {
	all, _, err := bizrec.ListTyped[Scan](ctx, s.Core, org, a, KindScan)
	if err != nil {
		return nil, err
	}
	return inOffice(all, office, func(x Scan) string { return x.OfficeID }), nil
}
