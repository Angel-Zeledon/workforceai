package extdocs

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"slices"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/docindex"
	"aiworkforce/backend/internal/drive"
)

// Factory builds the connector of a connection (tests return a fake one).
type Factory func(c Connection, s Secret) (Connector, error)

// DefaultFactory builds the real connectors.
func DefaultFactory(c Connection, s Secret) (Connector, error) {
	switch c.Provider {
	case M365:
		if c.Config.TenantID == "" || c.Config.ClientID == "" || s.ClientSecret == "" {
			return nil, ErrInvalid
		}
		return &Graph{TenantID: c.Config.TenantID, ClientID: c.Config.ClientID, ClientSecret: s.ClientSecret, SiteIDs: c.Config.SiteIDs, DriveIDs: c.Config.DriveIDs}, nil
	case Google:
		d, err := NewDriveAPI(s.ServiceAccountJSON, c.Config)
		if err == nil {
			d.OAuthClientID, d.OAuthClientSecret = c.Config.OAuthClientID, s.OAuthClientSecret
		}
		return d, err
	}
	return nil, ErrInvalid
}

// ServiceConfig wires the service.
type ServiceConfig struct {
	Store   Store
	Factory Factory // nil = DefaultFactory
	// Seal and Unseal protect the secret of a connection (vault.Seal / vault.Unseal). Required.
	Seal   func(ctx context.Context, org, purpose string, plain []byte) ([]byte, error)
	Unseal func(ctx context.Context, org, purpose string, sealed []byte) ([]byte, error)
	// Embed and EmbedQuery are docindex's EmbedTexts and EmbedQueryTexts (data policy, budget and cap included). nil = keyword search only.
	Embed      func(ctx context.Context, org string, texts []string) (vecs [][]float32, model, reason string)
	EmbedQuery func(ctx context.Context, org string, texts []string) (vecs [][]float32, model, reason string)
	// PersonEmail gives the address of a person (the key to their identity at the source). "" = unknown: nothing is shown.
	PersonEmail func(ctx context.Context, org, userID string) (string, error)
	// Orgs lists the organizations the background rounds walk (nil = none). Postgres hides other tenants' rows, so
	// the list comes from outside the store.
	Orgs func(ctx context.Context) ([]string, error)
	// Users keeps the personal accounts people connect (nil = the feature is off and every search uses the app).
	Users UserStore
	// IsMember says whether a person is still an active member of the organization (nil = always). A person who is not
	// never has their token used.
	IsMember func(ctx context.Context, org, userID string) bool
	// AppURL is where the browser returns after the source's consent screen (the Archivos screen).
	AppURL string
	// RedirectURL is the public address of the OAuth callback people return to after consenting.
	RedirectURL string
	// Audit records who changed what.
	Audit func(ctx context.Context, org, actor, action string, details map[string]any)
	Now   func() time.Time
	Log   *slog.Logger
	// Interval between syncs of every connection (default 15 minutes).
	Interval time.Duration
	// PermsMaxAge is how old the readers of a document may be before they are read again (default 6 hours).
	PermsMaxAge time.Duration
	// IdentityTTL is how long the groups of a person are remembered (default 60 seconds).
	IdentityTTL time.Duration
	// RecheckTimeout bounds the check against the source of the results of one search (default 8 seconds).
	RecheckTimeout time.Duration
}

// Service is the whole of the feature.
type Service struct {
	cfg ServiceConfig

	mu       sync.Mutex
	running  map[string]bool
	idents   map[string]cachedIdentity
	connCash map[string]cachedConnector
	rlocks   map[string]*sync.Mutex
	wg       sync.WaitGroup
}

type cachedIdentity struct {
	id  Identity
	exp time.Time
}

type cachedConnector struct {
	c    Connector
	seal string
}

// New builds the service.
func New(cfg ServiceConfig) *Service {
	if cfg.Factory == nil {
		cfg.Factory = DefaultFactory
	}
	if cfg.Now == nil {
		cfg.Now = time.Now
	}
	if cfg.Log == nil {
		cfg.Log = slog.Default()
	}
	if cfg.Interval <= 0 {
		cfg.Interval = 15 * time.Minute
	}
	if cfg.PermsMaxAge <= 0 {
		cfg.PermsMaxAge = 6 * time.Hour
	}
	if cfg.IdentityTTL <= 0 {
		cfg.IdentityTTL = 60 * time.Second
	}
	if cfg.RecheckTimeout <= 0 {
		cfg.RecheckTimeout = 8 * time.Second
	}
	return &Service{cfg: cfg, running: map[string]bool{}, idents: map[string]cachedIdentity{}, connCash: map[string]cachedConnector{}}
}

