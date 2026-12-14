package treasuryops

import (
	"context"

	"aiworkforce/backend/internal/bizrec"
)

// Summary is the top of the Tesorería screen: what waits for a person.
type Summary struct {
	Accounts             int    `json:"accounts"`
	BeneficiariesPending int    `json:"beneficiaries_pending"`
	BatchesDraft         int    `json:"batches_draft"`
	BatchesToApprove     int    `json:"batches_to_approve"`
	BatchesToRelease     int    `json:"batches_to_release"`
	PowersExpired        int    `json:"powers_expired"`
	PowersExpiring       int    `json:"powers_expiring"` // within 30 days
	FlagsOpen            int    `json:"flags_open"`
	ForecastMinClosing   *int64 `json:"forecast_min_closing,omitempty"`
	ForecastMinWeek      int    `json:"forecast_min_week,omitempty"`
	ForecastShortfall    int    `json:"forecast_shortfall_weeks"`
	ForecastCurrency     string `json:"forecast_currency,omitempty"`
}

// Summary counts what the actor sees in the department.
func (s *Service) Summary(ctx context.Context, org string, a bizrec.Actor, office string) (Summary, error) {
	var out Summary
	accs, err := s.Accounts(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	out.Accounts = len(accs)
	pw, err := s.PowerAlerts(ctx, org, a, office, 30)
	if err != nil {
		return out, err
	}
	for _, p := range pw {
		if p.Expired {
			out.PowersExpired++
		} else {
			out.PowersExpiring++
		}
	}
	bens, err := s.Beneficiaries(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	for _, b := range bens {
		if b.Status == BenPending {
			out.BeneficiariesPending++
		}
	}
	bs, err := s.Batches(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	for _, b := range bs {
		switch b.Status {
		case BatchDraft:
			out.BatchesDraft++
		case BatchSubmitted:
			out.BatchesToApprove++
		case BatchApproved:
			out.BatchesToRelease++
		}
	}
	scans, err := s.Scans(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	for _, sc := range scans {
		for _, f := range sc.Flags {
			if f.Status == FlagOpen {
				out.FlagsOpen++
			}
		}
	}
	fs, err := s.Forecasts(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	if len(fs) > 0 {
		f := fs[0] // newest first
		m := f.Result.MinClosing
		out.ForecastMinClosing, out.ForecastMinWeek, out.ForecastShortfall, out.ForecastCurrency = &m, f.Result.MinWeek, len(f.Result.Shortfall), f.Input.Currency
	}
	return out, nil
}
