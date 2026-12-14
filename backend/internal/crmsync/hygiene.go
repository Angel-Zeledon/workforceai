package crmsync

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
	"golang.org/x/text/runes"
	"golang.org/x/text/transform"
	"golang.org/x/text/unicode/norm"

	"aiworkforce/backend/internal/pricelist"
	"aiworkforce/backend/internal/sdoc"
)

// Record is one opportunity as read from the CRM or from its export.
type Record struct {
	ID           string  `json:"id"`
	Name         string  `json:"name"`
	Account      string  `json:"account"`
	OwnerID      string  `json:"owner_id"`
	Stage        string  `json:"stage"`
	Amount       float64 `json:"amount"`
	CloseDate    string  `json:"close_date"`
	NextStep     string  `json:"next_step"`
	LastActivity string  `json:"last_activity"` // day of the last logged activity
	Notes        string  `json:"notes"`
}

// Rules of the weekly review, written by the department.
type Rules struct {
	StaleDays    int      `json:"stale_days"` // no activity for this many days (default 21)
	MinAmount    float64  `json:"min_amount"` // amounts outside [min, max] are flagged (0 = not checked)
	MaxAmount    float64  `json:"max_amount"`
	StaleStage   string   `json:"stale_stage"`   // the stage the company uses for a deal that went cold ("" = no stage change proposed)
	PushDays     int      `json:"push_days"`     // an overdue close date is proposed this many days ahead (default 30)
	Required     []string `json:"required"`      // fields that must not be empty: next_step, close_date, amount, owner
	ClosedStages []string `json:"closed_stages"` // stages that are over (not reviewed)
}

// Finding kinds.
const (
	NoNextStep   = "no_next_step"
	OverdueClose = "overdue_close"
	Stale        = "stale"
	AmountRange  = "amount_out_of_range"
	Duplicate    = "duplicate"
	MissingField = "missing_field"
)

// Finding is one problem of one deal.
type Finding struct {
	Kind     string `json:"kind"`
	RecordID string `json:"record_id"`
	Name     string `json:"name"`
	OwnerID  string `json:"owner_id"`
	Detail   string `json:"detail"` // Spanish, for the audit and the spreadsheet
	// Args are the values of the sentence (Kind says which one): the screens write it in the person's language.
	Args []string `json:"args,omitempty"`
}

// Review is the weekly pipeline review.
type Review struct {
	ID       string         `json:"id"`
	OfficeID string         `json:"office_id"`
	At       time.Time      `json:"at"`
	Records  int            `json:"records"`
	Findings []Finding      `json:"findings"`
	Changes  []Change       `json:"changes"` // proposed, approvable in batch by each owner
	ByOwner  map[string]int `json:"by_owner"`
}

func fold(s string) string {
	t := transform.Chain(norm.NFD, runes.Remove(runes.In(unicode.Mn)), norm.NFC)
	out, _, _ := transform.String(t, strings.ToLower(s))
	return strings.Join(strings.Fields(out), " ")
}

var recHeaders = map[string]string{
	"id": "id", "idoportunidad": "id", "opportunityid": "id", "dealid": "id",
	"nombre": "name", "name": "name", "oportunidad": "name", "deal": "name", "dealname": "name", "opportunityname": "name",
	"cuenta": "account", "account": "account", "cliente": "account", "empresa": "account", "company": "account",
	"propietario": "owner", "owner": "owner", "dueno": "owner", "responsable": "owner", "ownerid": "owner", "vendedor": "owner",
	"etapa": "stage", "stage": "stage", "fase": "stage", "dealstage": "stage", "stagename": "stage",
	"monto": "amount", "amount": "amount", "importe": "amount", "valor": "amount", "value": "amount",
	"fechadecierre": "close", "closedate": "close", "cierre": "close", "fechacierre": "close", "fechaestimadadecierre": "close",
	"siguientepaso": "next", "nextstep": "next", "proximopaso": "next", "siguienteaccion": "next",
	"ultimaactividad": "last", "lastactivity": "last", "ultimocontacto": "last", "lastactivitydate": "last",
	"notas": "notes", "notes": "notes", "descripcion": "notes", "description": "notes",
}

