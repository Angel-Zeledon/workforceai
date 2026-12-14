package siem

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"math/rand"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"

	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/domain"
)

const sealPurpose = "siem-sink"

func mustJSON(v any) []byte { b, _ := json.Marshal(v); return b }

// Source is the read side of the audit chain (application.AuditStore, memory or Postgres).
type Source interface {
	AuditChain(ctx context.Context, orgID string, after int64, limit int) ([]domain.AuditLog, error)
	AuditHead(ctx context.Context, orgID string) (domain.AuditHead, bool, error)
	AuditCheckpoint(ctx context.Context, orgID string) (domain.AuditHead, error)
}

// Sealer keeps the credentials of the sinks under the organization's key (internal/vault.Vault).
type Sealer interface {
	Enabled() bool
	Seal(ctx context.Context, org, purpose string, plain []byte) ([]byte, error)
	Unseal(ctx context.Context, org, purpose string, sealed []byte) ([]byte, error)
}

// OrgLister lists the organizations.
type OrgLister interface {
	ListOrgIDs(ctx context.Context) ([]string, error)
}

// Service owns the sinks and runs the streamers.
type Service struct {
	Store   Store
	Source  Source
	Sealer  Sealer
	Net     *Net
	Senders map[string]Sender // by kind; nil: the three standard ones over Net
	// Lock is an optional distributed lock (application.Locker): one instance at a time works a sink. Without it the cursor's
	// compare-and-set still keeps the cursor right; the only cost of a race is a batch delivered twice.
	Lock func(ctx context.Context, key string, ttl time.Duration) (unlock func(), ok bool, err error)
	// Audit records what happens to the sinks (created, changed, tampered chain...). Metadata only.
	Audit      func(ctx context.Context, org, actor, action, entity, id string, details map[string]any)
	Now        func() time.Time
	Jitter     func() float64
	BatchSize  int // entries per delivery (default 200)
	MaxBatches int // deliveries per sink per round (default 25)
	Log        *slog.Logger

	busy sync.Map
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) log() *slog.Logger {
	if s.Log != nil {
		return s.Log
	}
	return slog.Default()
}

func (s *Service) batch() int {
	if s.BatchSize > 0 {
		return s.BatchSize
	}
	return 200
}

func (s *Service) maxBatches() int {
	if s.MaxBatches > 0 {
		return s.MaxBatches
	}
	return 25
}

func (s *Service) sender(kind string) Sender {
	if x, ok := s.Senders[kind]; ok {
		return x
	}
	n := s.Net
	if n == nil {
		n = &Net{}
	}
	switch kind {
	case KindOTLP:
		return OTLPSender{n}
	case KindSyslog:
		return SyslogSender{n}
	case KindWebhook:
		return WebhookSender{n}
	}
	return nil
}

func (s *Service) audit(ctx context.Context, org, actor, action, entity, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, actor, action, entity, id, d)
	}
}

// Backoff is the wait after n consecutive failures: 5 s, 15 s, 45 s ... never more than 15 minutes (a stream that waits a day
// after a short outage would leave the security team blind), spread by up to +-10%.
func Backoff(n int, jitter float64) time.Duration {
	d := 5 * time.Second
	for i := 1; i < n && d < 15*time.Minute; i++ {
		d *= 3
	}
	if d > 15*time.Minute {
		d = 15 * time.Minute
	}
	return time.Duration(float64(d) * (0.9 + 0.2*jitter))
}

func (s *Service) jitter() float64 {
	if s.Jitter != nil {
		return s.Jitter()
	}
	return rand.Float64()
}

// ---- configuration ----

// Input is what IT sends to create or change a sink.
type Input struct {
	Kind, Name, URL, PII string
	Enabled              *bool
	Creds                *Credentials
	FromStart            bool // a new sink also receives the history (default: from now on)
}

func (s *Service) net() *Net {
	if s.Net == nil {
		s.Net = &Net{}
	}
	return s.Net
}

