package docretention

import (
	"context"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"
)

// MemStore keeps everything in memory (tests and the demo without Postgres).
type MemStore struct {
	mu       sync.Mutex
	types    map[string][]DocType
	policies map[string]map[string]Policy // org -> office|type
	rules    map[string]map[string]FolderRule
	classes  map[string]map[string]Class
	settings map[string]Settings
	logs     map[string][]LogEntry
	lastRun  map[string]time.Time
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore {
	return &MemStore{types: map[string][]DocType{}, policies: map[string]map[string]Policy{}, rules: map[string]map[string]FolderRule{},
		classes: map[string]map[string]Class{}, settings: map[string]Settings{}, logs: map[string][]LogEntry{}, lastRun: map[string]time.Time{}}
}

var _ Store = (*MemStore)(nil)

func (m *MemStore) ListTypes(_ context.Context, org string) ([]DocType, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := slices.Clone(m.types[org])
	if out == nil {
		out = []DocType{}
	}
	return out, nil
}

func (m *MemStore) PutType(_ context.Context, org string, t DocType) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i, x := range m.types[org] {
		if x.ID == t.ID {
			m.types[org][i] = t
			return nil
		}
	}
	m.types[org] = append(m.types[org], t)
	return nil
}

func (m *MemStore) ListPolicies(_ context.Context, org string) ([]Policy, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Policy{}
	for _, p := range m.policies[org] {
		out = append(out, p)
	}
	return out, nil
}

func (m *MemStore) PutPolicy(_ context.Context, org string, p Policy) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.policies[org] == nil {
		m.policies[org] = map[string]Policy{}
	}
	m.policies[org][p.OfficeID+"|"+p.TypeID] = p
	return nil
}

func (m *MemStore) DeletePolicy(_ context.Context, org, office, typeID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.policies[org], office+"|"+typeID)
	return nil
}

func (m *MemStore) ListFolderRules(_ context.Context, org string) ([]FolderRule, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []FolderRule{}
	for _, r := range m.rules[org] {
		out = append(out, r)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].FolderID < out[j].FolderID })
	return out, nil
}

func (m *MemStore) PutFolderRule(_ context.Context, org string, r FolderRule) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.rules[org] == nil {
		m.rules[org] = map[string]FolderRule{}
	}
	m.rules[org][r.FolderID] = r
	return nil
}

func (m *MemStore) DeleteFolderRule(_ context.Context, org, folderID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.rules[org], folderID)
	return nil
}

func (m *MemStore) PutClass(_ context.Context, org string, c Class) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.classes[org] == nil {
		m.classes[org] = map[string]Class{}
	}
	m.classes[org][c.FileID] = c
	return nil
}

func (m *MemStore) DeleteClass(_ context.Context, org, fileID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.classes[org], fileID)
	return nil
}

// Class and Rule are read by MemFiles.
func (m *MemStore) classOf(org, fileID string) *Class {
	m.mu.Lock()
	defer m.mu.Unlock()
	if c, ok := m.classes[org][fileID]; ok {
		return &c
	}
	return nil
}

func (m *MemStore) ruleOf(org, folderID string) string {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.rules[org][folderID].TypeID
}

func (m *MemStore) GetSettings(_ context.Context, org string) (Settings, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.settings[org], nil
}

func (m *MemStore) PutSettings(_ context.Context, org string, s Settings) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.settings[org] = s
	return nil
}

func (m *MemStore) ClaimRun(_ context.Context, org string, now time.Time, every time.Duration) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if last, ok := m.lastRun[org]; ok && now.Sub(last) < every {
		return false, nil
	}
	m.lastRun[org] = now
	return true, nil
}

func (m *MemStore) SaveResult(_ context.Context, org string, at time.Time, r RunResult) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	s := m.settings[org]
	s.LastRunAt, s.LastResult = &at, &r
	m.settings[org] = s
	return nil
}

func (m *MemStore) AppendLog(_ context.Context, org string, entries []LogEntry) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.logs[org] = append(m.logs[org], entries...)
	return nil
}

func (m *MemStore) ListLog(_ context.Context, org string, limit int) ([]LogEntry, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := slices.Clone(m.logs[org])
	slices.Reverse(out)
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	if out == nil {
		out = []LogEntry{}
	}
	return out, nil
}

// MemFile is a file of MemFiles.
type MemFile struct {
	File
	FolderID string
	Author   string // person or agent id that wrote it (for the legal hold)
	Deleted  bool
}