// Wait blocks until the background work started by this service ends (tests).
func (s *Service) Wait() { s.wg.Wait() }

func purpose(p Provider) string { return "extdocs:" + string(p) }

func (s *Service) audit(ctx context.Context, org, actor, action string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, actor, action, d)
	}
}

// code turns an error into a stable code for the screen (never provider text).
func code(err error) string {
	switch {
	case err == nil:
		return ""
	case errors.Is(err, ErrAuth):
		return "auth_failed"
	case errors.Is(err, ErrInvalid):
		return "invalid"
	case errors.Is(err, ErrUnavailable):
		return "unavailable"
	}
	return "failed"
}

// Code is the stable code of an error of this package.
func Code(err error) string { return code(err) }

func (s *Service) secretOf(ctx context.Context, c Connection) (Secret, error) {
	var sec Secret
	if len(c.Sealed) == 0 {
		return sec, ErrInvalid
	}
	plain, err := s.cfg.Unseal(ctx, c.Org, purpose(c.Provider), c.Sealed)
	if err != nil || json.Unmarshal(plain, &sec) != nil {
		return sec, ErrInvalid
	}
	return sec, nil
}

// connector returns the connector of a connection (kept while the connection does not change, so its token is reused).
func (s *Service) connector(ctx context.Context, c Connection) (Connector, error) {
	k := ck(c.Org, c.Provider)
	seal := string(c.Sealed)
	s.mu.Lock()
	if cc, ok := s.connCash[k]; ok && cc.seal == seal {
		s.mu.Unlock()
		return cc.c, nil
	}
	s.mu.Unlock()
	sec, err := s.secretOf(ctx, c)
	if err != nil {
		return nil, err
	}
	conn, err := s.cfg.Factory(c, sec)
	if err != nil {
		return nil, err
	}
	s.mu.Lock()
	s.connCash[k] = cachedConnector{c: conn, seal: seal}
	s.mu.Unlock()
	return conn, nil
}

func (s *Service) forget(org string, p Provider) {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.connCash, ck(org, p))
	for k := range s.idents {
		if strings.HasPrefix(k, ck(org, p)+"|") {
			delete(s.idents, k)
		}
	}
}

func clean(in []string) []string {
	var out []string
	for _, v := range in {
		if v = strings.TrimSpace(v); v != "" && !slices.Contains(out, v) {
			out = append(out, v)
		}
	}
	return out
}

// Connect links the company with a source (or changes its settings). An empty secret keeps the one already saved. The
// credentials are tried before anything is saved: a wrong one is refused with ErrAuth.
func (s *Service) Connect(ctx context.Context, org, actor string, p Provider, cfg Config, sec Secret) error {
	if !p.Valid() || s.cfg.Seal == nil {
		return ErrInvalid
	}
	cfg.SiteIDs, cfg.DriveIDs, cfg.LabelIDs = clean(cfg.SiteIDs), clean(cfg.DriveIDs), clean(cfg.LabelIDs)
	cfg.TenantID, cfg.ClientID = strings.TrimSpace(cfg.TenantID), strings.TrimSpace(cfg.ClientID)
	cfg.SyncUser, cfg.Domain = strings.ToLower(strings.TrimSpace(cfg.SyncUser)), strings.ToLower(strings.TrimSpace(cfg.Domain))
	if p == Google && cfg.Domain == "" {
		_, cfg.Domain, _ = strings.Cut(cfg.SyncUser, "@")
	}
	cfg.OAuthClientID = strings.TrimSpace(cfg.OAuthClientID)
	switch cfg.AuthMode {
	case "", AuthAppOnly, AuthPrefer, AuthRequired:
	default:
		return ErrInvalid
	}
	if p == M365 && (cfg.TenantID == "" || cfg.ClientID == "") || p == Google && (cfg.SyncUser == "" || !strings.Contains(cfg.SyncUser, "@")) {
		return ErrInvalid
	}
	old, err := s.cfg.Store.Connection(ctx, org, p)
	if err != nil && !errors.Is(err, ErrNotFound) {
		return err
	}
	have := err == nil
	if sec == (Secret{}) || p == Google && sec.ServiceAccountJSON == "" {
		if !have {
			return ErrInvalid
		}
		prev, err := s.secretOf(ctx, old)
		if err != nil {
			return err
		}
		if sec == (Secret{}) {
			sec = prev
		} else { // only the OAuth client secret was sent: keep the service account
			sec.ServiceAccountJSON = prev.ServiceAccountJSON
		}
	}
	if p == Google && sec.OAuthClientSecret == "" && have && cfg.OAuthClientID != "" && cfg.OAuthClientID == old.Config.OAuthClientID {
		if prev, perr := s.secretOf(ctx, old); perr == nil {
			sec.OAuthClientSecret = prev.OAuthClientSecret // an empty secret keeps the one saved
		}
	}
	if cfg.AuthMode == AuthRequired && (p == Google && (cfg.OAuthClientID == "" || sec.OAuthClientSecret == "")) {
		return ErrInvalid // nobody could ever connect: the source would show nothing to anybody
	}
	c := Connection{Org: org, Provider: p, Config: cfg, ConnectedBy: actor, CreatedAt: s.cfg.Now()}
	if have {
		c.AllowedLabels, c.CreatedAt, c.LastSync = old.AllowedLabels, old.CreatedAt, old.LastSync
	}
	conn, err := s.cfg.Factory(c, sec)
	if err != nil {
		return err
	}
	if err := conn.Check(ctx); err != nil {
		return err
	}
	raw, _ := json.Marshal(sec)
	if c.Sealed, err = s.cfg.Seal(ctx, org, purpose(p), raw); err != nil {
		return err
	}
	if err := s.cfg.Store.SaveConnection(ctx, c); err != nil {
		return err
	}
	s.forget(org, p)
	s.audit(ctx, org, actor, "extdocs.connected", map[string]any{"provider": string(p), "changed": have})
	s.RequestSync(org, p)
	return nil
}