func (s *Service) validate(kind, name, url, pii string) error {
	if !contains(Kinds, kind) || strings.TrimSpace(name) == "" || len(name) > 80 {
		return ErrInvalid
	}
	if pii != "" && pii != PIIMask && pii != PIIStrict && pii != PIIAllow {
		return ErrInvalid
	}
	return s.net().CheckURL(kind, url)
}

func contains(l []string, v string) bool {
	for _, x := range l {
		if x == v {
			return true
		}
	}
	return false
}

func (s *Service) seal(ctx context.Context, org string, c *Credentials) ([]byte, error) {
	if c == nil {
		return nil, nil
	}
	if s.Sealer == nil || !s.Sealer.Enabled() {
		return nil, ErrNoVault
	}
	return s.Sealer.Seal(ctx, org, sealPurpose, mustJSON(c))
}

// Create adds a sink. Its cursor starts at the head of the chain, or at the beginning with FromStart.
func (s *Service) Create(ctx context.Context, org, actor string, in Input) (Sink, error) {
	pii := in.PII
	if pii == "" {
		pii = PIIMask
	}
	if err := s.validate(in.Kind, in.Name, in.URL, pii); err != nil {
		return Sink{}, err
	}
	sealed, err := s.seal(ctx, org, in.Creds)
	if err != nil {
		return Sink{}, err
	}
	sk := Sink{ID: uuid.NewString(), OrgID: org, Kind: in.Kind, Name: strings.TrimSpace(in.Name), URL: strings.TrimSpace(in.URL), PII: pii,
		Enabled: in.Enabled == nil || *in.Enabled, HasSecret: sealed != nil, CreatedBy: actor, CreatedAt: s.now(), Status: StatusNew}
	if !in.FromStart {
		head, ok, err := s.Source.AuditHead(ctx, org)
		if err != nil {
			return Sink{}, err
		}
		if ok {
			sk.CursorSeq, sk.CursorHash = head.Seq, head.Hash
		}
	}
	if err := s.Store.Put(ctx, sk, sealed); err != nil {
		return Sink{}, err
	}
	s.audit(ctx, org, actor, "siem.sink_created", "audit_sink", sk.ID, map[string]any{"kind": sk.Kind, "pii": sk.PII, "from_start": in.FromStart})
	return sk, nil
}

// Change edits a sink (the cursor is not touched: it keeps its place).
func (s *Service) Change(ctx context.Context, org, actor, id string, in Input) (Sink, error) {
	cur, _, ok, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return Sink{}, err
	}
	if !ok {
		return Sink{}, ErrNotFound
	}
	if in.Name != "" {
		cur.Name = in.Name
	}
	if in.URL != "" {
		cur.URL = in.URL
	}
	if in.PII != "" {
		cur.PII = in.PII
	}
	if in.Enabled != nil {
		cur.Enabled = *in.Enabled
	}
	if err := s.validate(cur.Kind, cur.Name, cur.URL, cur.PII); err != nil {
		return Sink{}, err
	}
	sealed, err := s.seal(ctx, org, in.Creds)
	if err != nil {
		return Sink{}, err
	}
	if err := s.Store.Update(ctx, cur, sealed); err != nil {
		return Sink{}, err
	}
	s.audit(ctx, org, actor, "siem.sink_changed", "audit_sink", id, map[string]any{"enabled": cur.Enabled, "pii": cur.PII, "credentials_replaced": sealed != nil})
	out, _, _, _ := s.Store.Get(ctx, org, id)
	return out, nil
}

// Remove deletes a sink and its cursor.
func (s *Service) Remove(ctx context.Context, org, actor, id string) error {
	if _, _, ok, err := s.Store.Get(ctx, org, id); err != nil || !ok {
		if err == nil {
			err = ErrNotFound
		}
		return err
	}
	if err := s.Store.Delete(ctx, org, id); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "siem.sink_removed", "audit_sink", id, nil)
	return nil
}

