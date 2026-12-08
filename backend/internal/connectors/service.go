package connectors

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"strings"
	"time"

	"aiworkforce/backend/internal/connections"
)

// AuditFunc records one audit entry of the organization. Details never carry a token, an address of the internal
// network, an argument or an answer.
type AuditFunc func(ctx context.Context, org, actor, action, id string, details map[string]any)

// Config wires the Service.
type Config struct {
	Store Store
	Audit AuditFunc
	Now   func() time.Time
	// Hub is the live links; nil builds one.
	Hub *Hub
	// ServerURL is the public API address the connector must use (https://host/api/v1), shown in the install steps.
	ServerURL string
}

// Service is the registry and the entry point of the relay.
type Service struct {
	Config
}

var _ connections.ConnectorRelay = (*Service)(nil)

// New builds a Service.
func New(c Config) (*Service, error) {
	if c.Store == nil {
		return nil, errors.New("connectors: store required")
	}
	if c.Now == nil {
		c.Now = time.Now
	}
	if c.Audit == nil {
		c.Audit = func(context.Context, string, string, string, string, map[string]any) {}
	}
	if c.Hub == nil {
		c.Hub = NewHub()
	}
	s := &Service{Config: c}
	s.Hub.now = c.Now
	s.Hub.OnTouch = func(org, id string, at time.Time) {
		// A short context of its own: the link outlives any request.
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = s.Store.Touch(ctx, org, id, at, "", "")
	}
	return s, nil
}

func hashToken(t string) string {
	sum := sha256.Sum256([]byte(t))
	return hex.EncodeToString(sum[:])
}

// newToken returns 256 random bits as text with a prefix that says what it is.
func newToken(prefix string) string {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		panic("connectors: no randomness: " + err.Error())
	}
	return prefix + base64.RawURLEncoding.EncodeToString(b)
}

func newID() string {
	b := make([]byte, 9)
	_, _ = rand.Read(b)
	return "cn_" + strings.ToLower(hex.EncodeToString(b))
}

func hint(tok string) string {
	if len(tok) < 4 {
		return ""
	}
	return tok[len(tok)-4:]
}

// Prefixes of the two tokens: an administrator can tell them apart, and a log scanner can find a leaked one.
const (
	enrolPrefix = "wfc_enrol_"
	credPrefix  = "wfc_"
)

func (s *Service) view(c Connector) View {
	v := View{ID: c.ID, Name: c.Name, Status: c.Status, Version: c.Version, Platform: c.Platform, CredHint: c.CredHint,
		CreatedAt: c.CreatedAt, EnrolledAt: c.EnrolledAt, LastSeenAt: c.LastSeenAt, RevokedAt: c.RevokedAt}
	switch c.Status {
	case StatusPending:
		v.State = "waiting"
		v.EnrolExpiresAt = c.EnrolExpiresAt
		v.CredHint, v.Version, v.Platform = "", "", ""
	case StatusRevoked:
		v.State = "revoked"
	default:
		v.Online = s.Hub.Online(c.OrgID, c.ID)
		v.State = "offline"
		if v.Online {
			v.State = "online"
		}
	}
	return v
}

// Created is what an administrator gets exactly once: the connector and its enrolment token.
type Created struct {
	Connector View      `json:"connector"`
	Token     string    `json:"token"`
	ExpiresAt time.Time `json:"expires_at"`
	ServerURL string    `json:"server_url"`
}

func cleanName(name string) (string, error) {
	name = strings.Join(strings.Fields(name), " ")
	if name == "" || len([]rune(name)) > maxNameRunes {
		return "", fmt.Errorf("%w: name is required (max %d characters)", ErrInvalid, maxNameRunes)
	}
	return name, nil
}