// Disconnect removes the connection and everything indexed from it.
func (s *Service) Disconnect(ctx context.Context, org, actor string, p Provider) error {
	if _, err := s.cfg.Store.Connection(ctx, org, p); err != nil {
		return err
	}
	s.revokeProvider(ctx, org, p)
	if err := s.cfg.Store.DeleteConnection(ctx, org, p); err != nil {
		return err
	}
	s.forget(org, p)
	s.audit(ctx, org, actor, "extdocs.disconnected", map[string]any{"provider": string(p)})
	return nil
}

// Connected reports whether the company has linked this source.
func (s *Service) Connected(ctx context.Context, org string, p Provider) bool {
	_, err := s.cfg.Store.Connection(ctx, org, p)
	return err == nil
}

// AnyConnected reports whether the company has linked any source.
func (s *Service) AnyConnected(ctx context.Context, org string) bool {
	cs, err := s.cfg.Store.Connections(ctx, org)
	return err == nil && len(cs) > 0
}

// LabelStat is a sensitivity label seen on documents.
type LabelStat struct {
	ID      string `json:"id"`
	Count   int    `json:"count"`
	Allowed bool   `json:"allowed"`
}

// Status is what the settings screen shows of one source.
type Status struct {
	Provider  Provider    `json:"provider"`
	Connected bool        `json:"connected"`
	Config    Config      `json:"config"`
	LastSync  *time.Time  `json:"last_sync,omitempty"`
	LastError string      `json:"last_error,omitempty"`
	Syncing   bool        `json:"syncing"`
	Indexed   int         `json:"indexed"`
	Excluded  int         `json:"excluded_by_label"`
	Labels    []LabelStat `json:"labels"`
	// AuthMode and PeopleConnected: how people's own permissions are enforced and how many connected a personal account.
	AuthMode        string `json:"auth_mode"`
	PeopleConnected int    `json:"people_connected"`
}

// Statuses lists both sources, connected or not.
func (s *Service) Statuses(ctx context.Context, org string) ([]Status, error) {
	var out []Status
	for _, p := range []Provider{M365, Google} {
		st := Status{Provider: p, Labels: []LabelStat{}}
		c, err := s.cfg.Store.Connection(ctx, org, p)
		switch {
		case errors.Is(err, ErrNotFound):
			out = append(out, st)
			continue
		case err != nil:
			return nil, err
		}
		st.Connected, st.Config, st.LastError, st.AuthMode = true, c.Config, c.LastError, ModeOf(c)
		if s.cfg.Users != nil {
			st.PeopleConnected, _ = s.cfg.Users.CountUserConns(ctx, org, p)
		}
		if !c.LastSync.IsZero() {
			t := c.LastSync
			st.LastSync = &t
		}
		s.mu.Lock()
		st.Syncing = s.running[ck(org, p)]
		s.mu.Unlock()
		stats, err := s.cfg.Store.Stats(ctx, org, p)
		if err != nil {
			return nil, err
		}
		st.Indexed, st.Excluded = stats.Indexed, stats.Excluded
		seen := map[string]bool{}
		for id, n := range stats.Labels {
			seen[id] = true
			st.Labels = append(st.Labels, LabelStat{ID: id, Count: n, Allowed: slices.Contains(c.AllowedLabels, id)})
		}
		for _, id := range c.AllowedLabels {
			if !seen[id] {
				st.Labels = append(st.Labels, LabelStat{ID: id, Allowed: true})
			}
		}
		slices.SortFunc(st.Labels, func(a, b LabelStat) int { return strings.Compare(a.ID, b.ID) })
		out = append(out, st)
	}
	return out, nil
}

