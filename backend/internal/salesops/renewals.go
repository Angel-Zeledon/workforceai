// Package salesops holds two routines of the sales team: the renewals calendar with its plan (C15) and the forecast in
// the company's own categories and Excel (C14), both of ventas-y-servicio.md.
package salesops

import (
	"context"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/google/uuid"

	"aiworkforce/backend/internal/policy"
	"aiworkforce/backend/internal/pricelist"
	"aiworkforce/backend/internal/sdoc"
)

const (
	KindContract = "renewal_contract"
	KindPlan     = "renewal_plan"
	KindForecast = "forecast_snapshot"
	KindConfig   = "forecast_config"
)

// Milestones are the days before the end of a contract at which the renewal is worked.
var Milestones = []int{120, 90, 60, 30}

// Contract is one contract that ends and may renew.
type Contract struct {
	ID       string  `json:"id"`
	OfficeID string  `json:"office_id"`
	Customer string  `json:"customer"`
	Product  string  `json:"product"`
	EndDate  string  `json:"end_date"`
	Value    float64 `json:"value"`
	Currency string  `json:"currency"`
	OwnerID  string  `json:"owner_id"`
	Source   string  `json:"source"` // csv | crm | manual
}

// Milestone is one T-n date of a contract.
type Milestone struct {
	ContractID string  `json:"contract_id"`
	Customer   string  `json:"customer"`
	T          int     `json:"t"` // days before the end
	Date       string  `json:"date"`
	State      string  `json:"state"` // past | due (this week) | upcoming
	OwnerID    string  `json:"owner_id"`
	Value      float64 `json:"value"`
}

// Plan is the renewal plan of one contract, with the three teams that take part.
type Plan struct {
	ID            string  `json:"id"`
	ContractID    string  `json:"contract_id"`
	OfficeID      string  `json:"office_id"`
	SalesOwner    string  `json:"sales_owner"`
	CSOwner       string  `json:"cs_owner"`
	FinanceOwner  string  `json:"finance_owner"`
	IncreasePct   float64 `json:"increase_pct"`
	DiscountPct   float64 `json:"discount_pct"`
	Notes         string  `json:"notes"`
	NeedsApproval bool    `json:"needs_approval"`
	Approver      string  `json:"approver,omitempty"`
	Reason        string  `json:"approval_reason,omitempty"`
	Status        string  `json:"status"` // draft | pending_approval | approved
	ApprovedBy    string  `json:"approved_by,omitempty"`
}

// Guardrails of a renewal.
type Guardrails struct {
	MaxIncreasePct float64 `json:"max_increase_pct"` // an increase above this goes to the matrix (0 = 10)
}

// Service holds the rules.
type Service struct {
	Store sdoc.Store
	Now   func() time.Time
	// Governance gives the authority matrix of the company (discount tiers, extended matrix); nil = defaults.
	Governance func(ctx context.Context, org string) *policy.Governance
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

// ImportContracts reads a CSV or Excel of contracts (customer, end date, value, owner, product).
func (s *Service) ImportContracts(ctx context.Context, org, office, name string, data []byte) ([]Contract, []string, error) {
	t, err := pricelist.ReadTable(name, data)
	if err != nil {
		return nil, nil, err
	}
	if len(t) < 2 {
		return nil, nil, sdoc.Invalid("contracts_empty", "El archivo no trae contratos.")
	}
	col := map[string]int{}
	alias := map[string]string{"cliente": "customer", "customer": "customer", "cuenta": "customer", "account": "customer", "producto": "product", "product": "product",
		"fechadefin": "end", "fin": "end", "vencimiento": "end", "vence": "end", "enddate": "end", "fechadevencimiento": "end", "vigenciahasta": "end", "finvigencia": "end",
		"valor": "value", "monto": "value", "value": "value", "importe": "value", "arr": "value", "moneda": "currency", "currency": "currency",
		"propietario": "owner", "owner": "owner", "responsable": "owner", "vendedor": "owner", "dueno": "owner"}
	for i, h := range t[0] {
		var b strings.Builder
		for _, r := range strings.ToLower(h) {
			if r >= 'a' && r <= 'z' || r >= '0' && r <= '9' {
				b.WriteRune(r)
			} else if strings.ContainsRune("áéíóúñ", r) {
				b.WriteRune(map[rune]rune{'á': 'a', 'é': 'e', 'í': 'i', 'ó': 'o', 'ú': 'u', 'ñ': 'n'}[r])
			}
		}
		if k, ok := alias[b.String()]; ok {
			if _, dup := col[k]; !dup {
				col[k] = i
			}
		}
	}
	if _, ok := col["customer"]; !ok {
		return nil, nil, sdoc.Invalid("contracts_columns", "Falta la columna del cliente.")
	}
	if _, ok := col["end"]; !ok {
		return nil, nil, sdoc.Invalid("contracts_columns", "Falta la columna de la fecha de fin o vencimiento.")
	}
	get := func(r []string, k string) string {
		if i, ok := col[k]; ok && i < len(r) {
			return strings.TrimSpace(r[i])
		}
		return ""
	}
	var out []Contract
	var issues []string
	now := s.now()
	for n, r := range t[1:] {
		if get(r, "customer") == "" {
			continue
		}
		end, ok, err := sdoc.ParseDate(get(r, "end"))
		if err != nil || !ok {
			issues = append(issues, fmt.Sprintf("fila %d: fecha de fin no válida", n+2))
			continue
		}
		c := Contract{ID: uuid.NewString(), OfficeID: office, Customer: get(r, "customer"), Product: get(r, "product"), EndDate: end, OwnerID: get(r, "owner"),
			Currency: strings.ToUpper(get(r, "currency")), Source: "csv"}
		if c.Currency == "" {
			c.Currency = "MXN"
		}
		if v := get(r, "value"); v != "" {
			x, err := pricelist.ParseNumber(v)
			if err != nil {
				issues = append(issues, fmt.Sprintf("fila %d: valor no válido", n+2))
				continue
			}
			c.Value = x
		}
		if err := sdoc.PutJSON(ctx, s.Store, org, KindContract, c.ID, office, c, now); err != nil {
			return out, issues, err
		}
		out = append(out, c)
	}
	return out, issues, nil
}

// Calendar returns the T-120/90/60/30 milestones of the department's contracts that have not ended, nearest first.
// A milestone is "past" when its date is behind, "due" when it falls in the next 7 days.
func (s *Service) Calendar(ctx context.Context, org, office string) ([]Milestone, error) {
	all, err := sdoc.ListJSON[Contract](ctx, s.Store, org, KindContract)
	if err != nil {
		return nil, err
	}
	today, _ := time.Parse(sdoc.DateLayout, s.now().Format(sdoc.DateLayout))
	var out []Milestone
	for _, c := range all {
		if c.OfficeID != office {
			continue
		}
		end, err := time.Parse(sdoc.DateLayout, c.EndDate)
		if err != nil || end.Before(today) {
			continue
		}
		for _, n := range Milestones {
			d := end.AddDate(0, 0, -n)
			st := "upcoming"
			switch {
			case d.Before(today):
				st = "past"
			case d.Sub(today) <= 7*24*time.Hour:
				st = "due"
			}
			out = append(out, Milestone{ContractID: c.ID, Customer: c.Customer, T: n, Date: d.Format(sdoc.DateLayout), State: st, OwnerID: c.OwnerID, Value: c.Value})
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].Date < out[j].Date })
	return out, nil
}

