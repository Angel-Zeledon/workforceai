package salesops

import (
	"bytes"
	"context"
	"fmt"
	"sort"
	"strings"
	"time"
	"unicode"

	"github.com/google/uuid"
	"github.com/xuri/excelize/v2"

	"aiworkforce/backend/internal/pricelist"
	"aiworkforce/backend/internal/sdoc"
)

// Forecast in the company's own categories (C14). The categories, their order and names are the company's («Compromiso»,
// «Mejor caso», «Pipeline»...), not ours; a week's snapshot is compared with the previous one and the result leaves as an
// Excel in those names.

// ForecastConfig is what the department defines.
type ForecastConfig struct {
	OfficeID   string   `json:"office_id"`
	Categories []string `json:"categories"` // ordered: the first is the most certain
	Quota      float64  `json:"quota"`
	Period     string   `json:"period"` // "2026-Q4"
	Currency   string   `json:"currency"`
}

// Deal of a snapshot.
type Deal struct {
	ID        string  `json:"id"`
	Name      string  `json:"name"`
	Owner     string  `json:"owner"`
	Amount    float64 `json:"amount"`
	Category  string  `json:"category"`
	CloseDate string  `json:"close_date"`
	NextStep  string  `json:"next_step"`
}

// Snapshot is one week's forecast.
type Snapshot struct {
	ID       string             `json:"id"`
	OfficeID string             `json:"office_id"`
	At       time.Time          `json:"at"`
	Deals    []Deal             `json:"deals"`
	Totals   map[string]float64 `json:"totals"`
	Unknown  []string           `json:"unknown_categories,omitempty"` // categories in the file that the company did not define
}

// Move is a change against the previous snapshot.
type Move struct {
	Kind  string  `json:"kind"` // new | gone | category | amount
	Deal  string  `json:"deal"`
	From  string  `json:"from,omitempty"`
	To    string  `json:"to,omitempty"`
	Delta float64 `json:"delta,omitempty"`
}

// Report is the week against the week.
type Report struct {
	Snapshot   Snapshot           `json:"snapshot"`
	Previous   *Snapshot          `json:"previous,omitempty"`
	Delta      map[string]float64 `json:"delta"`
	Moves      []Move             `json:"moves"`
	Coverage   *float64           `json:"coverage,omitempty"` // (all categories except the first) / (quota - first category)
	AtRisk     []Deal             `json:"at_risk"`            // in the most certain category with no next step or a past close date
	Categories []string           `json:"categories"`
}

func (s *Service) SetForecastConfig(ctx context.Context, org string, c ForecastConfig) (ForecastConfig, error) {
	var cl []string
	seen := map[string]bool{}
	for _, x := range c.Categories {
		x = strings.TrimSpace(x)
		if x != "" && !seen[strings.ToLower(x)] {
			cl = append(cl, x)
			seen[strings.ToLower(x)] = true
		}
	}
	if len(cl) < 2 {
		return c, sdoc.Invalid("forecast_categories", "Define al menos dos categorías de pronóstico (por ejemplo «Compromiso» y «Pipeline»).")
	}
	c.Categories = cl
	return c, sdoc.PutJSON(ctx, s.Store, org, KindConfig, c.OfficeID, c.OfficeID, c, s.now())
}

func (s *Service) ForecastConfigOf(ctx context.Context, org, office string) (ForecastConfig, bool) {
	c, err := sdoc.GetJSON[ForecastConfig](ctx, s.Store, org, KindConfig, office)
	return c, err == nil
}

func k(h string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(h) {
		switch {
		case unicode.IsLetter(r) && r < 128 || unicode.IsDigit(r):
			b.WriteRune(r)
		case strings.ContainsRune("áéíóúñ", r):
			b.WriteRune(map[rune]rune{'á': 'a', 'é': 'e', 'í': 'i', 'ó': 'o', 'ú': 'u', 'ñ': 'n'}[r])
		}
	}
	return b.String()
}