// SetAllowedLabels says which sensitivity labels may be indexed. A label taken away purges the text of its documents
// now; one added is indexed in the background.
func (s *Service) SetAllowedLabels(ctx context.Context, org, actor string, p Provider, labels []string) error {
	c, err := s.cfg.Store.Connection(ctx, org, p)
	if err != nil {
		return err
	}
	c.AllowedLabels = uniq(lowerAll(labels))
	if err := s.cfg.Store.SaveConnection(ctx, c); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "extdocs.labels_changed", map[string]any{"provider": string(p), "allowed": c.AllowedLabels})
	if err := s.purgeBlocked(ctx, c); err != nil {
		return err
	}
	s.bg(func() { s.indexAllowed(context.WithoutCancel(ctx), c) })
	return nil
}

func blocked(labels, allowed []string) bool {
	for _, l := range labels {
		if !slices.Contains(allowed, l) {
			return true
		}
	}
	return false
}

// purgeBlocked drops the text of every document that carries a label nobody allowed.
func (s *Service) purgeBlocked(ctx context.Context, c Connection) error {
	docs, err := s.cfg.Store.WithLabels(ctx, c.Org, c.Provider)
	if err != nil {
		return err
	}
	for _, d := range docs {
		if blocked(d.Labels, c.AllowedLabels) && d.Status != StatusLabel {
			d.Status, d.IndexedAt = StatusLabel, time.Time{}
			if err := s.cfg.Store.PutDoc(ctx, d, []Passage{}); err != nil {
				return err
			}
		}
	}
	return nil
}

// indexAllowed reads again the documents that were left out and are now allowed.
func (s *Service) indexAllowed(ctx context.Context, c Connection) {
	docs, err := s.cfg.Store.WithLabels(ctx, c.Org, c.Provider)
	if err != nil {
		return
	}
	conn, err := s.connector(ctx, c)
	if err != nil {
		return
	}
	for _, d := range docs {
		if d.Status != StatusLabel || blocked(d.Labels, c.AllowedLabels) {
			continue
		}
		it, err := conn.Item(ctx, d.ID)
		if err != nil {
			if errors.Is(err, ErrGone) {
				_ = s.deleteTree(ctx, c.Org, c.Provider, d.ID)
			}
			continue
		}
		if err := s.apply(ctx, c, conn, it); err != nil {
			s.cfg.Log.Warn("extdocs: indexing an allowed document failed", "org", c.Org, "provider", c.Provider, "code", code(err))
		}
	}
}

func (s *Service) bg(fn func()) {
	s.wg.Add(1)
	go func() {
		defer s.wg.Done()
		fn()
	}()
}

// OfficeGroups reads the groups that stand for a department.
func (s *Service) OfficeGroups(ctx context.Context, org string, p Provider, office string) ([]string, error) {
	return s.cfg.Store.OfficeGroups(ctx, org, p, office)
}

// SetOfficeGroups says which groups of the source stand for a department (what a scheduled run of its agents may read).
func (s *Service) SetOfficeGroups(ctx context.Context, org, actor string, p Provider, office string, groups []string) error {
	if !p.Valid() || office == "" {
		return ErrInvalid
	}
	if _, err := s.cfg.Store.Connection(ctx, org, p); err != nil {
		return err
	}
	groups = uniq(lowerAll(groups))
	if err := s.cfg.Store.SetOfficeGroups(ctx, org, p, office, groups); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "extdocs.office_group_changed", map[string]any{"provider": string(p), "office": office, "groups": groups})
	return nil
}

// ---- sync ----

// RequestSync starts a round in the background (one at a time per source).
func (s *Service) RequestSync(org string, p Provider) {
	s.bg(func() {
		if err := s.SyncOnce(context.Background(), org, p); err != nil {
			s.cfg.Log.Warn("extdocs: sync failed", "org", org, "provider", p, "code", code(err))
		}
	})
}