func headerKey(s string) string {
	var b strings.Builder
	for _, r := range fold(s) {
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			b.WriteRune(r)
		}
	}
	return b.String()
}

// ParseRecords reads an export of the CRM (CSV or xlsx) into records.
func ParseRecords(name string, data []byte) ([]Record, error) {
	table, err := pricelist.ReadTable(name, data)
	if err != nil {
		return nil, err
	}
	if len(table) < 2 {
		return nil, sdoc.Invalid("crm_export_empty", "La exportación del CRM no trae oportunidades.")
	}
	col := map[string]int{}
	for i, h := range table[0] {
		if k, ok := recHeaders[headerKey(h)]; ok {
			if _, dup := col[k]; !dup {
				col[k] = i
			}
		}
	}
	if _, ok := col["name"]; !ok {
		if _, ok := col["id"]; !ok {
			return nil, sdoc.Invalid("crm_export_columns", "No encontré la columna del nombre de la oportunidad.")
		}
	}
	get := func(r []string, k string) string {
		if i, ok := col[k]; ok && i < len(r) {
			return strings.TrimSpace(r[i])
		}
		return ""
	}
	var out []Record
	for n, r := range table[1:] {
		rec := Record{ID: get(r, "id"), Name: get(r, "name"), Account: get(r, "account"), OwnerID: get(r, "owner"), Stage: get(r, "stage"),
			NextStep: get(r, "next"), Notes: get(r, "notes")}
		if rec.ID == "" && rec.Name == "" {
			continue
		}
		if rec.ID == "" {
			rec.ID = fmt.Sprintf("fila-%d", n+2)
		}
		if v := get(r, "amount"); v != "" {
			if x, err := pricelist.ParseNumber(v); err == nil {
				rec.Amount = x
			}
		}
		if d, ok, err := sdoc.ParseDate(get(r, "close")); err == nil && ok {
			rec.CloseDate = d
		}
		if d, ok, err := sdoc.ParseDate(get(r, "last")); err == nil && ok {
			rec.LastActivity = d
		}
		out = append(out, rec)
	}
	return out, nil
}

