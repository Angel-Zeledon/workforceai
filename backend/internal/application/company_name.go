package application

import (
	"context"
	"sync"
	"time"
)

// OrgNamer reads an organization's display name (auth.Store.OrgName in production).
type OrgNamer func(ctx context.Context, orgID string) (string, error)

type companyNames struct {
	mu    sync.Mutex
	namer OrgNamer
	cache map[string]companyName
}

type companyName struct {
	name string
	at   time.Time
}

// SetOrgNamer lets the agents know the name of the company they work for (signatures, letters). Optional.
func (o *Orchestrator) SetOrgNamer(fn OrgNamer) {
	o.company.mu.Lock()
	defer o.company.mu.Unlock()
	o.company.namer, o.company.cache = fn, map[string]companyName{}
}

// companyName is the cached (10 min) name of the organization of ctx; "" when unknown.
func (o *Orchestrator) companyName(ctx context.Context) string {
	org := o.org(ctx)
	o.company.mu.Lock()
	fn := o.company.namer
	if c, ok := o.company.cache[org]; ok && time.Since(c.at) < 10*time.Minute {
		o.company.mu.Unlock()
		return c.name
	}
	o.company.mu.Unlock()
	if fn == nil {
		return ""
	}
	name, err := fn(ctx, org)
	if err != nil {
		return ""
	}
	o.company.mu.Lock()
	o.company.cache[org] = companyName{name: name, at: time.Now()}
	o.company.mu.Unlock()
	return name
}