// Start runs the rounds of every connected organization until ctx ends.
func (s *Service) Start(ctx context.Context) {
	s.bg(func() {
		t := time.NewTicker(s.cfg.Interval)
		defer t.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-t.C:
				if s.cfg.Orgs == nil {
					continue
				}
				orgs, err := s.cfg.Orgs(ctx)
				if err != nil {
					continue
				}
				for _, org := range orgs {
					for _, p := range []Provider{M365, Google} {
						if _, err := s.cfg.Store.Connection(ctx, org, p); err == nil {
							if err := s.SyncOnce(ctx, org, p); err != nil {
								s.cfg.Log.Warn("extdocs: sync failed", "org", org, "provider", p, "code", code(err))
							}
						}
					}
				}
			}
		}
	})
}

const maxRounds = 2000

// SyncOnce reads what changed at the source since the last time: new and changed documents are indexed, deleted ones
// dropped, and a change of permissions or labels takes effect. A round that is already running is not started again.
func (s *Service) SyncOnce(ctx context.Context, org string, p Provider) error {
	k := ck(org, p)
	s.mu.Lock()
	if s.running[k] {
		s.mu.Unlock()
		return nil
	}
	s.running[k] = true
	s.mu.Unlock()
	defer func() {
		s.mu.Lock()
		delete(s.running, k)
		s.mu.Unlock()
	}()

	c, err := s.cfg.Store.Connection(ctx, org, p)
	if err != nil {
		return err
	}
	err = s.syncAll(ctx, c)
	_ = s.cfg.Store.SetSyncResult(ctx, org, p, s.cfg.Now(), code(err))
	return err
}

func (s *Service) syncAll(ctx context.Context, c Connection) error {
	conn, err := s.connector(ctx, c)
	if err != nil {
		return err
	}
	scopes, err := conn.Scopes(ctx)
	if err != nil {
		return err
	}
	for _, scope := range scopes {
		if err := s.syncScope(ctx, c, conn, scope); err != nil {
			return err
		}
	}
	return s.refreshReaders(ctx, c, conn)
}

func (s *Service) syncScope(ctx context.Context, c Connection, conn Connector, scope string) error {
	cursor, err := s.cfg.Store.Cursor(ctx, c.Org, c.Provider, scope)
	if err != nil {
		return err
	}
	for i := 0; i < maxRounds; i++ {
		if err := ctx.Err(); err != nil {
			return err
		}
		page, err := conn.Delta(ctx, scope, cursor)
		if err != nil {
			if errors.Is(err, ErrGone) && cursor != "" {
				cursor = "" // the source forgot our place (an expired delta): start the round over
				_ = s.cfg.Store.SetCursor(ctx, c.Org, c.Provider, scope, "")
				continue
			}
			return err
		}
		for _, it := range page.Items {
			if err := s.apply(ctx, c, conn, it); err != nil {
				return err
			}
		}
		if page.Final != "" {
			return s.cfg.Store.SetCursor(ctx, c.Org, c.Provider, scope, page.Final)
		}
		cursor = page.Next
		if err := s.cfg.Store.SetCursor(ctx, c.Org, c.Provider, scope, cursor); err != nil {
			return err
		}
	}
	return ErrUnavailable
}

// apply puts one change of the source into the index.
func (s *Service) apply(ctx context.Context, c Connection, conn Connector, it Item) error {
	org, p := c.Org, c.Provider
	if it.Deleted {
		return s.deleteTree(ctx, org, p, it.ID)
	}
	if it.Folder {
		return nil
	}
	now := s.cfg.Now()
	old, err := s.cfg.Store.Doc(ctx, org, p, it.ID)
	if err != nil && !errors.Is(err, ErrNotFound) {
		return err
	}
	have := err == nil
	d := Document{Org: org, Provider: p, ID: it.ID, Scope: it.Scope, ParentID: it.ParentID, Name: it.Name, Link: it.Link, Mime: it.Mime, ETag: it.ETag,
		Modified: it.Modified, Labels: it.Labels, Readers: it.Readers, PermsCheckedAt: now}
	if blocked(it.Labels, c.AllowedLabels) { // a labelled document: out, with no text kept
		d.Status = StatusLabel
		return s.cfg.Store.PutDoc(ctx, d, []Passage{})
	}
	d.Status = StatusIndexed
	if have && old.Status == StatusIndexed && it.ETag != "" && old.ETag == it.ETag { // only who can read it (or its name) changed
		d.IndexedAt = old.IndexedAt
		return s.cfg.Store.PutDoc(ctx, d, nil)
	}
	text, err := conn.Content(ctx, it)
	if err != nil {
		if errors.Is(err, ErrGone) {
			return s.deleteTree(ctx, org, p, it.ID)
		}
		return err
	}
	d.IndexedAt = now
	return s.cfg.Store.PutDoc(ctx, d, s.passages(ctx, org, it.Name, text))
}

