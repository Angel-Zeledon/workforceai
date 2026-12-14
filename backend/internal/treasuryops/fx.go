package treasuryops

import (
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Exposure to foreign currencies (audit T-FX, «resumen de exposición»): what the company will receive or pay in a currency
// that is not its own, by horizon, net per currency and what a move of 10 % in the rate would do. Arithmetic over the
// positions the department lists; the rates are the ones the department types (the system never fetches or invents a rate).

// Position kinds.
const (
	PosReceivable = "receivable"
	PosPayable    = "payable"
	PosCash       = "cash"
	PosLoan       = "loan"
)

// Position is one amount in a currency.
type Position struct {
	Currency string `json:"currency"`
	Amount   int64  `json:"amount"` // cents, positive
	Kind     string `json:"kind"`
	Date     string `json:"date,omitempty"` // when it is received or paid
	Ref      string `json:"ref,omitempty"`
}

// FXInput is what the department lists.
type FXInput struct {
	Base      string             `json:"base"`
	Positions []Position         `json:"positions"`
	Rates     map[string]float64 `json:"rates"` // units of base per unit of the currency, typed by the department
	Shock     float64            `json:"shock"` // fraction, default 0.10
}

// FXLine is the exposure of one currency.
type FXLine struct {
	Currency string  `json:"currency"`
	Within30 int64   `json:"within_30"`
	D31to90  int64   `json:"d31_90"`
	Over90   int64   `json:"over_90"`
	Undated  int64   `json:"undated"`
	Net      int64   `json:"net"` // in the currency: + long (receives more than pays), - short
	Rate     float64 `json:"rate,omitempty"`
	NetBase  int64   `json:"net_base"`    // net at the typed rate; 0 with NoRate
	Impact   int64   `json:"impact_base"` // what the shock does to the net, in base currency
	NoRate   bool    `json:"no_rate,omitempty"`
}

// FXResult is the summary.
type FXResult struct {
	Base      string   `json:"base"`
	Shock     float64  `json:"shock"`
	Lines     []FXLine `json:"lines"`
	NetBase   int64    `json:"net_base"`
	ImpactMax int64    `json:"impact_base"`
	Missing   []string `json:"missing_rates"`
}

func sign(k string) int64 {
	switch k {
	case PosPayable, PosLoan:
		return -1
	}
	return 1
}

// Exposure summarises the positions. Pure. A currency without a rate is listed in its own units and reported as missing:
// it is never converted with a guess.
func Exposure(in FXInput, today time.Time) (FXResult, error) {
	res := FXResult{Base: strings.ToUpper(strings.TrimSpace(in.Base)), Shock: in.Shock}
	if len(res.Base) != 3 {
		return res, bizrec.BadInput("tre_bad_currency")
	}
	if res.Shock <= 0 || res.Shock > 1 {
		res.Shock = 0.10
	}
	by := map[string]*FXLine{}
	for _, p := range in.Positions {
		cur := strings.ToUpper(strings.TrimSpace(p.Currency))
		if len(cur) != 3 || p.Amount <= 0 {
			return res, bizrec.BadInput("tre_bad_item")
		}
		switch p.Kind {
		case PosReceivable, PosPayable, PosCash, PosLoan:
		default:
			return res, bizrec.BadInput("tre_bad_item")
		}
		if cur == res.Base {
			continue
		}
		l := by[cur]
		if l == nil {
			l = &FXLine{Currency: cur}
			by[cur] = l
		}
		v := sign(p.Kind) * p.Amount
		d, ok := parseDay(p.Date)
		days := int(d.Sub(time.Date(today.Year(), today.Month(), today.Day(), 0, 0, 0, 0, time.UTC)).Hours() / 24)
		switch {
		case !ok || p.Kind == PosCash:
			l.Undated += v
		case days <= 30:
			l.Within30 += v
		case days <= 90:
			l.D31to90 += v
		default:
			l.Over90 += v
		}
		l.Net += v
	}
	for _, l := range by {
		if r, ok := in.Rates[l.Currency]; ok && r > 0 {
			l.Rate = r
			l.NetBase = int64(float64(l.Net) * r)
			imp := int64(float64(l.NetBase) * res.Shock)
			if imp < 0 {
				imp = -imp
			}
			l.Impact = imp
			res.NetBase += l.NetBase
			if imp > res.ImpactMax {
				res.ImpactMax = imp
			}
		} else {
			l.NoRate = true
			res.Missing = append(res.Missing, l.Currency)
		}
		res.Lines = append(res.Lines, *l)
	}
	sort.Slice(res.Lines, func(i, j int) bool { return res.Lines[i].Currency < res.Lines[j].Currency })
	sort.Strings(res.Missing)
	return res, nil
}