// Load reads this week's deals from the CRM export (it needs a column with the forecast category), stores the snapshot
// and returns the report against the previous one.
func (s *Service) Load(ctx context.Context, org, office, name string, data []byte) (Report, error) {
	cfg, ok := s.ForecastConfigOf(ctx, org, office)
	if !ok {
		return Report{}, sdoc.Invalid("forecast_config", "Primero define las categorías de pronóstico de tu departamento.")
	}
	t, err := pricelist.ReadTable(name, data)
	if err != nil {
		return Report{}, err
	}
	if len(t) < 2 {
		return Report{}, sdoc.Invalid("forecast_empty", "El archivo no trae oportunidades.")
	}
	alias := map[string]string{"id": "id", "nombre": "name", "oportunidad": "name", "name": "name", "deal": "name", "propietario": "owner", "owner": "owner", "responsable": "owner",
		"monto": "amount", "amount": "amount", "importe": "amount", "valor": "amount", "categoria": "cat", "categoriadepronostico": "cat", "forecastcategory": "cat", "pronostico": "cat",
		"fechadecierre": "close", "closedate": "close", "cierre": "close", "siguientepaso": "next", "nextstep": "next"}
	col := map[string]int{}
	for i, h := range t[0] {
		if a, ok := alias[k(h)]; ok {
			if _, dup := col[a]; !dup {
				col[a] = i
			}
		}
	}
	if _, ok := col["cat"]; !ok {
		return Report{}, sdoc.Invalid("forecast_columns", "El archivo necesita una columna con la categoría de pronóstico de cada oportunidad.")
	}
	if _, ok := col["amount"]; !ok {
		return Report{}, sdoc.Invalid("forecast_columns", "El archivo necesita la columna del monto.")
	}
	get := func(r []string, key string) string {
		if i, ok := col[key]; ok && i < len(r) {
			return strings.TrimSpace(r[i])
		}
		return ""
	}
	canon := map[string]string{}
	for _, c := range cfg.Categories {
		canon[strings.ToLower(c)] = c
	}
	now := s.now()
	snap := Snapshot{ID: uuid.NewString(), OfficeID: office, At: now, Totals: map[string]float64{}}
	unknown := map[string]bool{}
	for n, r := range t[1:] {
		amt, err := pricelist.ParseNumber(get(r, "amount"))
		if err != nil {
			continue
		}
		d := Deal{ID: get(r, "id"), Name: get(r, "name"), Owner: get(r, "owner"), Amount: amt, NextStep: get(r, "next")}
		if d.ID == "" {
			d.ID = fmt.Sprintf("fila-%d", n+2)
		}
		if cd, ok, _ := sdoc.ParseDate(get(r, "close")); ok {
			d.CloseDate = cd
		}
		raw := get(r, "cat")
		if c, ok := canon[strings.ToLower(raw)]; ok {
			d.Category = c
		} else {
			d.Category = raw
			unknown[raw] = true
		}
		snap.Totals[d.Category] += amt
		snap.Deals = append(snap.Deals, d)
	}
	for u := range unknown {
		snap.Unknown = append(snap.Unknown, u)
	}
	sort.Strings(snap.Unknown)
	prev := s.lastSnapshot(ctx, org, office)
	if err := sdoc.PutJSON(ctx, s.Store, org, KindForecast, snap.ID, office, snap, now); err != nil {
		return Report{}, err
	}
	return s.report(cfg, snap, prev), nil
}

func (s *Service) lastSnapshot(ctx context.Context, org, office string) *Snapshot {
	all, _ := sdoc.ListJSON[Snapshot](ctx, s.Store, org, KindForecast)
	var last *Snapshot
	for i := range all {
		if all[i].OfficeID == office {
			last = &all[i]
		}
	}
	return last
}

