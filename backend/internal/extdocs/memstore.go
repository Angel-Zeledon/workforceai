package extdocs

import (
	"context"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/textfold"
)

// MemStore is the in-memory Store (tests and the demo).
type MemStore struct {
	mu      sync.Mutex
	conns   map[string]Connection
	cursors map[string]string
	docs    map[string]map[string]Document  // org|provider -> id -> doc
	pass    map[string]map[string][]Passage // org|provider -> doc id -> passages
	groups  map[string][]string

	ucs    map[string]UserConn   // org|provider|user
	states map[string]OAuthState // hash
}

func NewMemStore() *MemStore {
	return &MemStore{conns: map[string]Connection{}, cursors: map[string]string{}, docs: map[string]map[string]Document{},
		pass: map[string]map[string][]Passage{}, groups: map[string][]string{},
		ucs: map[string]UserConn{}, states: map[string]OAuthState{}}
}

var _ Store = (*MemStore)(nil)

func ck(org string, p Provider) string { return org + "|" + string(p) }

func (m *MemStore) Connection(_ context.Context, org string, p Provider) (Connection, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.conns[ck(org, p)]
	if !ok {
		return Connection{}, ErrNotFound
	}
	return c, nil
}

func (m *MemStore) Connections(_ context.Context, org string) ([]Connection, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Connection
	for _, p := range []Provider{M365, Google} {
		if c, ok := m.conns[ck(org, p)]; ok {
			out = append(out, c)
		}
	}
	return out, nil
}

func (m *MemStore) SaveConnection(_ context.Context, c Connection) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if old, ok := m.conns[ck(c.Org, c.Provider)]; ok && c.CreatedAt.IsZero() {
		c.CreatedAt = old.CreatedAt
	}
	m.conns[ck(c.Org, c.Provider)] = c
	return nil
}

func (m *MemStore) DeleteConnection(_ context.Context, org string, p Provider) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := ck(org, p)
	delete(m.conns, k)
	delete(m.docs, k)
	delete(m.pass, k)
	for c := range m.cursors {
		if strings.HasPrefix(c, k+"|") {
			delete(m.cursors, c)
		}
	}
	return nil
}

func (m *MemStore) SetSyncResult(_ context.Context, org string, p Provider, at time.Time, errCode string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.conns[ck(org, p)]
	if !ok {
		return ErrNotFound
	}
	c.LastError = errCode
	if errCode == "" {
		c.LastSync = at
	}
	m.conns[ck(org, p)] = c
	return nil
}

func (m *MemStore) Cursor(_ context.Context, org string, p Provider, scope string) (string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.cursors[ck(org, p)+"|"+scope], nil
}

func (m *MemStore) SetCursor(_ context.Context, org string, p Provider, scope, cursor string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.cursors[ck(org, p)+"|"+scope] = cursor
	return nil
}

func (m *MemStore) Doc(_ context.Context, org string, p Provider, id string) (Document, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	d, ok := m.docs[ck(org, p)][id]
	if !ok {
		return Document{}, ErrNotFound
	}
	return d, nil
}

func (m *MemStore) PutDoc(_ context.Context, d Document, passages []Passage) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := ck(d.Org, d.Provider)
	if m.docs[k] == nil {
		m.docs[k] = map[string]Document{}
		m.pass[k] = map[string][]Passage{}
	}
	m.docs[k][d.ID] = d
	if passages != nil {
		m.pass[k][d.ID] = slices.Clone(passages)
	}
	return nil
}

func (m *MemStore) SetReaders(_ context.Context, org string, p Provider, id string, readers []string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := ck(org, p)
	d, ok := m.docs[k][id]
	if !ok {
		return ErrNotFound
	}
	d.Readers, d.PermsCheckedAt = slices.Clone(readers), at
	m.docs[k][id] = d
	return nil
}

func (m *MemStore) DeleteDoc(_ context.Context, org string, p Provider, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := ck(org, p)
	delete(m.docs[k], id)
	delete(m.pass[k], id)
	return nil
}

func (m *MemStore) Children(_ context.Context, org string, p Provider, parent string) ([]string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []string
	for id, d := range m.docs[ck(org, p)] {
		if d.ParentID == parent {
			out = append(out, id)
		}
	}
	sort.Strings(out)
	return out, nil
}