// deleteTree drops a document and, when it was a folder, everything under it.
func (s *Service) deleteTree(ctx context.Context, org string, p Provider, id string) error {
	queue := []string{id}
	for i := 0; i < len(queue) && i < 100000; i++ {
		kids, err := s.cfg.Store.Children(ctx, org, p, queue[i])
		if err != nil {
			return err
		}
		queue = append(queue, kids...)
	}
	for _, d := range queue {
		if err := s.cfg.Store.DeleteDoc(ctx, org, p, d); err != nil {
			return err
		}
	}
	return nil
}

const refreshBatch = 200

// refreshReaders reads again from the source the permissions and labels of the documents not read for a while: a
// change of sharing that the delta did not report is still picked up.
func (s *Service) refreshReaders(ctx context.Context, c Connection, conn Connector) error {
	docs, err := s.cfg.Store.StaleReaders(ctx, c.Org, c.Provider, s.cfg.Now().Add(-s.cfg.PermsMaxAge), refreshBatch)
	if err != nil {
		return err
	}
	for _, d := range docs {
		it, err := conn.Item(ctx, d.ID)
		if err != nil {
			if errors.Is(err, ErrGone) {
				if err := s.deleteTree(ctx, c.Org, c.Provider, d.ID); err != nil {
					return err
				}
				continue
			}
			return err
		}
		if err := s.apply(ctx, c, conn, it); err != nil {
			return err
		}
	}
	return nil
}

// passages splits and embeds the text of a document. A document with no text is found by its name.
func (s *Service) passages(ctx context.Context, org, name, text string) []Passage {
	if strings.TrimSpace(text) == "" {
		return []Passage{{Idx: 0, Text: name}}
	}
	chunks := docindex.Split(text, docindex.ChunkOptions{}, 400)
	out := make([]Passage, 0, len(chunks))
	for i, ch := range chunks {
		out = append(out, Passage{Idx: i, Heading: ch.Heading, Page: ch.Page, Text: ch.Text})
	}
	if len(out) == 0 {
		return []Passage{{Idx: 0, Text: name}}
	}
	if s.cfg.Embed == nil {
		return out
	}
	const batch = 64
	for from := 0; from < len(out); from += batch {
		to := min(from+batch, len(out))
		texts := make([]string, 0, to-from)
		for _, p := range out[from:to] {
			texts = append(texts, p.Text)
		}
		vecs, model, reason := s.cfg.Embed(ctx, org, texts)
		if reason != "" || len(vecs) != len(texts) {
			break // keyword search only for the rest (data policy, budget or the provider)
		}
		for i := range texts {
			out[from+i].Vec, out[from+i].Model = vecs[i], model
		}
	}
	return out
}

// ---- search ----

// SearchQuery is a question to the connected sources.
type SearchQuery struct {
	// Person is the user the answer is for ("" = nobody: a scheduled or system run).
	Person string
	// Office is the department of the asker, used when there is no person.
	Office string
	Query  string
	Limit  int
}

// identity fetches (live, with a short memory) what a person is for a source.
func (s *Service) identity(ctx context.Context, org string, p Provider, conn Connector, email string) (Identity, error) {
	k := ck(org, p) + "|" + email
	s.mu.Lock()
	if c, ok := s.idents[k]; ok && s.cfg.Now().Before(c.exp) {
		s.mu.Unlock()
		return c.id, nil
	}
	s.mu.Unlock()
	id, err := conn.Identity(ctx, email)
	if err != nil {
		return Identity{}, err
	}
	s.mu.Lock()
	s.idents[k] = cachedIdentity{id: id, exp: s.cfg.Now().Add(s.cfg.IdentityTTL)}
	s.mu.Unlock()
	return id, nil
}

