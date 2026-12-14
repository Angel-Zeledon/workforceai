package connections

import (
	"context"
	"sort"
	"sync"
	"time"
)

// MemStore is an in-memory Store (simulation without Postgres, tests).
type MemStore struct {
	mu     sync.Mutex
	conns  map[string]Connection // org/id
	grants []Grant
	usage  []Usage
	states map[string]OAuthState
	used   map[string]bool
	holds  map[string]Hold // org/id
	utok   map[string]UserToken
}

// NewMemStore creates an empty store.
func NewMemStore() *MemStore {
	return &MemStore{conns: map[string]Connection{}, states: map[string]OAuthState{}, used: map[string]bool{}, holds: map[string]Hold{}}
}

func key(org, id string) string { return org + "/" + id }

func (m *MemStore) CreateConnection(_ context.Context, c Connection) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.conns[key(c.OrgID, c.ID)]; ok {
		return ErrConflict
	}
	m.conns[key(c.OrgID, c.ID)] = c
	return nil
}

func (m *MemStore) GetConnection(_ context.Context, org, id string) (Connection, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.conns[key(org, id)]
	if !ok {
		return Connection{}, ErrNotFound
	}
	return c, nil
}

func (m *MemStore) UpdateConnection(_ context.Context, c Connection) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.conns[key(c.OrgID, c.ID)]; !ok {
		return ErrNotFound
	}
	m.conns[key(c.OrgID, c.ID)] = c
	return nil
}

func (m *MemStore) ListConnections(_ context.Context, org, provider, status string) ([]Connection, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Connection
	for _, c := range m.conns {
		if c.OrgID == org && (provider == "" || c.Provider == provider) && (status == "" || c.Status == status) {
			out = append(out, c)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.Before(out[j].CreatedAt) })
	return out, nil
}

func (m *MemStore) PutOAuthState(_ context.Context, s OAuthState) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.states[s.StateHash] = s
	return nil
}

func (m *MemStore) ConsumeOAuthState(_ context.Context, h string, now time.Time) (OAuthState, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	s, ok := m.states[h]
	if !ok || m.used[h] || now.After(s.ExpiresAt) {
		return OAuthState{}, ErrNotFound
	}
	m.used[h] = true
	return s, nil
}

var _ UserTokenStore = (*MemStore)(nil)

func utKey(org, conn, user string) string { return org + "|" + conn + "|" + user }

func (m *MemStore) GetUserToken(_ context.Context, org, connID, userID string) (UserToken, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	t, ok := m.utok[utKey(org, connID, userID)]
	if !ok {
		return UserToken{}, ErrNotFound
	}
	return t, nil
}

func (m *MemStore) PutUserToken(_ context.Context, t UserToken) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.utok == nil {
		m.utok = map[string]UserToken{}
	}
	m.utok[utKey(t.OrgID, t.ConnectionID, t.UserID)] = t
	return nil
}

func (m *MemStore) DeleteUserToken(_ context.Context, org, connID, userID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.utok, utKey(org, connID, userID))
	return nil
}

func (m *MemStore) takeWhere(f func(UserToken) bool) []UserToken {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []UserToken
	for k, t := range m.utok {
		if f(t) {
			out = append(out, t)
			delete(m.utok, k)
		}
	}
	return out
}

func (m *MemStore) TakeUserTokens(_ context.Context, org, userID string) ([]UserToken, error) {
	return m.takeWhere(func(t UserToken) bool { return t.OrgID == org && t.UserID == userID }), nil
}

func (m *MemStore) TakeConnectionTokens(_ context.Context, org, connID string) ([]UserToken, error) {
	return m.takeWhere(func(t UserToken) bool { return t.OrgID == org && t.ConnectionID == connID }), nil
}

func (m *MemStore) ListUserTokens(_ context.Context, org, userID string) ([]UserToken, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []UserToken
	for _, t := range m.utok {
		if t.OrgID == org && t.UserID == userID {
			out = append(out, t)
		}
	}
	return out, nil
}

func (m *MemStore) CountConnectionTokens(_ context.Context, org, connID string) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for _, t := range m.utok {
		if t.OrgID == org && t.ConnectionID == connID {
			n++
		}
	}
	return n, nil
}

func (m *MemStore) UpsertGrant(_ context.Context, g Grant) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i, x := range m.grants {
		if x.ID == g.ID && x.OrgID == g.OrgID {
			m.grants[i] = g
			return nil
		}
	}
	m.grants = append(m.grants, g)
	return nil
}

func (m *MemStore) GetGrant(_ context.Context, org, conn, agent string) (Grant, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i := len(m.grants) - 1; i >= 0; i-- {
		g := m.grants[i]
		if g.OrgID == org && g.ConnectionID == conn && g.AgentID == agent && (g.Status == GrantActive || g.Status == GrantPendingApproval || g.Status == GrantSuspended) {
			return g, nil
		}
	}
	return Grant{}, ErrNotFound
}

