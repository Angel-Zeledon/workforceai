package procurement

import (
	"context"
	"slices"
	"sync"
)

// Mem is the Store in memory (the demo without Postgres and the tests).
type Mem struct {
	mu       sync.Mutex
	invoices map[string][]Invoice
	plans    map[string]map[int]Plan
}

// NewMem returns an empty store.
func NewMem() *Mem { return &Mem{invoices: map[string][]Invoice{}, plans: map[string]map[int]Plan{}} }

var _ Store = (*Mem)(nil)

func (m *Mem) AddInvoice(_ context.Context, org string, in Invoice) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, o := range m.invoices[org] {
		if o.Number == in.Number {
			return ErrDuplicate
		}
	}
	m.invoices[org] = append(m.invoices[org], in)
	return nil
}

func (m *Mem) Invoices(_ context.Context, org string) ([]Invoice, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := slices.Clone(m.invoices[org])
	slices.Reverse(out)
	return out, nil
}

func (m *Mem) GetInvoice(_ context.Context, org, id string) (Invoice, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, o := range m.invoices[org] {
		if o.ID == id {
			return o, nil
		}
	}
	return Invoice{}, ErrNotFound
}

func (m *Mem) SetInvoiceStatus(_ context.Context, org, id, from string, to Invoice) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i, o := range m.invoices[org] {
		if o.ID == id {
			if o.Status != from {
				return false, nil
			}
			m.invoices[org][i] = to
			return true, nil
		}
	}
	return false, ErrNotFound
}

func (m *Mem) Plan(_ context.Context, org string, year int) (Plan, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	p, ok := m.plans[org][year]
	p.Lines = slices.Clone(p.Lines)
	return p, ok, nil
}

func (m *Mem) Plans(_ context.Context, org string) ([]Plan, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Plan
	for _, p := range m.plans[org] {
		p.Lines = slices.Clone(p.Lines)
		out = append(out, p)
	}
	slices.SortFunc(out, func(a, b Plan) int { return a.FiscalYear - b.FiscalYear })
	return out, nil
}

func (m *Mem) SavePlan(_ context.Context, org string, p Plan, from string) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.plans[org] == nil {
		m.plans[org] = map[int]Plan{}
	}
	cur, exists := m.plans[org][p.FiscalYear]
	if from != "" && (!exists || cur.Status != from) || from == "" && exists {
		return false, nil
	}
	p.Lines = slices.Clone(p.Lines)
	m.plans[org][p.FiscalYear] = p
	return true, nil
}
