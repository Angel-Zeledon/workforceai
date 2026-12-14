package hrlegal

import (
	"bytes"
	"context"
	"encoding/csv"
	"math"
	"slices"
	"strconv"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Compensation bands per position (H11). A band is the range the company set for a position (minimum, midpoint, maximum
// in a currency and a period), with the date it holds from and where it comes from (a salary survey, the policy). With
// bands loaded, a salary outside its band is an alert, and the payroll pre-review flags it («fuera de banda») to the
// payroll owners.
//
// Bands are CONFIDENTIAL TO HR: they are stored in hl_private (never in the organization export, never in a search, not
// read by the leader of a department, the administration of the platform or the direction) and only the people HR
// named for it (Settings.HRConfidential) and the payroll owners read them. Anybody else gets the same answer as when
// they do not exist. The audit trail never carries a position or an amount.

// KindBand is a compensation band; KindNom035 an aggregated NOM-035 result (nom035.go). Both are private.
const (
	KindBand   = "comp_band"
	KindNom035 = "nom035_result"
)

// Band is one position's range.
type Band struct {
	ID       string  `json:"id"`
	Position string  `json:"position"`
	Level    string  `json:"level,omitempty"`
	Country  string  `json:"country"`
	Currency string  `json:"currency"`
	Period   string  `json:"period"` // monthly | annual
	Min      float64 `json:"min"`
	Mid      float64 `json:"mid"`
	Max      float64 `json:"max"`
	AsOf     string  `json:"as_of"`
	Source   string  `json:"source"`
}

// confidentialHR: HR people the company named (plus the payroll owners) read bands and NOM-035 aggregates. The answer to
// anybody else is the one for something that does not exist.
func (s *Service) confidentialHR(ctx context.Context, org string, a Actor) error {
	st, err := s.Settings(ctx, org)
	if err != nil {
		return err
	}
	if !slices.Contains(st.HRConfidential, a.ID) && !slices.Contains(st.PayrollOwners, a.ID) {
		return notFound()
	}
	return nil
}

func coded(kind error, code string, kv ...string) error { return domain.Coded(kind, code, kv...) }

func posKey(s string) string { return normHeader(strings.TrimSpace(s)) }

func cleanBand(b Band) (Band, error) {
	b.Position, b.Level, b.Country, b.Currency = strings.TrimSpace(b.Position), strings.TrimSpace(b.Level), strings.ToUpper(strings.TrimSpace(b.Country)), strings.ToUpper(strings.TrimSpace(b.Currency))
	b.Source = strings.TrimSpace(b.Source)
	if b.Period == "" {
		b.Period = "monthly"
	}
	switch {
	case b.Position == "" || len(b.Position) > 120:
		return b, coded(domain.ErrInvalid, "band_position")
	case len(b.Country) != 2 || len(b.Currency) != 3:
		return b, coded(domain.ErrInvalid, "band_country_currency")
	case b.Period != "monthly" && b.Period != "annual":
		return b, coded(domain.ErrInvalid, "band_period")
	case b.Min <= 0 || b.Max < b.Min || math.IsNaN(b.Min+b.Max+b.Mid) || math.IsInf(b.Max, 0):
		return b, coded(domain.ErrInvalid, "band_range")
	}
	if b.Mid == 0 {
		b.Mid = math.Round((b.Min+b.Max)/2*100) / 100
	}
	if b.Mid < b.Min || b.Mid > b.Max {
		return b, coded(domain.ErrInvalid, "band_range")
	}
	if _, err := time.Parse("2006-01-02", b.AsOf); err != nil {
		return b, coded(domain.ErrInvalid, "band_date")
	}
	if b.Source == "" {
		return b, coded(domain.ErrInvalid, "band_source") // a band without where it comes from is a guess
	}
	return b, nil
}

func bandID(b Band) string {
	return "band_" + strings.ToLower(b.Country) + "_" + posKey(b.Position) + "_" + posKey(b.Level) + "_" + strings.ToLower(b.Currency)
}

// SaveBand stores or replaces the band of a position (the same position, level, country and currency is one band).
func (s *Service) SaveBand(ctx context.Context, org string, a Actor, b Band) (Band, error) {
	if err := s.confidentialHR(ctx, org, a); err != nil {
		return Band{}, err
	}
	b, err := cleanBand(b)
	if err != nil {
		return Band{}, err
	}
	b.ID = bandID(b)
	if err := s.put(ctx, org, KindBand, b.ID, "", "", a.ID, b); err != nil {
		return Band{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.band.save", "band", b.ID, map[string]any{"country": b.Country}) // never the position or the numbers
	return b, nil
}

// ImportBands reads a CSV (position, level, country, currency, period, min, mid, max, as_of, source) and stores the valid
// rows; the rejected rows come back by number with their code. Nothing is stored when no row is valid.
func (s *Service) ImportBands(ctx context.Context, org string, a Actor, data []byte) (saved int, rejected map[int]string, err error) {
	if err := s.confidentialHR(ctx, org, a); err != nil {
		return 0, nil, err
	}
	if len(data) == 0 || len(data) > 2<<20 {
		return 0, nil, coded(domain.ErrInvalid, "band_file")
	}
	r := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(data, []byte{0xEF, 0xBB, 0xBF})))
	r.FieldsPerRecord = -1
	r.LazyQuotes = true
	if first, _, ok := strings.Cut(string(data), "\n"); ok && strings.Count(first, ";") > strings.Count(first, ",") {
		r.Comma = ';'
	}
	grid, e := r.ReadAll()
	if e != nil || len(grid) < 2 {
		return 0, nil, coded(domain.ErrInvalid, "band_file")
	}
	col := map[string]int{}
	for i, h := range grid[0] {
		col[headerBand(h)] = i
	}
	for _, need := range []string{"position", "country", "currency", "min", "max", "as_of", "source"} {
		if _, ok := col[need]; !ok {
			return 0, nil, coded(domain.ErrInvalid, "band_columns")
		}
	}
	get := func(row []string, k string) string {
		if i, ok := col[k]; ok && i < len(row) {
			return strings.TrimSpace(row[i])
		}
		return ""
	}
	rejected = map[int]string{}
	var bands []Band
	for n, row := range grid[1:] {
		if len(row) == 0 || strings.TrimSpace(strings.Join(row, "")) == "" {
			continue
		}
		mn, _ := parseMoney(get(row, "min"))
		mx, _ := parseMoney(get(row, "max"))
		md, _ := parseMoney(get(row, "mid"))
		b, e := cleanBand(Band{Position: get(row, "position"), Level: get(row, "level"), Country: get(row, "country"), Currency: get(row, "currency"),
			Period: strings.ToLower(get(row, "period")), Min: mn, Mid: md, Max: mx, AsOf: get(row, "as_of"), Source: get(row, "source")})
		if e != nil {
			c, _ := domain.AsCoded(e)
			rejected[n+2] = c.Code
			continue
		}
		bands = append(bands, b)
	}
	if len(bands) == 0 {
		return 0, rejected, coded(domain.ErrInvalid, "band_none_valid")
	}
	for _, b := range bands {
		b.ID = bandID(b)
		if err := s.put(ctx, org, KindBand, b.ID, "", "", a.ID, b); err != nil {
			return saved, rejected, err
		}
		saved++
	}
	s.audit(ctx, org, a.ID, "hrlegal.band.import", "band", "", map[string]any{"saved": saved, "rejected": len(rejected)})
	return saved, rejected, nil
}

func headerBand(h string) string {
	switch normHeader(h) {
	case "puesto", "position", "cargo", "posicion":
		return "position"
	case "nivel", "level", "grado":
		return "level"
	case "pais", "country":
		return "country"
	case "moneda", "currency":
		return "currency"
	case "periodo", "period":
		return "period"
	case "minimo", "min", "minimum":
		return "min"
	case "medio", "punto medio", "mid", "midpoint":
		return "mid"
	case "maximo", "max", "maximum":
		return "max"
	case "vigencia", "vigente desde", "as of", "as_of", "fecha":
		return "as_of"
	case "fuente", "source":
		return "source"
	}
	return normHeader(h)
}

// Bands lists the bands: only the people HR named (and the payroll owners).
func (s *Service) Bands(ctx context.Context, org string, a Actor) ([]Band, error) {
	if err := s.confidentialHR(ctx, org, a); err != nil {
		return nil, err
	}
	out, err := loadAll[Band](ctx, s, org, KindBand)
	if err != nil {
		return nil, err
	}
	slices.SortFunc(out, func(x, y Band) int {
		return strings.Compare(posKey(x.Position)+x.Country, posKey(y.Position)+y.Country)
	})
	return out, nil
}

// BandCheck is where a salary falls against the band of its position.
type BandCheck struct {
	Found    bool    `json:"found"`
	Status   string  `json:"status,omitempty"` // below | within | above
	Min      float64 `json:"min,omitempty"`
	Max      float64 `json:"max,omitempty"`
	Compa    float64 `json:"compa_ratio,omitempty"` // salary / midpoint
	AsOf     string  `json:"as_of,omitempty"`
	Currency string  `json:"currency,omitempty"`
}

// findBand matches a position (and level when given) in a country and currency. A band with a level only matches a query
// with that level; a band without level matches any.
func findBand(bands []Band, position, level, country, currency string) (Band, bool) {
	var best Band
	found := false
	for _, b := range bands {
		if posKey(b.Position) != posKey(position) || !strings.EqualFold(b.Country, country) || (currency != "" && !strings.EqualFold(b.Currency, currency)) {
			continue
		}
		if b.Level != "" && posKey(b.Level) != posKey(level) {
			continue
		}
		if !found || b.AsOf > best.AsOf || (b.Level != "" && best.Level == "") {
			best, found = b, true
		}
	}
	return best, found
}

func compare(b Band, gross float64, period string) BandCheck {
	g := gross
	switch {
	case period == "annual" && b.Period == "monthly":
		g = gross / 12
	case period == "monthly" && b.Period == "annual":
		g = gross * 12
	}
	c := BandCheck{Found: true, Min: b.Min, Max: b.Max, AsOf: b.AsOf, Currency: b.Currency, Status: "within"}
	if b.Mid > 0 {
		c.Compa = math.Round(g/b.Mid*1000) / 1000
	}
	switch {
	case g < b.Min:
		c.Status = "below"
	case g > b.Max:
		c.Status = "above"
	}
	return c
}

// CheckSalary says where a gross salary falls against the band of the position. HR people only.
func (s *Service) CheckSalary(ctx context.Context, org string, a Actor, position, level, country, currency, period string, gross float64) (BandCheck, error) {
	if err := s.confidentialHR(ctx, org, a); err != nil {
		return BandCheck{}, err
	}
	if gross <= 0 || math.IsNaN(gross) {
		return BandCheck{}, coded(domain.ErrInvalid, "band_range")
	}
	bands, err := loadAll[Band](ctx, s, org, KindBand)
	if err != nil {
		return BandCheck{}, err
	}
	b, ok := findBand(bands, position, level, country, currency)
	if !ok {
		return BandCheck{}, nil
	}
	return compare(b, gross, strings.ToLower(period)), nil
}

// bandIndex loads the bands for the payroll review (the caller already is a payroll owner).
func (s *Service) bandIndex(ctx context.Context, org string) []Band {
	b, _ := loadAll[Band](ctx, s, org, KindBand)
	return b
}

func ftoa(f float64) string { return strconv.FormatFloat(f, 'f', -1, 64) }
