// Package channels holds the generic ENTRY POINTS of a company: besides the employee chat (/asistente) it can open
//
//   - api     an authenticated HTTP endpoint for its own systems (a bearer token),
//   - email   an inbound e-mail address per department (we run no mail server: the company points an inbound-parse provider at
//     the webhook of the channel; Gmail, Slack and the like are not integrated),
//   - widget  a small chat the company embeds in its intranet (a public key, the exact origins that may use it, and short-lived
//     signed sessions).
//
// Every channel is tied to ONE department and to a SPONSOR: a person of the company who answers for it. A call through a channel
// is routed exactly like the chat of that person (the same router, the same "may this person use this agent" check, the same
// budgets and quotas, the same audit), restricted to the agents of the channel's department. It can never do more than the
// sponsor can do today, and it stops working the day the sponsor leaves the company.
//
// This package knows nothing about HTTP routing or the orchestrator: it creates and authenticates channels, signs widget sessions,
// builds the unguessable department address and applies the sender rules. internal/api wires it to the chat.
package channels

import (
	"context"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base32"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Kinds.
const (
	KindAPI    = "api"
	KindEmail  = "email"
	KindWidget = "widget"
)

// Token prefixes (secret scanners and humans recognize them).
const (
	PrefixAPI    = "epk_"
	PrefixWidget = "wgt_"
	PrefixEmail  = "eml_"
)

// Limits.
const (
	MaxChannelsPerOrg = 50
	DefaultDailyLimit = 500
	MaxOrigins        = 20
	MaxSenders        = 100
	SessionTTL        = 30 * time.Minute
)

// Errors.
var (
	// ErrUnauthorized: the secret is missing, unknown or revoked (one answer for all, so secrets cannot be probed).
	ErrUnauthorized = errors.New("channels: invalid, expired or revoked credential")
	// ErrOriginNotAllowed: the page that calls is not one of the origins of the widget.
	ErrOriginNotAllowed = errors.New("channels: origin not allowed")
	// ErrLimit: the channel reached its daily limit.
	ErrLimit = errors.New("channels: daily limit reached")
	// ErrNoInboundDomain: the platform has no domain for inbound e-mail.
	ErrNoInboundDomain = fmt.Errorf("%w: the platform has no inbound e-mail domain configured", domain.ErrInvalid)
)

// Channel is one entry point (never carries its secrets).
type Channel struct {
	OrgID          string     `json:"-"`
	ID             string     `json:"id"`
	Kind           string     `json:"kind"`
	Name           string     `json:"name"`
	OfficeID       string     `json:"office_id"`
	SponsorID      string     `json:"sponsor_id"`
	SecretPrefix   string     `json:"secret_prefix"`
	AllowedOrigins []string   `json:"allowed_origins"`
	AllowedSenders []string   `json:"allowed_senders"`
	DailyLimit     int        `json:"daily_limit"`
	CreatedBy      string     `json:"created_by,omitempty"`
	CreatedAt      time.Time  `json:"created_at"`
	RevokedAt      *time.Time `json:"revoked_at,omitempty"`
	LastUsedAt     *time.Time `json:"last_used_at,omitempty"`
}

// Active says whether the channel can be used.
func (c Channel) Active() bool { return c.RevokedAt == nil }

// Store keeps the channels (memory, or Postgres: migration 1283).
type Store interface {
	Insert(ctx context.Context, c Channel, secretHash, addressHash string) error
	List(ctx context.Context, org string) ([]Channel, error)
	Get(ctx context.Context, org, id string) (Channel, error)
	Revoke(ctx context.Context, org, id string, at time.Time) error
	// BySecret finds a channel by the hash of its token/key across companies (the bearer does not say which one it belongs to).
	BySecret(ctx context.Context, hash string) (Channel, error)
	// ByAddress finds an e-mail channel by the hash of its department address.
	ByAddress(ctx context.Context, hash string) (Channel, error)
	Touch(ctx context.Context, org, id string, at time.Time) error
	// Allow counts one message of the channel today and says whether it was within the daily limit.
	Allow(ctx context.Context, org, id string, day time.Time, limit int) (bool, error)
}

// Service creates and authenticates channels.
type Service struct {
	Store Store
	// InboundDomain is the domain of the department e-mail addresses ("in.example.com"); empty = no e-mail channels.
	InboundDomain string
	// SigningKey signs the widget sessions (32+ random bytes). Without one the widget is off.
	SigningKey []byte
	Now        func() time.Time
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

// New is what a creator asks for.
type New struct {
	Kind           string
	Name           string
	OfficeID       string
	SponsorID      string
	AllowedOrigins []string
	AllowedSenders []string
	DailyLimit     int
	CreatedBy      string
	// OfficeSlug names the department in the e-mail address (readable, not secret).
	OfficeSlug string
}

// Secrets are shown once, when the channel is created.
type Secrets struct {
	// Token is the API token, the widget key or the e-mail webhook token.
	Token string `json:"token"`
	// Address is the department's inbound e-mail address (e-mail channels).
	Address string `json:"address,omitempty"`
}

func randomString(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return base64.RawURLEncoding.EncodeToString(b)
}

// Hash is what is stored of a secret: sha256 hex. The secrets carry 256 bits, so a fast unsalted hash is right.
func Hash(secret string) string {
	sum := sha256.Sum256([]byte(secret))
	return hex.EncodeToString(sum[:])
}

var (
	slugRe   = regexp.MustCompile(`[^a-z0-9]+`)
	originRe = regexp.MustCompile(`^https?://[a-z0-9.-]+(:[0-9]{1,5})?$`)
	b32      = base32.StdEncoding.WithPadding(base32.NoPadding)
)

// NormalizeOrigin returns scheme://host[:port] in lower case, or an error. Paths, queries, wildcards and userinfo are refused: an
// origin is matched exactly, never by pattern (a pattern is how "*.example.com" becomes "evil-example.com").
func NormalizeOrigin(o string) (string, error) {
	o = strings.ToLower(strings.TrimSpace(o))
	if !originRe.MatchString(o) {
		return "", fmt.Errorf("%w: %q is not an origin such as https://intranet.example.com", domain.ErrInvalid, o)
	}
	u, err := url.Parse(o)
	if err != nil || u.Host == "" || strings.HasPrefix(u.Host, ".") || strings.Contains(u.Host, "..") {
		return "", fmt.Errorf("%w: %q is not an origin", domain.ErrInvalid, o)
	}
	return o, nil
}

func cleanSenders(in []string) ([]string, error) {
	out := []string{}
	for _, v := range in {
		v = strings.ToLower(strings.TrimSpace(v))
		if v == "" {
			continue
		}
		if len(v) > 200 || strings.ContainsAny(v, " ,;<>\"'\r\n") || (!strings.Contains(v, "@")) {
			return nil, fmt.Errorf("%w: %q is not an address (a@x.com) or a domain (@x.com)", domain.ErrInvalid, v)
		}
		if !slices.Contains(out, v) {
			out = append(out, v)
		}
	}
	if len(out) > MaxSenders {
		return nil, fmt.Errorf("%w: at most %d senders", domain.ErrInvalid, MaxSenders)
	}
	return out, nil
}

// SenderAllowed says whether an address passes the sender list ("" list = everybody). Entries are exact addresses or "@domain".
func SenderAllowed(list []string, addr string) bool {
	if len(list) == 0 {
		return true
	}
	addr = strings.ToLower(strings.TrimSpace(addr))
	at := strings.LastIndex(addr, "@")
	if at <= 0 {
		return false
	}
	for _, e := range list {
		if e == addr || (strings.HasPrefix(e, "@") && e == addr[at:]) {
			return true
		}
	}
	return false
}

// Create makes a channel and returns its secrets once.
func (s *Service) Create(ctx context.Context, org string, in New) (Channel, Secrets, error) {
	if !slices.Contains([]string{KindAPI, KindEmail, KindWidget}, in.Kind) {
		return Channel{}, Secrets{}, fmt.Errorf("%w: kind must be api, email or widget", domain.ErrInvalid)
	}
	name := strings.TrimSpace(in.Name)
	if name == "" || len([]rune(name)) > 80 {
		return Channel{}, Secrets{}, fmt.Errorf("%w: a name of up to 80 characters is required", domain.ErrInvalid)
	}
	if strings.TrimSpace(in.SponsorID) == "" {
		return Channel{}, Secrets{}, fmt.Errorf("%w: a sponsor is required", domain.ErrInvalid)
	}
	limit := in.DailyLimit
	if limit == 0 {
		limit = DefaultDailyLimit
	}
	if limit < 1 || limit > 100000 {
		return Channel{}, Secrets{}, fmt.Errorf("%w: the daily limit is between 1 and 100000", domain.ErrInvalid)
	}
	if cs, err := s.Store.List(ctx, org); err != nil {
		return Channel{}, Secrets{}, err
	} else if n := activeCount(cs); n >= MaxChannelsPerOrg {
		return Channel{}, Secrets{}, fmt.Errorf("%w: at most %d active channels", domain.ErrInvalid, MaxChannelsPerOrg)
	}
	c := Channel{OrgID: org, ID: "ch_" + hex.EncodeToString(randBytes(8)), Kind: in.Kind, Name: name, OfficeID: strings.TrimSpace(in.OfficeID),
		SponsorID: strings.TrimSpace(in.SponsorID), DailyLimit: limit, CreatedBy: in.CreatedBy, CreatedAt: s.now(),
		AllowedOrigins: []string{}, AllowedSenders: []string{}}
	var sec Secrets
	var addrHash string
	switch in.Kind {
	case KindAPI:
		sec.Token = PrefixAPI + randomString(32)
	case KindWidget:
		if len(s.SigningKey) < 32 {
			return Channel{}, Secrets{}, fmt.Errorf("%w: the widget is not configured on this server", domain.ErrInvalid)
		}
		if len(in.AllowedOrigins) == 0 || len(in.AllowedOrigins) > MaxOrigins {
			return Channel{}, Secrets{}, fmt.Errorf("%w: list the pages that may embed the widget (up to %d origins)", domain.ErrInvalid, MaxOrigins)
		}
		for _, o := range in.AllowedOrigins {
			n, err := NormalizeOrigin(o)
			if err != nil {
				return Channel{}, Secrets{}, err
			}
			if !slices.Contains(c.AllowedOrigins, n) {
				c.AllowedOrigins = append(c.AllowedOrigins, n)
			}
		}
		sec.Token = PrefixWidget + randomString(18)
	case KindEmail:
		if strings.TrimSpace(s.InboundDomain) == "" {
			return Channel{}, Secrets{}, ErrNoInboundDomain
		}
		senders, err := cleanSenders(in.AllowedSenders)
		if err != nil {
			return Channel{}, Secrets{}, err
		}
		c.AllowedSenders = senders
		sec.Token = PrefixEmail + randomString(32)
		local := s.newLocalPart(in.OfficeSlug)
		sec.Address = local + "@" + strings.ToLower(strings.TrimSpace(s.InboundDomain))
		addrHash = Hash(local)
	}
	c.SecretPrefix = sec.Token[:len(sec.Token)/6+4]
	if in.Kind == KindWidget { // the key is public: show it whole
		c.SecretPrefix = sec.Token
	}
	if err := s.Store.Insert(ctx, c, Hash(sec.Token), addrHash); err != nil {
		return Channel{}, Secrets{}, err
	}
	return c, sec, nil
}

func activeCount(cs []Channel) int {
	n := 0
	for _, c := range cs {
		if c.Active() {
			n++
		}
	}
	return n
}

func randBytes(n int) []byte {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return b
}

// newLocalPart is the unguessable part before the @ of a department address: a readable slug and 100 random bits.
func (s *Service) newLocalPart(slug string) string {
	slug = strings.Trim(slugRe.ReplaceAllString(strings.ToLower(slug), "-"), "-")
	if len(slug) > 24 {
		slug = strings.Trim(slug[:24], "-")
	}
	if slug == "" {
		slug = "dept"
	}
	return slug + "-" + strings.ToLower(b32.EncodeToString(randBytes(13)))
}

// LocalPart extracts the part before the @ of the address a mail was sent to, when it is on the inbound domain.
func (s *Service) LocalPart(addr string) (string, bool) {
	addr = strings.ToLower(strings.TrimSpace(addr))
	at := strings.LastIndex(addr, "@")
	if at <= 0 || addr[at+1:] != strings.ToLower(strings.TrimSpace(s.InboundDomain)) {
		return "", false
	}
	return addr[:at], true
}

// List are the channels of a company.
func (s *Service) List(ctx context.Context, org string) ([]Channel, error) {
	return s.Store.List(ctx, org)
}

// Get is one channel of a company.
func (s *Service) Get(ctx context.Context, org, id string) (Channel, error) {
	return s.Store.Get(ctx, org, id)
}

// Revoke ends a channel (idempotent).
func (s *Service) Revoke(ctx context.Context, org, id string) error {
	return s.Store.Revoke(ctx, org, id, s.now())
}

// Authenticate finds the channel of a token, key or webhook secret. It never says whether the secret existed.
func (s *Service) Authenticate(ctx context.Context, kind, secret string) (Channel, error) {
	secret = strings.TrimSpace(secret)
	if secret == "" || len(secret) > 200 {
		return Channel{}, ErrUnauthorized
	}
	h := Hash(secret)
	c, err := s.Store.BySecret(ctx, h)
	if err != nil || !c.Active() || c.Kind != kind {
		return Channel{}, ErrUnauthorized
	}
	return c, nil
}

// AuthenticateAddress finds the e-mail channel of a department address (its local part).
func (s *Service) AuthenticateAddress(ctx context.Context, local string) (Channel, error) {
	c, err := s.Store.ByAddress(ctx, Hash(strings.ToLower(strings.TrimSpace(local))))
	if err != nil || !c.Active() || c.Kind != KindEmail {
		return Channel{}, ErrUnauthorized
	}
	return c, nil
}

// Touch records the use of a channel.
func (s *Service) Touch(ctx context.Context, c Channel) {
	_ = s.Store.Touch(ctx, c.OrgID, c.ID, s.now())
}

// Allow counts one message today; ErrLimit when the daily limit is reached.
func (s *Service) Allow(ctx context.Context, c Channel) error {
	ok, err := s.Store.Allow(ctx, c.OrgID, c.ID, s.now(), c.DailyLimit)
	if err != nil {
		return err
	}
	if !ok {
		return ErrLimit
	}
	return nil
}

// Person is the stable id of one visitor, sender or session of a channel: a "virtual person" that owns a private thread. It has
// no ':', ' ' or '@' (the chat layer reads those as other things) and never equals a real user id.
func Person(channelID, who string) string {
	sum := sha256.Sum256([]byte(channelID + "|" + strings.ToLower(strings.TrimSpace(who))))
	return "ch-" + strings.TrimPrefix(channelID, "ch_") + "-" + hex.EncodeToString(sum[:8])
}

// ---- widget sessions ----

// Session is what a widget session token says (signed, never trusted without loading the channel again).
type Session struct {
	Org     string `json:"o"`
	Channel string `json:"c"`
	Origin  string `json:"r"`
	Visitor string `json:"v"`
	Expires int64  `json:"e"`
}

// OpenSession starts a widget session for a page of an allowed origin. The key identifies the channel; the origin must be one of its
// allowed origins EXACTLY; nothing else opens one.
func (s *Service) OpenSession(ctx context.Context, key, origin string) (string, Channel, time.Time, error) {
	if len(s.SigningKey) < 32 {
		return "", Channel{}, time.Time{}, ErrUnauthorized
	}
	c, err := s.Authenticate(ctx, KindWidget, key)
	if err != nil {
		return "", Channel{}, time.Time{}, err
	}
	o, err := NormalizeOrigin(origin)
	if err != nil || !slices.Contains(c.AllowedOrigins, o) {
		return "", Channel{}, time.Time{}, ErrOriginNotAllowed
	}
	exp := s.now().Add(SessionTTL)
	tok, err := s.sign(Session{Org: c.OrgID, Channel: c.ID, Origin: o, Visitor: hex.EncodeToString(randBytes(10)), Expires: exp.Unix()})
	return tok, c, exp, err
}

func (s *Service) sign(ss Session) (string, error) {
	body, err := json.Marshal(ss)
	if err != nil {
		return "", err
	}
	p := base64.RawURLEncoding.EncodeToString(body)
	m := hmac.New(sha256.New, s.SigningKey)
	m.Write([]byte("wfai-widget-v1." + p))
	return "wgs_" + p + "." + base64.RawURLEncoding.EncodeToString(m.Sum(nil)), nil
}

// VerifySession checks the signature and the expiry, loads the channel again (so a revoked channel, or one whose origins changed,
// stops at once) and requires the request to come from the origin the session was opened for.
func (s *Service) VerifySession(ctx context.Context, token, origin string) (Session, Channel, error) {
	var zero Session
	rest, ok := strings.CutPrefix(strings.TrimSpace(token), "wgs_")
	if !ok || len(s.SigningKey) < 32 || len(rest) > 1000 {
		return zero, Channel{}, ErrUnauthorized
	}
	p, sig, ok := strings.Cut(rest, ".")
	if !ok {
		return zero, Channel{}, ErrUnauthorized
	}
	want := hmac.New(sha256.New, s.SigningKey)
	want.Write([]byte("wfai-widget-v1." + p))
	got, err := base64.RawURLEncoding.DecodeString(sig)
	if err != nil || subtle.ConstantTimeCompare(got, want.Sum(nil)) != 1 {
		return zero, Channel{}, ErrUnauthorized
	}
	raw, err := base64.RawURLEncoding.DecodeString(p)
	if err != nil {
		return zero, Channel{}, ErrUnauthorized
	}
	var ss Session
	if err := json.Unmarshal(raw, &ss); err != nil || ss.Org == "" || ss.Channel == "" || ss.Visitor == "" {
		return zero, Channel{}, ErrUnauthorized
	}
	if s.now().Unix() >= ss.Expires {
		return zero, Channel{}, ErrUnauthorized
	}
	c, err := s.Store.Get(ctx, ss.Org, ss.Channel)
	if err != nil || !c.Active() || c.Kind != KindWidget || c.OrgID != ss.Org {
		return zero, Channel{}, ErrUnauthorized
	}
	o, err := NormalizeOrigin(origin)
	if err != nil || o != ss.Origin || !slices.Contains(c.AllowedOrigins, o) {
		return zero, Channel{}, ErrOriginNotAllowed
	}
	return ss, c, nil
}

// ---- memory store ----

// MemStore is the in-memory Store (tests and the demo without a database).
type MemStore struct {
	mu    sync.Mutex
	rows  map[string]Channel // org|id
	sec   map[string]string  // secret hash -> org|id
	addr  map[string]string  // address hash -> org|id
	usage map[string]int
}

func NewMemStore() *MemStore {
	return &MemStore{rows: map[string]Channel{}, sec: map[string]string{}, addr: map[string]string{}, usage: map[string]int{}}
}

func (m *MemStore) Insert(_ context.Context, c Channel, secretHash, addressHash string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := c.OrgID + "|" + c.ID
	m.rows[k] = c
	m.sec[secretHash] = k
	if addressHash != "" {
		m.addr[addressHash] = k
	}
	return nil
}

func (m *MemStore) List(_ context.Context, org string) ([]Channel, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Channel{}
	for _, c := range m.rows {
		if c.OrgID == org {
			out = append(out, c)
		}
	}
	slices.SortFunc(out, func(a, b Channel) int {
		return strings.Compare(a.CreatedAt.Format(time.RFC3339Nano)+a.ID, b.CreatedAt.Format(time.RFC3339Nano)+b.ID)
	})
	return out, nil
}

func (m *MemStore) Get(_ context.Context, org, id string) (Channel, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.rows[org+"|"+id]
	if !ok {
		return Channel{}, fmt.Errorf("%w: channel", domain.ErrNotFound)
	}
	return c, nil
}

func (m *MemStore) Revoke(_ context.Context, org, id string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.rows[org+"|"+id]
	if !ok {
		return fmt.Errorf("%w: channel", domain.ErrNotFound)
	}
	if c.RevokedAt == nil {
		c.RevokedAt = &at
		m.rows[org+"|"+id] = c
	}
	return nil
}

func (m *MemStore) BySecret(_ context.Context, hash string) (Channel, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k, ok := m.sec[hash]
	if !ok {
		return Channel{}, ErrUnauthorized
	}
	return m.rows[k], nil
}

func (m *MemStore) ByAddress(_ context.Context, hash string) (Channel, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k, ok := m.addr[hash]
	if !ok {
		return Channel{}, ErrUnauthorized
	}
	return m.rows[k], nil
}

func (m *MemStore) Touch(_ context.Context, org, id string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if c, ok := m.rows[org+"|"+id]; ok {
		c.LastUsedAt = &at
		m.rows[org+"|"+id] = c
	}
	return nil
}

func (m *MemStore) Allow(_ context.Context, org, id string, day time.Time, limit int) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "|" + id + "|" + day.UTC().Format("2006-01-02")
	if m.usage[k] >= limit {
		return false, nil
	}
	m.usage[k]++
	return true, nil
}
