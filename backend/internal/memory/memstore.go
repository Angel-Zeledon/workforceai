package memory

import (
	"context"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/textfold"
)

// MemStore is the in-memory DocStore (demo mode without a database, tests).
// It scores like the full-text store does in spirit: the share of the query
// terms found, titles counting triple.
type MemStore struct {
	mu   sync.Mutex
	docs map[string]Doc // org|id
}

// NewMemStore builds an empty store.
func NewMemStore() *MemStore { return &MemStore{docs: map[string]Doc{}} }

var _ DocStore = (*MemStore)(nil)

func key(org, id string) string { return org + "|" + id }

// Upsert implements DocStore.
func (m *MemStore) Upsert(_ context.Context, org string, d Doc) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for k, old := range m.docs { // unique (org, ref)
		if strings.HasPrefix(k, org+"|") && old.Ref == d.Ref && old.ID != d.ID {
			delete(m.docs, k)
		}
	}
	old, had := m.docs[key(org, d.ID)]
	if had {
		d.Suppressed = old.Suppressed
		d.CreatedAt = old.CreatedAt
	}
	// Like Postgres: a new vector wins; an unchanged text keeps its vector; a changed one loses it.
	d.EmbedHash = ContentHash(d)
	switch {
	case len(d.Vec) > 0:
	case had && old.EmbedHash == d.EmbedHash:
		d.Vec, d.EmbedModel = old.Vec, old.EmbedModel
	default:
		d.Vec, d.EmbedModel = nil, ""
	}
	m.docs[key(org, d.ID)] = d
	return nil
}

var _ CustomerRetagger = (*MemStore)(nil)

// RetagCustomer implements CustomerRetagger.
func (m *MemStore) RetagCustomer(_ context.Context, org string, sel RetagSelector, from, to string) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for k, d := range m.docs {
		if !strings.HasPrefix(k, org+"|") || d.CustomerID != from {
			continue
		}
		if (sel.DocID != "" && d.ID == sel.DocID) || (sel.DocID == "" && sel.RequestID != "" && d.RequestID == sel.RequestID) {
			d.CustomerID = to
			m.docs[k] = d
			n++
		}
	}
	return n, nil
}

var _ OfficeRetagger = (*MemStore)(nil)

// OrgScopeAgents implements OfficeRetagger.
func (m *MemStore) OrgScopeAgents(_ context.Context, org string) ([]string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	seen := map[string]bool{}
	var out []string
	for k, d := range m.docs {
		if strings.HasPrefix(k, org+"|") && d.Scope == ScopeOrg && d.AgentID != "" && !seen[d.AgentID] {
			seen[d.AgentID] = true
			out = append(out, d.AgentID)
		}
	}
	sort.Strings(out)
	return out, nil
}

// RetagOffice implements OfficeRetagger.
func (m *MemStore) RetagOffice(_ context.Context, org, office string, agentIDs []string) (int, error) {
	if office == "" || len(agentIDs) == 0 {
		return 0, nil
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for k, d := range m.docs {
		if strings.HasPrefix(k, org+"|") && d.Scope == ScopeOrg && d.AgentID != "" && slices.Contains(agentIDs, d.AgentID) {
			d.Scope, d.OfficeID = ScopeOffice, office
			m.docs[k] = d
			n++
		}
	}
	return n, nil
}

// visible: organization knowledge, the notes of the agent itself and, D3, the documents of the office it reads
// (officeID): a document of an office is never seen through its author alone (an agent working for a person outside
// its private office, or whose office cannot be told, does not see its office's work).
func visible(d Doc, agentID, officeID string) bool {
	return !d.Suppressed && (d.Scope == ScopeOrg || d.Scope != ScopeOffice && d.AgentID == agentID || d.Scope == ScopeOffice && officeID != "" && d.OfficeID == officeID)
}

// Search implements DocStore.
func (m *MemStore) Search(_ context.Context, org string, p SearchParams) ([]DocHit, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []DocHit
	for k, d := range m.docs {
		if !strings.HasPrefix(k, org+"|") || !visible(d, p.AgentID, p.OfficeID) || !VisibleToCustomer(d, p.CustomerID) || p.OnlyAgent && d.AgentID != p.AgentID ||
			p.ExcludeRequest != "" && d.RequestID == p.ExcludeRequest {
			continue
		}
		title, body := textfold.Fold(d.Title), textfold.Fold(d.Body)
		n := 0.0
		for _, t := range p.Terms {
			if strings.Contains(title, t) {
				n += 3
			} else if strings.Contains(body, t) {
				n++
			}
		}
		if n == 0 {
			continue
		}
		out = append(out, DocHit{Doc: d, Score: n / (n + float64(len(p.Terms)))})
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Score != out[j].Score {
			return out[i].Score > out[j].Score
		}
		return out[i].Doc.Ref < out[j].Doc.Ref
	})
	if p.Limit > 0 && len(out) > p.Limit {
		out = out[:p.Limit]
	}
	return out, nil
}