func (m *MemStore) sorted(org string, p Provider, keep func(Document) bool) []Document {
	var out []Document
	for _, d := range m.docs[ck(org, p)] {
		if keep(d) {
			out = append(out, d)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out
}

func (m *MemStore) StaleReaders(_ context.Context, org string, p Provider, cutoff time.Time, limit int) ([]Document, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := m.sorted(org, p, func(d Document) bool { return d.PermsCheckedAt.Before(cutoff) })
	sort.SliceStable(out, func(i, j int) bool { return out[i].PermsCheckedAt.Before(out[j].PermsCheckedAt) })
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemStore) WithLabels(_ context.Context, org string, p Provider) ([]Document, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.sorted(org, p, func(d Document) bool { return len(d.Labels) > 0 }), nil
}

func (m *MemStore) Stats(_ context.Context, org string, p Provider) (Stats, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	st := Stats{Labels: map[string]int{}}
	for _, d := range m.docs[ck(org, p)] {
		if d.Status == StatusIndexed {
			st.Indexed++
		} else {
			st.Excluded++
		}
		for _, l := range d.Labels {
			st.Labels[l]++
		}
	}
	return st, nil
}

func (m *MemStore) List(_ context.Context, org string, p Provider, keys []string, limit int) ([]Document, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := m.sorted(org, p, func(d Document) bool { return d.Status == StatusIndexed && Overlaps(d.Readers, keys) })
	sort.SliceStable(out, func(i, j int) bool { return out[i].Modified.After(out[j].Modified) })
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemStore) Keyword(_ context.Context, org string, p Provider, keys []string, query string, limit int) ([]Found, error) {
	terms := textfold.Terms(query, 12)
	m.mu.Lock()
	defer m.mu.Unlock()
	k := ck(org, p)
	var out []Found
	for id, ps := range m.pass[k] {
		d := m.docs[k][id]
		if d.Status != StatusIndexed || !Overlaps(d.Readers, keys) {
			continue
		}
		for _, pa := range ps {
			text := textfold.Fold(d.Name + " " + pa.Text)
			n := 0
			for _, t := range terms {
				if strings.Contains(text, t) {
					n++
				}
			}
			if n > 0 {
				out = append(out, Found{DocID: id, Idx: pa.Idx, Score: float64(n)})
			}
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Score != out[j].Score {
			return out[i].Score > out[j].Score
		}
		if out[i].DocID != out[j].DocID {
			return out[i].DocID < out[j].DocID
		}
		return out[i].Idx < out[j].Idx
	})
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemStore) Candidates(_ context.Context, org string, p Provider, keys []string, model string, limit int) ([]Candidate, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := ck(org, p)
	var out []Candidate
	for id, ps := range m.pass[k] {
		d := m.docs[k][id]
		if d.Status != StatusIndexed || !Overlaps(d.Readers, keys) {
			continue
		}
		for _, pa := range ps {
			if pa.Model == model && len(pa.Vec) > 0 {
				out = append(out, Candidate{DocID: id, Idx: pa.Idx, Vec: pa.Vec})
			}
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].DocID != out[j].DocID {
			return out[i].DocID < out[j].DocID
		}
		return out[i].Idx < out[j].Idx
	})
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemStore) Passage(_ context.Context, org string, p Provider, docID string, idx int) (Document, Passage, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := ck(org, p)
	d, ok := m.docs[k][docID]
	if !ok {
		return Document{}, Passage{}, ErrNotFound
	}
	for _, pa := range m.pass[k][docID] {
		if pa.Idx == idx {
			return d, pa, nil
		}
	}
	return Document{}, Passage{}, ErrNotFound
}

func (m *MemStore) OfficeGroups(_ context.Context, org string, p Provider, office string) ([]string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return slices.Clone(m.groups[ck(org, p)+"|"+office]), nil
}

func (m *MemStore) SetOfficeGroups(_ context.Context, org string, p Provider, office string, groups []string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.groups[ck(org, p)+"|"+office] = slices.Clone(groups)
	return nil
}

var _ UserStore = (*MemStore)(nil)

func uk(org string, p Provider, user string) string { return org + "|" + string(p) + "|" + user }

func (m *MemStore) UserConn(_ context.Context, org, user string, p Provider) (UserConn, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.ucs[uk(org, p, user)]
	if !ok {
		return UserConn{}, ErrNotFound
	}
	return c, nil
}

func (m *MemStore) PutUserConn(_ context.Context, c UserConn) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.ucs[uk(c.Org, c.Provider, c.UserID)] = c
	return nil
}

func (m *MemStore) DeleteUserConn(_ context.Context, org, user string, p Provider) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.ucs, uk(org, p, user))
	return nil
}

func (m *MemStore) TakeUserConns(_ context.Context, org, user string) ([]UserConn, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []UserConn
	for k, c := range m.ucs {
		if c.Org == org && c.UserID == user {
			out = append(out, c)
			delete(m.ucs, k)
		}
	}
	return out, nil
}

func (m *MemStore) TakeProviderUserConns(_ context.Context, org string, p Provider) ([]UserConn, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []UserConn
	for k, c := range m.ucs {
		if c.Org == org && c.Provider == p {
			out = append(out, c)
			delete(m.ucs, k)
		}
	}
	return out, nil
}

func (m *MemStore) CountUserConns(_ context.Context, org string, p Provider) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for _, c := range m.ucs {
		if c.Org == org && c.Provider == p {
			n++
		}
	}
	return n, nil
}

func (m *MemStore) PutOAuthState(_ context.Context, s OAuthState) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.states[s.Hash] = s
	return nil
}

func (m *MemStore) TakeOAuthState(_ context.Context, org, hash string, now time.Time) (OAuthState, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	s, ok := m.states[hash]
	if !ok || s.Org != org {
		return OAuthState{}, ErrNotFound
	}
	delete(m.states, hash)
	if !now.Before(s.Expires) {
		return OAuthState{}, ErrNotFound
	}
	return s, nil
}