// ResumeAtHead is what IT does after investigating a tampered chain (or after a long outage it chooses not to replay): the cursor
// jumps to the current head of the chain and the stream restarts. The jump is audited with how many entries it skips.
func (s *Service) ResumeAtHead(ctx context.Context, org, actor, id string) error {
	sk, _, ok, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return err
	}
	if !ok {
		return ErrNotFound
	}
	head, have, err := s.Source.AuditHead(ctx, org)
	if err != nil {
		return err
	}
	if !have {
		head = domain.AuditHead{}
	}
	if err := s.Store.SetCursor(ctx, org, id, head.Seq, head.Hash); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "siem.cursor_reset", "audit_sink", id, map[string]any{"from_seq": sk.CursorSeq, "to_seq": head.Seq, "was": sk.Status})
	return nil
}

// ---- the view of IT ----

// View is a sink with how far behind it is.
type View struct {
	Sink
	HeadSeq    int64 `json:"head_seq"`
	LagEntries int64 `json:"lag_entries"`
	// LagSeconds is the age of the oldest entry the receiver has not acknowledged (0: up to date).
	LagSeconds int64 `json:"lag_seconds"`
	// BrokenSeq and BrokenReason are set when the sink is tampered ("gap", "prev_hash_mismatch", "hash_mismatch", "head_behind",
	// "head_rewritten", "head_ahead", "org_mismatch").
	BrokenSeq    int64  `json:"broken_seq,omitempty"`
	BrokenReason string `json:"broken_reason,omitempty"`
}

// Status lists the sinks of an organization with their lag.
func (s *Service) Status(ctx context.Context, org string) ([]View, error) {
	sinks, err := s.Store.List(ctx, org)
	if err != nil {
		return nil, err
	}
	head, _, err := s.Source.AuditHead(ctx, org)
	if err != nil {
		return nil, err
	}
	out := make([]View, 0, len(sinks))
	for _, sk := range sinks {
		v := View{Sink: sk, HeadSeq: head.Seq}
		if lag := head.Seq - sk.CursorSeq; lag > 0 {
			v.LagEntries = lag
			if first, err := s.Source.AuditChain(ctx, org, sk.CursorSeq, 1); err == nil && len(first) == 1 {
				v.LagSeconds = max(0, int64(s.now().Sub(first[0].TS).Seconds()))
			}
		}
		if sk.Status == StatusTampered {
			if r, seq, ok := parseBroken(sk.LastError); ok {
				v.BrokenReason, v.BrokenSeq = r, seq
			}
		}
		out = append(out, v)
	}
	return out, nil
}

func parseBroken(code string) (string, int64, bool) {
	rest, ok := strings.CutPrefix(code, "chain_")
	if !ok {
		return "", 0, false
	}
	r, n, _ := strings.Cut(rest, "@")
	var seq int64
	_, _ = fmt.Sscan(n, &seq)
	return r, seq, true
}

// Test sends one synthetic entry (seq 0, not part of the chain) so IT can see that the receiver accepts what the platform sends.
func (s *Service) Test(ctx context.Context, org, id string) error {
	sk, creds, err := s.load(ctx, org, id)
	if err != nil {
		return err
	}
	snd := s.sender(sk.Kind)
	ev := Shape(domain.AuditLog{ID: "test", TS: s.now(), OrgID: org, Actor: "system", Action: "siem.test", Entity: "audit_sink", EntityID: id}, sk.PII)
	return snd.Send(ctx, sk, creds, []Event{ev})
}

func (s *Service) load(ctx context.Context, org, id string) (Sink, Credentials, error) {
	sk, sealed, ok, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return sk, Credentials{}, err
	}
	if !ok {
		return sk, Credentials{}, ErrNotFound
	}
	var c Credentials
	if len(sealed) > 0 {
		if s.Sealer == nil {
			return sk, c, SendError{"secret_unavailable"}
		}
		raw, err := s.Sealer.Unseal(ctx, org, sealPurpose, sealed)
		if err != nil || json.Unmarshal(raw, &c) != nil {
			return sk, c, SendError{"secret_unavailable"}
		}
	}
	return sk, c, nil
}