// Create registers a connector and returns its one-time enrolment token (valid EnrolTTL).
func (s *Service) Create(ctx context.Context, org, actor, name string) (Created, error) {
	name, err := cleanName(name)
	if err != nil {
		return Created{}, err
	}
	all, err := s.Store.List(ctx, org)
	if err != nil {
		return Created{}, err
	}
	live := 0
	for _, c := range all {
		if c.Status != StatusRevoked {
			live++
		}
	}
	if live >= MaxPerOrg {
		return Created{}, ErrLimit
	}
	now := s.Now().UTC()
	exp := now.Add(EnrolTTL)
	tok := newToken(enrolPrefix)
	c := Connector{ID: newID(), OrgID: org, Name: name, Status: StatusPending, EnrolHash: hashToken(tok), EnrolExpiresAt: &exp,
		CreatedBy: actor, CreatedAt: now}
	if err := s.Store.Create(ctx, c); err != nil {
		return Created{}, err
	}
	s.Audit(ctx, org, actor, "connector.created", c.ID, map[string]any{"name": name})
	return Created{Connector: s.view(c), Token: tok, ExpiresAt: exp, ServerURL: s.ServerURL}, nil
}

// List returns the organization's connectors with their live state.
func (s *Service) List(ctx context.Context, org string) ([]View, error) {
	all, err := s.Store.List(ctx, org)
	if err != nil {
		return nil, err
	}
	out := make([]View, 0, len(all))
	for _, c := range all {
		out = append(out, s.view(c))
	}
	return out, nil
}

// Get returns one connector of the organization.
func (s *Service) Get(ctx context.Context, org, id string) (View, error) {
	c, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return View{}, err
	}
	return s.view(c), nil
}

// Enrolled is the answer of a successful enrolment.
type Enrolled struct {
	ConnectorID string `json:"connector_id"`
	Credential  string `json:"credential"`
}

// Enrol exchanges a one-time token for the long-lived credential. The token stops working at once.
func (s *Service) Enrol(ctx context.Context, token, version, platform string) (Enrolled, error) {
	h := hashToken(strings.TrimSpace(token))
	c, err := s.Store.ByHash(ctx, h)
	if err != nil || c.EnrolHash != h || c.Status != StatusPending {
		return Enrolled{}, ErrUnauthorized
	}
	now := s.Now().UTC()
	if c.EnrolExpiresAt == nil || !now.Before(*c.EnrolExpiresAt) {
		return Enrolled{}, ErrUnauthorized
	}
	cred := newToken(credPrefix)
	next := c
	next.Status, next.EnrolHash, next.EnrolExpiresAt = StatusActive, "", nil
	next.CredHash, next.NextCredHash, next.CredHint = hashToken(cred), "", hint(cred)
	next.Version, next.Platform = clip(version, 40), clip(platform, 40)
	next.EnrolledAt, next.LastSeenAt = &now, &now
	if err := s.Store.Enrol(ctx, next, h); err != nil {
		if errors.Is(err, ErrNotFound) {
			return Enrolled{}, ErrUnauthorized // somebody else used the token first
		}
		return Enrolled{}, err
	}
	s.Audit(ctx, c.OrgID, "connector:"+c.ID, "connector.enrolled", c.ID, map[string]any{"version": next.Version, "platform": next.Platform})
	return Enrolled{ConnectorID: c.ID, Credential: cred}, nil
}

func clip(s string, n int) string {
	s = strings.TrimSpace(s)
	if len(s) > n {
		s = s[:n]
	}
	return s
}

// Authenticate checks the credential of a link. A rotation in progress accepts both credentials; the first use of the
// new one makes it the only one.
func (s *Service) Authenticate(ctx context.Context, cred string) (Connector, error) {
	h := hashToken(strings.TrimSpace(cred))
	c, err := s.Store.ByHash(ctx, h)
	if err != nil {
		return Connector{}, ErrUnauthorized
	}
	if c.Status != StatusActive {
		return Connector{}, ErrUnauthorized
	}
	switch {
	case c.CredHash == h:
	case c.NextCredHash == h:
		c.CredHash, c.NextCredHash = c.NextCredHash, ""
		if err := s.Store.Update(ctx, c); err != nil {
			return Connector{}, err
		}
	default:
		return Connector{}, ErrUnauthorized
	}
	return c, nil
}

// Connected is called by the handler when a link is accepted; it records the version and the audit entry.
func (s *Service) Connected(ctx context.Context, c Connector, version, platform string) {
	now := s.Now().UTC()
	_ = s.Store.Touch(ctx, c.OrgID, c.ID, now, clip(version, 40), clip(platform, 40))
	s.Audit(ctx, c.OrgID, "connector:"+c.ID, "connector.connected", c.ID, map[string]any{"version": clip(version, 40), "platform": clip(platform, 40)})
}

