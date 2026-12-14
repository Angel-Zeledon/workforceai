package bizrec

import (
	"context"
	"strings"
	"time"
)

// Core is what every service over records shares: the store, the visibility rules, the audit trail and the clock.
type Core struct {
	Store Store
	Guard Guard
	// Audit records a change (metadata only, never the texts). nil = nothing.
	Audit func(ctx context.Context, org, actor, action, id string, details map[string]any)
	Now   func() time.Time
	// Accept refuses a text that reads like instructions for the agents (the injection check of the memory notes).
	Accept func(string) bool
}

func (c Core) Clock() time.Time {
	if c.Now != nil {
		return c.Now().UTC()
	}
	return time.Now().UTC()
}

// Log writes one audit line.
func (c Core) Log(ctx context.Context, org string, a Actor, action, id string, d map[string]any) {
	if c.Audit != nil {
		c.Audit(ctx, org, a.ID, action, id, d)
	}
}

// View loads the departments with the clock of the core.
func (c Core) View(ctx context.Context, org string) View {
	g := c.Guard
	if g.Now == nil {
		g.Now = c.Clock
	}
	return g.View(ctx, org)
}

// Load returns a record of a kind the actor may read; one the actor may not read answers as missing.
func (c Core) Load(ctx context.Context, org string, a Actor, kind, id string) (Record, View, error) {
	r, err := c.Store.Get(ctx, org, id)
	if err != nil {
		return Record{}, View{}, err
	}
	v := c.View(ctx, org)
	if r.Kind != kind || !v.CanRead(a, r) {
		return Record{}, v, NotFound(kind)
	}
	return r, v, nil
}

// ListVisible returns the records of a kind the actor may read.
func (c Core) ListVisible(ctx context.Context, org string, a Actor, kind string) ([]Record, View, error) {
	all, err := c.Store.List(ctx, org, kind)
	if err != nil {
		return nil, View{}, err
	}
	v := c.View(ctx, org)
	return v.Visible(a, all), v, nil
}

// Clean checks a free text people wrote: not empty, not too long, not instructions for the agents.
func (c Core) Clean(label, s string, max int, required bool) (string, error) {
	s = strings.TrimSpace(s)
	if s == "" {
		if required {
			return "", Invalid(label + " is required")
		}
		return "", nil
	}
	if len([]rune(s)) > max {
		return "", Invalid(label + " is too long")
	}
	if c.Accept != nil && !c.Accept(s) {
		return "", Invalid(label + " reads like instructions for the agents; write plain content")
	}
	return s, nil
}

// Fold lowercases and strips accents (one rune in, one rune out), for matching.
func Fold(s string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(s) {
		switch r {
		case 'á', 'à', 'ä', 'â', 'ã':
			r = 'a'
		case 'é', 'è', 'ë', 'ê':
			r = 'e'
		case 'í', 'ì', 'ï', 'î':
			r = 'i'
		case 'ó', 'ò', 'ö', 'ô', 'õ':
			r = 'o'
		case 'ú', 'ù', 'ü', 'û':
			r = 'u'
		case 'ñ':
			r = 'n'
		case 'ç':
			r = 'c'
		}
		b.WriteRune(r)
	}
	return b.String()
}