// MemFiles is a fake drive for tests: folders with parents and files, with the same rules as the SQL of the real one.
type MemFiles struct {
	mu      sync.Mutex
	Store   *MemStore
	folders map[string]map[string]memFolder
	files   map[string]map[string]*MemFile
}

type memFolder struct{ parent, office string }

// NewMemFiles builds an empty fake drive that reads classifications and folder rules from st.
func NewMemFiles(st *MemStore) *MemFiles {
	return &MemFiles{Store: st, folders: map[string]map[string]memFolder{}, files: map[string]map[string]*MemFile{}}
}

var _ Files = (*MemFiles)(nil)

// AddFolder creates a folder; office is the department it belongs to ("" for none).
func (m *MemFiles) AddFolder(org, id, parent, office string) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.folders[org] == nil {
		m.folders[org] = map[string]memFolder{}
	}
	m.folders[org][id] = memFolder{parent: parent, office: office}
}

// AddFile adds a live file.
func (m *MemFiles) AddFile(org string, f MemFile) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.files[org] == nil {
		m.files[org] = map[string]*MemFile{}
	}
	m.files[org][f.ID] = &f
}

// Get returns a file as it is now.
func (m *MemFiles) Get(org, id string) MemFile {
	m.mu.Lock()
	defer m.mu.Unlock()
	return *m.files[org][id]
}

// Touch changes the update time of a file (an edit).
func (m *MemFiles) Touch(org, id string, at time.Time) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.files[org][id].UpdatedAt = at
}

func (m *MemFiles) officeOf(org, folder string) string {
	for f, n := folder, 0; f != "" && n < 50; n++ {
		fo, ok := m.folders[org][f]
		if !ok {
			return ""
		}
		if fo.office != "" {
			return fo.office
		}
		f = fo.parent
	}
	return ""
}

func (m *MemFiles) folderType(org, folder string) string {
	for f, n := folder, 0; f != "" && n < 50; n++ {
		if t := m.Store.ruleOf(org, f); t != "" {
			return t
		}
		fo, ok := m.folders[org][f]
		if !ok {
			return ""
		}
		f = fo.parent
	}
	return ""
}

func (m *MemFiles) held(org string, f *MemFile, keep []string) bool {
	return slices.Contains(keep, f.Author) || (m.officeOf(org, f.FolderID) != "" && slices.Contains(keep, m.officeOf(org, f.FolderID)))
}

func (m *MemFiles) Files(_ context.Context, org, afterID string, limit int, keep []string) ([]File, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	ids := []string{}
	for id, f := range m.files[org] {
		if !f.Deleted && id > afterID {
			ids = append(ids, id)
		}
	}
	sort.Strings(ids)
	if len(ids) > limit {
		ids = ids[:limit]
	}
	out := []File{}
	for _, id := range ids {
		f := m.files[org][id]
		x := f.File
		x.OfficeID, x.FolderType, x.Class, x.Held = m.officeOf(org, f.FolderID), m.folderType(org, f.FolderID), m.Store.classOf(org, id), m.held(org, f, keep)
		out = append(out, x)
	}
	return out, nil
}

func (m *MemFiles) FolderExists(_ context.Context, org, folderID string) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	_, ok := m.folders[org][folderID]
	return ok, nil
}

func (m *MemFiles) FileExists(_ context.Context, org, fileID string) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	f, ok := m.files[org][fileID]
	return ok && !f.Deleted, nil
}

func (m *MemFiles) Trash(_ context.Context, org string, items []TrashItem, keep []string) ([]string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	done := []string{}
	for _, it := range items {
		f, ok := m.files[org][it.FileID]
		if !ok || f.Deleted || !f.UpdatedAt.Equal(it.UpdatedAt) || m.held(org, f, keep) {
			continue
		}
		f.Deleted = true
		done = append(done, it.FileID)
	}
	return done, nil
}

// MemTree is a fake tree of departments: Parent maps a department to the one above it.
type MemTree map[string]string

var _ Tree = MemTree(nil)

func (t MemTree) Chain(_ context.Context, _, office string) ([]string, error) {
	var rev []string
	for o, n := office, 0; o != "" && n < 20; n++ {
		rev = append(rev, o)
		o = t[o]
	}
	slices.Reverse(rev)
	return rev, nil
}

func (t MemTree) Exists(_ context.Context, _, office string) bool {
	if _, ok := t[office]; ok {
		return true
	}
	for _, p := range t {
		if strings.EqualFold(p, office) {
			return true
		}
	}
	return false
}