// ---- the streamer ----

// Run works every sink of every organization until ctx ends. A first sweep and then every 2 minutes it looks for the organizations
// that have sinks; every 5 seconds it pumps the sinks that are due.
func (s *Service) Run(ctx context.Context, orgs OrgLister) {
	hot := map[string]bool{}
	refresh := func() {
		ids, err := orgs.ListOrgIDs(ctx)
		if err != nil {
			return
		}
		next := map[string]bool{}
		for _, id := range ids {
			if sinks, err := s.Store.List(ctx, id); err == nil && len(sinks) > 0 {
				next[id] = true
			}
		}
		hot = next
	}
	refresh()
	tick, sweep := time.NewTicker(5*time.Second), time.NewTicker(2*time.Minute)
	defer tick.Stop()
	defer sweep.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-sweep.C:
			refresh()
		case <-tick.C:
			for org := range hot {
				s.RunOrg(ctx, org)
			}
		}
	}
}

// RunOrg pumps the due sinks of one organization (one round).
func (s *Service) RunOrg(ctx context.Context, org string) {
	sinks, err := s.Store.List(ctx, org)
	if err != nil {
		return
	}
	for _, sk := range sinks {
		if !sk.Enabled || sk.Status == StatusTampered || s.now().Before(sk.NextAttempt) {
			continue
		}
		s.Pump(ctx, org, sk.ID)
	}
}

// Pump runs one sink for up to MaxBatches deliveries. It reports whether the sink is up to date when it returns.
func (s *Service) Pump(ctx context.Context, org, id string) (caughtUp bool) {
	key := org + "/" + id
	if _, loaded := s.busy.LoadOrStore(key, true); loaded {
		return false
	}
	defer s.busy.Delete(key)
	if s.Lock != nil {
		unlock, ok, err := s.Lock(ctx, "siem:"+key, 2*time.Minute)
		if err != nil || !ok {
			return false
		}
		defer unlock()
	}
	sk, creds, err := s.load(ctx, org, id)
	if err != nil {
		if sk.ID != "" {
			s.fail(ctx, sk, "secret_unavailable")
		}
		return false
	}
	snd := s.sender(sk.Kind)
	if snd == nil || sk.Status == StatusTampered {
		return false
	}
	// Entries purged by the retention of the company before they were shipped cannot be sent any more: say so, and continue after them.
	if cp, err := s.Source.AuditCheckpoint(ctx, org); err == nil && cp.Seq > sk.CursorSeq {
		s.audit(ctx, org, "system", "siem.retention_gap", "audit_sink", id, map[string]any{"from_seq": sk.CursorSeq, "to_seq": cp.Seq})
		if err := s.Store.SetCursor(ctx, org, id, cp.Seq, cp.Hash); err != nil {
			return false
		}
		sk.CursorSeq, sk.CursorHash = cp.Seq, cp.Hash
	}
	for i := 0; i < s.maxBatches(); i++ {
		page, err := s.Source.AuditChain(ctx, org, sk.CursorSeq, s.batch())
		if err != nil {
			s.fail(ctx, sk, "read_error")
			return false
		}
		if len(page) == 0 {
			if code, seq := s.checkHead(ctx, org, sk); code != "" {
				s.tampered(ctx, sk, code, seq)
				return false
			}
			if sk.Status == StatusNew || sk.Status == StatusFailing {
				_ = s.Store.SetState(ctx, org, id, StatusOK, "", 0, time.Time{})
			}
			return true
		}
		valid, code, seq := verifyPage(org, sk, page)
		if len(valid) > 0 {
			evs := make([]Event, len(valid))
			for j, e := range valid {
				evs[j] = Shape(e, sk.PII)
			}
			if err := snd.Send(ctx, sk, creds, evs); err != nil {
				c := "network_error"
				if se, ok := err.(SendError); ok {
					c = se.Code
				}
				s.fail(ctx, sk, c)
				return false
			}
			last := valid[len(valid)-1]
			moved, err := s.Store.Advance(ctx, org, id, sk.CursorSeq, last.Seq, last.Hash, len(valid), s.now())
			if err != nil || !moved {
				return false // another instance moved this sink: its state is the truth, the next round starts from it
			}
			sk.CursorSeq, sk.CursorHash, sk.Status, sk.FailStreak = last.Seq, last.Hash, StatusOK, 0
		}
		if code != "" {
			s.tampered(ctx, sk, code, seq)
			return false
		}
	}
	return false
}