func (s *Service) report(cfg ForecastConfig, snap Snapshot, prev *Snapshot) Report {
	rp := Report{Snapshot: snap, Previous: prev, Delta: map[string]float64{}, Moves: []Move{}, AtRisk: []Deal{}, Categories: cfg.Categories}
	for _, c := range cfg.Categories {
		rp.Delta[c] = snap.Totals[c]
		if prev != nil {
			rp.Delta[c] -= prev.Totals[c]
		}
	}
	if prev != nil {
		old := map[string]Deal{}
		for _, d := range prev.Deals {
			old[d.ID] = d
		}
		cur := map[string]bool{}
		for _, d := range snap.Deals {
			cur[d.ID] = true
			o, had := old[d.ID]
			switch {
			case !had:
				rp.Moves = append(rp.Moves, Move{Kind: "new", Deal: d.Name, To: d.Category, Delta: d.Amount})
			case o.Category != d.Category:
				rp.Moves = append(rp.Moves, Move{Kind: "category", Deal: d.Name, From: o.Category, To: d.Category, Delta: d.Amount})
			case o.Amount != d.Amount:
				rp.Moves = append(rp.Moves, Move{Kind: "amount", Deal: d.Name, Delta: d.Amount - o.Amount})
			}
		}
		for _, d := range prev.Deals {
			if !cur[d.ID] {
				rp.Moves = append(rp.Moves, Move{Kind: "gone", Deal: d.Name, From: d.Category, Delta: -d.Amount})
			}
		}
	}
	if len(cfg.Categories) > 0 {
		top := cfg.Categories[0]
		rest := 0.0
		for _, c := range cfg.Categories[1:] {
			rest += snap.Totals[c]
		}
		if gap := cfg.Quota - snap.Totals[top]; cfg.Quota > 0 && gap > 0 {
			cv := float64(int(rest/gap*100+0.5)) / 100
			rp.Coverage = &cv
		}
		today := s.now().Format(sdoc.DateLayout)
		for _, d := range snap.Deals {
			if d.Category == top && (d.NextStep == "" || d.CloseDate != "" && d.CloseDate < today) {
				rp.AtRisk = append(rp.AtRisk, d)
			}
		}
	}
	return rp
}

// XLSX is the report as a workbook in the company's category names.
func (r Report) XLSX() ([]byte, error) {
	f := excelize.NewFile()
	defer f.Close()
	sh := "Pronóstico"
	_ = f.SetSheetName("Sheet1", sh)
	_ = f.SetSheetRow(sh, "A1", &[]string{"Categoría", "Esta semana", "Semana anterior", "Cambio"})
	for i, c := range r.Categories {
		prev := 0.0
		if r.Previous != nil {
			prev = r.Previous.Totals[c]
		}
		_ = f.SetSheetRow(sh, fmt.Sprintf("A%d", i+2), &[]any{c, r.Snapshot.Totals[c], prev, r.Delta[c]})
	}
	_, _ = f.NewSheet("Oportunidades")
	_ = f.SetSheetRow("Oportunidades", "A1", &[]string{"Oportunidad", "Propietario", "Monto", "Categoría", "Cierre", "Siguiente paso"})
	for i, d := range r.Snapshot.Deals {
		_ = f.SetSheetRow("Oportunidades", fmt.Sprintf("A%d", i+2), &[]any{d.Name, d.Owner, d.Amount, d.Category, d.CloseDate, d.NextStep})
	}
	_, _ = f.NewSheet("Cambios")
	_ = f.SetSheetRow("Cambios", "A1", &[]string{"Tipo", "Oportunidad", "De", "A", "Monto"})
	for i, m := range r.Moves {
		_ = f.SetSheetRow("Cambios", fmt.Sprintf("A%d", i+2), &[]any{m.Kind, m.Deal, m.From, m.To, m.Delta})
	}
	var buf bytes.Buffer
	if err := f.Write(&buf); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}