// Disconnected records the end of a link.
func (s *Service) Disconnected(ctx context.Context, c Connector) {
	s.Audit(ctx, c.OrgID, "connector:"+c.ID, "connector.disconnected", c.ID, nil)
}

// Rotate replaces the credential of a connected connector: the new one travels through the link, the connector saves
// it and confirms. Offline connectors cannot be rotated here; ReissueToken is the way back for them.
func (s *Service) Rotate(ctx context.Context, org, id, actor string) (View, error) {
	c, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return View{}, err
	}
	if c.Status != StatusActive {
		return View{}, fmt.Errorf("%w: the connector is not active", ErrConflict)
	}
	if !s.Hub.Online(org, id) {
		return View{}, ErrOffline
	}
	cred := newToken(credPrefix)
	// The new hash is stored BEFORE it is sent: if the acknowledgement is lost the connector can still come back.
	c.NextCredHash = hashToken(cred)
	if err := s.Store.Update(ctx, c); err != nil {
		return View{}, err
	}
	if err := s.Hub.Rotate(ctx, org, id, cred); err != nil {
		return View{}, err
	}
	// Read it again: a revocation while we waited for the acknowledgement must not be undone.
	if c, err = s.Store.Get(ctx, org, id); err != nil {
		return View{}, err
	}
	if c.Status != StatusActive {
		return View{}, fmt.Errorf("%w: the connector is not active", ErrConflict)
	}
	now := s.Now().UTC()
	c.CredHash, c.NextCredHash, c.CredHint, c.RotatedAt = hashToken(cred), "", hint(cred), &now
	if err := s.Store.Update(ctx, c); err != nil {
		return View{}, err
	}
	s.Audit(ctx, org, actor, "connector.rotated", id, nil)
	return s.view(c), nil
}

// ReissueToken invalidates the connector's credential, disconnects it and returns a new one-time token: the way to
// link a connector that was lost, reinstalled or whose credential is suspect.
func (s *Service) ReissueToken(ctx context.Context, org, id, actor string) (Created, error) {
	c, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return Created{}, err
	}
	if c.Status == StatusRevoked {
		return Created{}, fmt.Errorf("%w: the connector is revoked", ErrConflict)
	}
	now := s.Now().UTC()
	exp := now.Add(EnrolTTL)
	tok := newToken(enrolPrefix)
	c.Status, c.EnrolHash, c.EnrolExpiresAt = StatusPending, hashToken(tok), &exp
	c.CredHash, c.NextCredHash, c.CredHint = "", "", ""
	if err := s.Store.Update(ctx, c); err != nil {
		return Created{}, err
	}
	s.Hub.Kick(id, "revoked") // the old credential is dead: the program stops instead of retrying
	s.Audit(ctx, org, actor, "connector.token_reissued", id, nil)
	return Created{Connector: s.view(c), Token: tok, ExpiresAt: exp, ServerURL: s.ServerURL}, nil
}

// Revoke ends a connector for good: its link closes now and its credential never works again.
func (s *Service) Revoke(ctx context.Context, org, id, actor string) (View, error) {
	c, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return View{}, err
	}
	if c.Status != StatusRevoked {
		now := s.Now().UTC()
		c.Status, c.RevokedAt, c.RevokedBy = StatusRevoked, &now, actor
		c.EnrolHash, c.EnrolExpiresAt, c.CredHash, c.NextCredHash = "", nil, "", ""
		if err := s.Store.Update(ctx, c); err != nil {
			return View{}, err
		}
		s.Audit(ctx, org, actor, "connector.revoked", id, nil)
	}
	s.Hub.Kick(id, "revoked")
	return s.view(c), nil
}

// Usable implements connections.ConnectorRelay: the connector is the organization's and is not revoked.
func (s *Service) Usable(ctx context.Context, org, id string) error {
	c, err := s.Store.Get(ctx, org, id)
	if err != nil {
		if errors.Is(err, ErrNotFound) {
			return connections.ErrConnectorUnknown
		}
		return err
	}
	if c.Status == StatusRevoked {
		return connections.ErrConnectorUnknown
	}
	return nil
}