// Review runs the weekly pipeline review over the records of a department and stores the proposed changes it can
// make for sure (a new close date for an overdue deal, the company's "cold" stage for a stale one). What only a
// person knows (the next step, the amount) stays a finding for the owner. Nothing here writes to the CRM.
func (s *Service) Review(ctx context.Context, org, office, actor string, recs []Record, rules Rules) (Review, error) {
	now := s.now()
	if rules.StaleDays <= 0 {
		rules.StaleDays = 21
	}
	if rules.PushDays <= 0 {
		rules.PushDays = 30
	}
	today := now.Format(sdoc.DateLayout)
	closed := map[string]bool{}
	for _, c := range rules.ClosedStages {
		closed[fold(c)] = true
	}
	for _, c := range []string{"closed won", "closed lost", "ganada", "perdida", "cerrada ganada", "cerrada perdida", "won", "lost"} {
		closed[c] = true
	}
	rv := Review{ID: uuid.NewString(), OfficeID: office, At: now, Records: len(recs), Findings: []Finding{}, Changes: []Change{}, ByOwner: map[string]int{}}
	add := func(r Record, kind, detail string, args ...string) {
		rv.Findings = append(rv.Findings, Finding{Kind: kind, RecordID: r.ID, Name: r.Name, OwnerID: r.OwnerID, Detail: detail, Args: args})
		rv.ByOwner[r.OwnerID]++
	}
	seen := map[string]string{}
	batch := uuid.NewString()
	propose := func(r Record, field, old, nw, why, code string, args ...string) {
		c, err := s.Propose(ctx, org, office, ProposeInput{Object: "opportunity", RecordID: r.ID, RecordName: r.Name, OwnerID: r.OwnerID,
			Field: field, OldValue: old, NewValue: nw, Reason: why, ReasonCode: code, ReasonArgs: args, Source: "hygiene", BatchID: batch})
		if err == nil {
			rv.Changes = append(rv.Changes, c)
		}
	}
	for _, r := range recs {
		if closed[fold(r.Stage)] {
			continue
		}
		key := fold(r.Account) + "|" + fold(r.Name)
		if prev, dup := seen[key]; dup && key != "|" {
			add(r, Duplicate, "Parece repetida con "+prev, prev)
		}
		seen[key] = r.ID
		if r.NextStep == "" {
			add(r, NoNextStep, "No tiene siguiente paso: el dueño debe escribirlo.")
		}
		if r.CloseDate != "" && r.CloseDate < today {
			add(r, OverdueClose, "La fecha de cierre ya pasó ("+r.CloseDate+").", r.CloseDate)
			if nd := now.AddDate(0, 0, rules.PushDays).Format(sdoc.DateLayout); true {
				propose(r, "close_date", r.CloseDate, nd, "Fecha vencida: se propone moverla "+fmt.Sprint(rules.PushDays)+" días; el dueño confirma o corrige.", "overdue_push", fmt.Sprint(rules.PushDays))
			}
		}
		if r.LastActivity != "" {
			if t, err := time.Parse(sdoc.DateLayout, r.LastActivity); err == nil && int(now.Sub(t).Hours()/24) > rules.StaleDays {
				add(r, Stale, fmt.Sprintf("Sin actividad desde hace %d días.", int(now.Sub(t).Hours()/24)), fmt.Sprint(int(now.Sub(t).Hours()/24)))
				if rules.StaleStage != "" && fold(r.Stage) != fold(rules.StaleStage) {
					propose(r, "stage", r.Stage, rules.StaleStage, "Sin actividad: pasa a la etapa de oportunidades frías de la empresa.", "stale_cold")
				}
			}
		}
		if (rules.MinAmount > 0 && r.Amount < rules.MinAmount) || (rules.MaxAmount > 0 && r.Amount > rules.MaxAmount) {
			add(r, AmountRange, fmt.Sprintf("El monto %.2f está fuera del rango esperado.", r.Amount), fmt.Sprintf("%.2f", r.Amount))
		}
		for _, f := range rules.Required {
			empty := map[string]bool{"next_step": r.NextStep == "", "close_date": r.CloseDate == "", "amount": r.Amount == 0, "owner": r.OwnerID == ""}[strings.ToLower(f)]
			if empty && strings.ToLower(f) != "next_step" {
				add(r, MissingField, "Falta el campo obligatorio «"+f+"».", strings.ToLower(f))
			}
		}
	}
	if err := sdoc.PutJSON(ctx, s.Store, org, "crm_review", rv.ID, office, rv, now); err != nil {
		return rv, err
	}
	s.audit(ctx, org, actor, "crm.review_run", rv.ID, map[string]any{"records": rv.Records, "findings": len(rv.Findings), "changes": len(rv.Changes)})
	return rv, nil
}

// XLSX is the review in the department's own spreadsheet form: one sheet of findings, one of proposed changes.
func (r Review) XLSX() ([]byte, error) {
	f := excelize.NewFile()
	defer f.Close()
	sh := "Hallazgos"
	_ = f.SetSheetName("Sheet1", sh)
	_ = f.SetSheetRow(sh, "A1", &[]string{"Oportunidad", "Dueño", "Tipo", "Detalle"})
	for i, x := range r.Findings {
		_ = f.SetSheetRow(sh, fmt.Sprintf("A%d", i+2), &[]string{x.Name, x.OwnerID, x.Kind, x.Detail})
	}
	_, _ = f.NewSheet("Cambios propuestos")
	_ = f.SetSheetRow("Cambios propuestos", "A1", &[]string{"Oportunidad", "Dueño", "Campo", "Valor actual", "Valor propuesto", "Motivo"})
	ch := append([]Change(nil), r.Changes...)
	sort.SliceStable(ch, func(i, j int) bool { return ch[i].OwnerID < ch[j].OwnerID })
	for i, c := range ch {
		_ = f.SetSheetRow("Cambios propuestos", fmt.Sprintf("A%d", i+2), &[]string{c.RecordName, c.OwnerID, c.Field, c.OldValue, c.NewValue, c.Reason})
	}
	var buf bytes.Buffer
	if err := f.Write(&buf); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

var _ = context.Background