// List implements DocStore.
func (m *MemStore) List(_ context.Context, org, agentID string, limit int) ([]Doc, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Doc
	for k, d := range m.docs {
		if strings.HasPrefix(k, org+"|") && !d.Suppressed && d.AgentID == agentID {
			out = append(out, d)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if (out[i].Kind == KindNote) != (out[j].Kind == KindNote) {
			return out[i].Kind == KindNote
		}
		if !out[i].CreatedAt.Equal(out[j].CreatedAt) {
			return out[i].CreatedAt.After(out[j].CreatedAt)
		}
		return out[i].ID < out[j].ID
	})
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

// GetByRef implements DocStore.
func (m *MemStore) GetByRef(_ context.Context, org, ref string) (Doc, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for k, d := range m.docs {
		if strings.HasPrefix(k, org+"|") && d.Ref == ref {
			return d, nil
		}
	}
	return Doc{}, ErrNotFound
}

// Get implements DocStore.
func (m *MemStore) Get(_ context.Context, org, id string) (Doc, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if d, ok := m.docs[key(org, id)]; ok {
		return d, nil
	}
	return Doc{}, ErrNotFound
}

// Suppress implements DocStore.
func (m *MemStore) Suppress(_ context.Context, org, id, _ string, _ time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	d, ok := m.docs[key(org, id)]
	if !ok {
		return ErrNotFound
	}
	d.Suppressed = true
	m.docs[key(org, id)] = d
	return nil
}

// Clear implements DocStore.
func (m *MemStore) Clear(_ context.Context, org string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for k := range m.docs {
		if strings.HasPrefix(k, org+"|") {
			delete(m.docs, k)
		}
	}
	return nil
}

var _ VecStore = (*MemStore)(nil)

// Candidates implements VecStore.
func (m *MemStore) Candidates(_ context.Context, org string, q VecQuery) ([]VecCandidate, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var docs []Doc
	for k, d := range m.docs {
		if strings.HasPrefix(k, org+"|") && len(d.Vec) > 0 && d.EmbedModel == q.Model && visible(d, q.AgentID, q.OfficeID) && VisibleToCustomer(d, q.CustomerID) &&
			(!q.OnlyAgent || d.AgentID == q.AgentID) && (q.ExcludeRequest == "" || d.RequestID != q.ExcludeRequest) {
			docs = append(docs, d)
		}
	}
	sort.Slice(docs, func(i, j int) bool {
		if !docs[i].UpdatedAt.Equal(docs[j].UpdatedAt) {
			return docs[i].UpdatedAt.After(docs[j].UpdatedAt)
		}
		return docs[i].ID < docs[j].ID
	})
	if q.Limit > 0 && len(docs) > q.Limit {
		docs = docs[:q.Limit]
	}
	out := make([]VecCandidate, len(docs))
	for i, d := range docs {
		out[i] = VecCandidate{ID: d.ID, Vec: d.Vec}
	}
	return out, nil
}

// Unembedded implements VecStore.
func (m *MemStore) Unembedded(_ context.Context, org, model string, limit int) ([]Doc, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Doc
	for k, d := range m.docs {
		if strings.HasPrefix(k, org+"|") && !d.Suppressed && (len(d.Vec) == 0 || d.EmbedModel != model) {
			d.Vec = nil
			out = append(out, d)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if !out[i].UpdatedAt.Equal(out[j].UpdatedAt) {
			return out[i].UpdatedAt.After(out[j].UpdatedAt)
		}
		return out[i].ID < out[j].ID
	})
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

// SetEmbedding implements VecStore.
func (m *MemStore) SetEmbedding(_ context.Context, org, id, hash, model string, vec []float32) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	d, ok := m.docs[key(org, id)]
	if !ok || d.EmbedHash != hash {
		return nil // gone or changed since: the next write embeds it
	}
	d.Vec, d.EmbedModel = vec, model
	m.docs[key(org, id)] = d
	return nil
}

var _ AgentNoteStore = (*MemStore)(nil)

// ReassignAgentNotes implements AgentNoteStore.
func (m *MemStore) ReassignAgentNotes(_ context.Context, org, from, to string) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for k, d := range m.docs {
		if strings.HasPrefix(k, org+"|") && !d.Suppressed && d.Kind == KindNote && d.Scope == ScopeAgent && d.AgentID == from {
			d.AgentID = to
			m.docs[k] = d
			n++
		}
	}
	return n, nil
}

// SuppressAgentNotes implements AgentNoteStore.
func (m *MemStore) SuppressAgentNotes(_ context.Context, org, agentID, _ string, _ time.Time) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for k, d := range m.docs {
		if strings.HasPrefix(k, org+"|") && !d.Suppressed && d.Kind == KindNote && d.Scope == ScopeAgent && d.AgentID == agentID {
			d.Suppressed = true
			m.docs[k] = d
			n++
		}
	}
	return n, nil
}