// SavePlan stores the renewal plan. An increase above the guardrail, or a discount above the tiers of the authority
// matrix, is not rejected: it needs the approver the matrix names (the plan stays pending until they approve).
func (s *Service) SavePlan(ctx context.Context, org, office string, p Plan, g Guardrails) (Plan, error) {
	c, err := sdoc.GetJSON[Contract](ctx, s.Store, org, KindContract, p.ContractID)
	if err != nil || c.OfficeID != office {
		return p, sdoc.NotFound("Ese contrato")
	}
	if p.SalesOwner == "" {
		return p, sdoc.Invalid("plan_owner", "Un plan de renovación necesita un responsable de ventas.")
	}
	if p.IncreasePct < -100 || p.IncreasePct > 300 || p.DiscountPct < 0 || p.DiscountPct >= 100 {
		return p, sdoc.Invalid("plan_pct", "El alza o el descuento no tienen sentido.")
	}
	max := g.MaxIncreasePct
	if max <= 0 {
		max = 10
	}
	p.NeedsApproval, p.Reason, p.Approver = false, "", ""
	if p.IncreasePct > max {
		p.NeedsApproval, p.Reason, p.Approver = true, fmt.Sprintf("el alza de %.1f%% pasa el límite de %.1f%%", p.IncreasePct, max), "dept_lead"
	}
	var gov *policy.Governance
	if s.Governance != nil {
		gov = s.Governance(ctx, org)
	}
	if p.DiscountPct > 0 {
		pc := gov.PriceRequirement("renewal", "create", map[string]any{"descuento": p.DiscountPct, "cliente": c.Customer, "producto": c.Product})
		if pc.Triggered {
			p.NeedsApproval, p.Reason, p.Approver = true, pc.Reason, string(pc.Approver.Kind)
		}
	}
	if p.ID == "" {
		p.ID = uuid.NewString()
	}
	p.OfficeID = office
	p.Status = "draft"
	if p.NeedsApproval {
		p.Status = "pending_approval"
	}
	return p, sdoc.PutJSON(ctx, s.Store, org, KindPlan, p.ID, office, p, s.now())
}

// ApprovePlan approves a plan that needed it (the API checks the person is the approver the matrix names).
func (s *Service) ApprovePlan(ctx context.Context, org, office, id, actor string) (Plan, error) {
	p, err := sdoc.GetJSON[Plan](ctx, s.Store, org, KindPlan, id)
	if err != nil || p.OfficeID != office {
		return p, sdoc.NotFound("Ese plan")
	}
	if p.SalesOwner == actor {
		return p, sdoc.Forbidden("plan_self", "Quien arma el plan no aprueba su propio alza o descuento.")
	}
	p.Status, p.ApprovedBy = "approved", actor
	return p, sdoc.PutJSON(ctx, s.Store, org, KindPlan, p.ID, office, p, s.now())
}