func (m *MemStore) ListGrantsByConnection(_ context.Context, org, conn string) ([]Grant, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Grant
	for _, g := range m.grants {
		if g.OrgID == org && g.ConnectionID == conn {
			out = append(out, g)
		}
	}
	return out, nil
}

func (m *MemStore) ListGrantsByAgent(_ context.Context, org, agent string) ([]Grant, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Grant
	for _, g := range m.grants {
		if g.OrgID == org && g.AgentID == agent {
			out = append(out, g)
		}
	}
	return out, nil
}

func (m *MemStore) RevokeGrants(_ context.Context, org, conn, by string, at time.Time) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for i := range m.grants {
		g := &m.grants[i]
		if g.OrgID == org && g.ConnectionID == conn && g.Status != GrantRevoked {
			g.Status, g.RevokedAt, g.RevokedBy = GrantRevoked, &at, by
			n++
		}
	}
	return n, nil
}

func (m *MemStore) AddUsage(_ context.Context, u Usage) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.usage = append(m.usage, u)
	return nil
}

func (m *MemStore) ListUsage(_ context.Context, org string, f UsageFilter) ([]Usage, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if f.Limit <= 0 || f.Limit > 500 {
		f.Limit = 100
	}
	var out []Usage
	skipping := f.Before != ""
	for i := len(m.usage) - 1; i >= 0; i-- { // newest first
		u := m.usage[i]
		if skipping {
			if u.ID == f.Before {
				skipping = false
			}
			continue
		}
		if u.OrgID != org || (f.ConnectionID != "" && u.ConnectionID != f.ConnectionID) ||
			(f.AgentID != "" && u.AgentID != f.AgentID) || (f.Result != "" && u.Decision != f.Result) ||
			(f.From != nil && u.CreatedAt.Before(*f.From)) || (f.To != nil && u.CreatedAt.After(*f.To)) {
			continue
		}
		out = append(out, u)
		if len(out) >= f.Limit {
			break
		}
	}
	return out, nil
}

func (m *MemStore) CountUsage(_ context.Context, org, conn, agent string, since time.Time, writesOnly bool) (int, int64, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n, b := 0, int64(0)
	for _, u := range m.usage {
		if u.OrgID != org || u.ConnectionID != conn || u.CreatedAt.Before(since) {
			continue
		}
		if agent != "" && u.AgentID != agent {
			continue
		}
		if u.Decision != "allowed" || (u.Status != "succeeded" && u.Status != "scheduled") {
			continue
		}
		if writesOnly && !isWrite(u.Capability) {
			continue
		}
		n++
		b += u.BytesIn + u.BytesOut
	}
	return n, b, nil
}

// isWrite is a coarse classification of stored usage rows: write capabilities
// are the ones that are not "*.read".
func isWrite(capability string) bool {
	return len(capability) < 5 || capability[len(capability)-5:] != ".read"
}

func (m *MemStore) SumCost(_ context.Context, org, conn string, since time.Time) (float64, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var s float64
	for _, u := range m.usage {
		if u.OrgID == org && u.ConnectionID == conn && !u.CreatedAt.Before(since) {
			s += u.CostUSD
		}
	}
	return s, nil
}

func (m *MemStore) PutHold(_ context.Context, h Hold) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.holds[key(h.OrgID, h.ID)] = h
	return nil
}

func (m *MemStore) GetHold(_ context.Context, org, id string) (Hold, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	h, ok := m.holds[key(org, id)]
	if !ok {
		return Hold{}, ErrNotFound
	}
	return h, nil
}

func (m *MemStore) UpdateHold(ctx context.Context, h Hold) error { return m.PutHold(ctx, h) }

func (m *MemStore) ListHolds(_ context.Context, org, status string) ([]Hold, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Hold
	for _, h := range m.holds {
		if h.OrgID == org && (status == "" || h.Status == status) {
			out = append(out, h)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.Before(out[j].CreatedAt) })
	return out, nil
}

func (m *MemStore) ListRecentApprovedHolds(_ context.Context, org string, since time.Time, limit int) ([]Hold, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Hold
	for _, h := range m.holds {
		if h.OrgID == org && h.ApprovalID != "" && (h.Status == HoldHeld || h.Status == HoldSent) && !h.CreatedAt.Before(since) {
			out = append(out, h)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemStore) ListDueHolds(_ context.Context, now time.Time) ([]Hold, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Hold
	for _, h := range m.holds {
		if h.Status == HoldHeld && !h.HoldUntil.After(now) {
			out = append(out, h)
		}
	}
	return out, nil
}