// who is the asker for one source: the keys that open documents and, for a person, their address.
func (s *Service) who(ctx context.Context, c Connection, conn Connector, q SearchQuery) (keys []string, email string, ok bool) {
	if q.Person != "" {
		if s.cfg.PersonEmail == nil {
			return nil, "", false
		}
		e, err := s.cfg.PersonEmail(ctx, c.Org, q.Person)
		if err != nil || strings.TrimSpace(e) == "" {
			return nil, "", false
		}
		email = strings.ToLower(strings.TrimSpace(e))
		id, err := s.identity(ctx, c.Org, c.Provider, conn, email)
		if err != nil {
			return nil, "", false // fails closed: no identity, no documents
		}
		return id.Keys, email, true
	}
	// nobody: what is shared with the department's group or with the whole organization
	keys = []string{KeyAnyone}
	if c.Provider == M365 {
		keys = append(keys, KeyOrg)
	} else if c.Config.Domain != "" {
		keys = append(keys, DomainKey(c.Config.Domain))
	}
	if q.Office != "" {
		gs, err := s.cfg.Store.OfficeGroups(ctx, c.Org, c.Provider, q.Office)
		if err != nil {
			return nil, "", false
		}
		for _, g := range gs {
			keys = append(keys, GroupKey(g))
		}
	}
	return keys, "", true
}

// Search answers for one person (or for nobody). Documents the asker cannot read at the source are never ranked, and
// the best results are asked about again at the source before they are returned.
func (s *Service) Search(ctx context.Context, org string, q SearchQuery) ([]Hit, error) {
	q.Query = strings.TrimSpace(q.Query)
	if q.Query == "" {
		return nil, nil
	}
	if q.Limit <= 0 || q.Limit > 20 {
		q.Limit = 5
	}
	conns, err := s.cfg.Store.Connections(ctx, org)
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(ctx, s.cfg.RecheckTimeout+8*time.Second)
	defer cancel()
	var all []Hit
	for _, c := range conns {
		conn, err := s.connector(ctx, c)
		if err != nil {
			continue
		}
		if q.Person != "" {
			if d, ok := s.delegator(ctx, c); ok {
				if hits, used := s.searchDelegated(ctx, c, conn, d, q); used {
					all = append(all, hits...)
					continue
				}
				if ModeOf(c) == AuthRequired {
					continue // no personal account, no documents: there is no fallback to the company's app
				}
			}
		}
		keys, email, ok := s.who(ctx, c, conn, q)
		if !ok {
			continue
		}
		check := func(id string) bool { return s.stillReadable(ctx, c, conn, id, email, keys) }
		hits, err := s.searchOne(ctx, c, check, keys, q)
		if err != nil {
			s.cfg.Log.Warn("extdocs: search failed", "org", org, "provider", c.Provider, "code", code(err))
			continue
		}
		all = append(all, hits...)
	}
	slices.SortStableFunc(all, func(a, b Hit) int {
		switch {
		case a.Score > b.Score:
			return -1
		case a.Score < b.Score:
			return 1
		}
		return 0
	})
	if len(all) > q.Limit {
		all = all[:q.Limit]
	}
	return all, nil
}

const candidateCap = 5000

func (s *Service) searchOne(ctx context.Context, c Connection, stillReadable func(id string) bool, keys []string, q SearchQuery) ([]Hit, error) {
	st := s.cfg.Store
	kw, err := st.Keyword(ctx, c.Org, c.Provider, keys, q.Query, 50)
	if err != nil {
		return nil, err
	}
	var kwKeys, semKeys []docindex.Key
	for _, f := range kw {
		kwKeys = append(kwKeys, docindex.Key{FileID: f.DocID, Idx: f.Idx})
	}
	if s.cfg.EmbedQuery != nil {
		if vecs, model, reason := s.cfg.EmbedQuery(ctx, c.Org, []string{q.Query}); reason == "" && len(vecs) == 1 {
			if cands, err := st.Candidates(ctx, c.Org, c.Provider, keys, model, candidateCap); err == nil {
				type scored struct {
					k docindex.Key
					s float64
				}
				var sc []scored
				for _, cd := range cands {
					if v := docindex.Cosine(vecs[0], cd.Vec); v > 0 {
						sc = append(sc, scored{docindex.Key{FileID: cd.DocID, Idx: cd.Idx}, v})
					}
				}
				slices.SortStableFunc(sc, func(a, b scored) int {
					switch {
					case a.s > b.s:
						return -1
					case a.s < b.s:
						return 1
					}
					return 0
				})
				for i := 0; i < len(sc) && i < 50; i++ {
					semKeys = append(semKeys, sc[i].k)
				}
			}
		}
	}
	ranked := docindex.Fuse(docindex.RRFK, kwKeys, semKeys)
	deadline := s.cfg.Now().Add(s.cfg.RecheckTimeout)
	var out []Hit
	seen := map[string]bool{}
	for _, r := range ranked {
		if len(out) >= q.Limit || s.cfg.Now().After(deadline) || ctx.Err() != nil {
			break
		}
		if seen[r.Key.FileID] {
			continue
		}
		seen[r.Key.FileID] = true
		if !stillReadable(r.Key.FileID) {
			continue
		}
		d, p, err := st.Passage(ctx, c.Org, c.Provider, r.Key.FileID, r.Key.Idx)
		if err != nil {
			continue
		}
		out = append(out, Hit{Provider: c.Provider, DocID: d.ID, Name: d.Name, Link: d.Link, Snippet: docindex.Snippet(p.Text, q.Query), Modified: d.Modified, Score: r.Score})
	}
	return out, nil
}