// verifyPage returns the longest valid prefix of page (links, sequence, own hash) and, when something is wrong after it, the reason
// and the seq it was found at.
func verifyPage(org string, sk Sink, page []domain.AuditLog) (valid []domain.AuditLog, code string, seq int64) {
	prevSeq, prevHash := sk.CursorSeq, sk.CursorHash
	for _, e := range page {
		reason := ""
		switch {
		case e.OrgID != "" && e.OrgID != org:
			reason = "org_mismatch"
		case e.Seq != prevSeq+1:
			reason = "gap"
		case e.PrevHash != prevHash:
			reason = "prev_hash_mismatch"
		default:
			chk := e
			chk.OrgID = org
			if audit.Hash(chk) != e.Hash {
				reason = "hash_mismatch"
			}
		}
		if reason != "" {
			return valid, "chain_" + reason, e.Seq
		}
		e.OrgID = org
		valid = append(valid, e)
		prevSeq, prevHash = e.Seq, e.Hash
	}
	return valid, "", 0
}

// checkHead compares the cursor with the recorded head when there is nothing more to read.
func (s *Service) checkHead(ctx context.Context, org string, sk Sink) (string, int64) {
	head, ok, err := s.Source.AuditHead(ctx, org)
	if err != nil {
		return "", 0
	}
	switch {
	case !ok && sk.CursorSeq > 0:
		return "chain_head_behind", sk.CursorSeq
	case !ok:
		return "", 0
	case head.Seq < sk.CursorSeq:
		return "chain_head_behind", head.Seq + 1 // entries that were already shipped are not in the chain any more
	case head.Seq == sk.CursorSeq && head.Hash != sk.CursorHash:
		return "chain_head_rewritten", head.Seq
	case head.Seq > sk.CursorSeq:
		return "chain_head_ahead", sk.CursorSeq + 1 // the head says there is more, but the chain returned nothing
	}
	return "", 0
}

func (s *Service) fail(ctx context.Context, sk Sink, code string) {
	n := sk.FailStreak + 1
	next := s.now().Add(Backoff(n, s.jitter()))
	_ = s.Store.SetState(ctx, sk.OrgID, sk.ID, StatusFailing, code, n, next)
	if n == 1 || n%10 == 0 { // the audit trail notes that the stream broke, not every retry
		s.audit(ctx, sk.OrgID, "system", "siem.delivery_failing", "audit_sink", sk.ID, map[string]any{"code": code, "streak": n, "cursor_seq": sk.CursorSeq})
	}
}

func (s *Service) tampered(ctx context.Context, sk Sink, code string, seq int64) {
	full := fmt.Sprintf("%s@%d", code, seq)
	_ = s.Store.SetState(ctx, sk.OrgID, sk.ID, StatusTampered, full, 0, time.Time{})
	s.audit(ctx, sk.OrgID, "system", "siem.tamper_detected", "audit_sink", sk.ID, map[string]any{"reason": strings.TrimPrefix(code, "chain_"), "seq": seq, "cursor_seq": sk.CursorSeq})
	s.log().Error("audit chain broken: the stream of a sink was stopped", "org", sk.OrgID, "sink", sk.ID, "reason", code, "seq", seq)
}