// stillReadable asks the source again. Anything but a clear yes is a no.
func (s *Service) stillReadable(ctx context.Context, c Connection, conn Connector, id, email string, keys []string) bool {
	var ok bool
	var err error
	if email != "" {
		ok, err = conn.CanRead(ctx, id, email, Identity{Keys: keys})
	} else {
		var readers []string
		if readers, err = conn.Readers(ctx, id); err == nil {
			ok = Overlaps(readers, keys)
		}
	}
	if err == nil {
		if !ok { // no: the index may hold old readers. Read them again so the next search is right without waiting for a sync
			if it, ierr := conn.Item(ctx, id); ierr == nil {
				_ = s.apply(ctx, c, conn, it)
			}
		}
		return ok
	}
	if errors.Is(err, ErrGone) { // the person cannot see it, or it is gone: find out which, and tidy the index
		if it, ierr := conn.Item(ctx, id); errors.Is(ierr, ErrGone) {
			_ = s.deleteTree(ctx, c.Org, c.Provider, id)
		} else if ierr == nil {
			_ = s.apply(ctx, c, conn, it) // its permissions had changed: keep them current
		}
	}
	return false
}

// SearchExternal is the drive's door (drive.ExternalSearcher).
func (s *Service) SearchExternal(ctx context.Context, org string, q drive.ExternalQuery) ([]drive.ExternalHit, error) {
	hits, err := s.Search(ctx, org, SearchQuery{Person: q.Person, Office: q.Office, Query: q.Query, Limit: q.Limit})
	if err != nil {
		return nil, err
	}
	out := make([]drive.ExternalHit, 0, len(hits))
	for _, h := range hits {
		eh := drive.ExternalHit{Provider: string(h.Provider), Name: h.Name, Link: h.Link, Snippet: h.Snippet}
		if !h.Modified.IsZero() {
			eh.Modified = h.Modified.UTC().Format(time.RFC3339)
		}
		out = append(out, eh)
	}
	return out, nil
}

var _ drive.ExternalSearcher = (*Service)(nil)

// ListFor lists what a person can open in the connected sources, newest first, or what matches q.
func (s *Service) ListFor(ctx context.Context, org, person, q string, limit int) ([]Hit, error) {
	if person == "" {
		return nil, nil
	}
	if strings.TrimSpace(q) != "" {
		return s.Search(ctx, org, SearchQuery{Person: person, Query: q, Limit: limit})
	}
	if limit <= 0 || limit > 100 {
		limit = 30
	}
	conns, err := s.cfg.Store.Connections(ctx, org)
	if err != nil {
		return nil, err
	}
	var out []Hit
	for _, c := range conns {
		conn, err := s.connector(ctx, c)
		if err != nil {
			continue
		}
		var keys []string
		var ok bool
		if d, dok := s.delegator(ctx, c); dok {
			if access, aok := s.userAccess(ctx, c, d, person); aok {
				if email, err := s.personEmail(ctx, c.Org, person); err == nil {
					keys, ok = s.delegatedKeys(ctx, c, conn, d, access, person, email)
				}
			}
			if !ok && ModeOf(c) == AuthRequired {
				continue
			}
		}
		if !ok {
			keys, _, ok = s.who(ctx, c, conn, SearchQuery{Person: person})
		}
		if !ok {
			continue
		}
		docs, err := s.cfg.Store.List(ctx, org, c.Provider, keys, limit)
		if err != nil {
			return nil, err
		}
		for _, d := range docs {
			out = append(out, Hit{Provider: c.Provider, DocID: d.ID, Name: d.Name, Link: d.Link, Modified: d.Modified})
		}
	}
	slices.SortStableFunc(out, func(a, b Hit) int { return b.Modified.Compare(a.Modified) })
	if len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}
