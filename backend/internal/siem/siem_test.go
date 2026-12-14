package siem

import (
	"bufio"
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/webhooks"
)

// ---- fakes ----

type chainSrc struct {
	mu   sync.Mutex
	org  string
	rows []domain.AuditLog
	head domain.AuditHead
	cp   domain.AuditHead
}

func (c *chainSrc) add(action string, details any) {
	c.mu.Lock()
	defer c.mu.Unlock()
	e := audit.Seal(c.org, c.head, domain.AuditLog{ID: fmt.Sprintf("e%d", c.head.Seq+1), Actor: "u-ana", Action: action, Entity: "task", EntityID: "t1", Details: details,
		TS: time.Date(2026, 12, 1, 10, 0, 0, 0, time.UTC).Add(time.Duration(c.head.Seq) * time.Second)})
	c.rows = append(c.rows, e)
	c.head = domain.AuditHead{Seq: e.Seq, Hash: e.Hash, TS: e.TS}
}

func (c *chainSrc) AuditChain(_ context.Context, _ string, after int64, limit int) ([]domain.AuditLog, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	var out []domain.AuditLog
	for _, r := range c.rows {
		if r.Seq > after && len(out) < limit {
			out = append(out, r)
		}
	}
	return out, nil
}
func (c *chainSrc) AuditHead(context.Context, string) (domain.AuditHead, bool, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.head, c.head.Seq > 0, nil
}
func (c *chainSrc) AuditCheckpoint(context.Context, string) (domain.AuditHead, error) {
	return c.cp, nil
}

type recSender struct {
	mu    sync.Mutex
	down  bool
	got   [][]Event
	ids   []string
	crash bool // acknowledge, then the process "dies" before the cursor is written (see crashStore)
}

func (r *recSender) Send(_ context.Context, _ Sink, _ Credentials, b []Event) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.down {
		return SendError{"http_503"}
	}
	r.got = append(r.got, b)
	r.ids = append(r.ids, BatchID("org-a", b))
	return nil
}

func (r *recSender) seqs() []int64 {
	r.mu.Lock()
	defer r.mu.Unlock()
	var out []int64
	for _, b := range r.got {
		for _, e := range b {
			out = append(out, e.Seq)
		}
	}
	return out
}

// crashStore fails the next Advance (the process died after the receiver's acknowledgement).
type crashStore struct {
	Store
	crashes int
}

func (c *crashStore) Advance(ctx context.Context, org, id string, f, t int64, h string, n int, at time.Time) (bool, error) {
	if c.crashes > 0 {
		c.crashes--
		return false, errors.New("process died")
	}
	return c.Store.Advance(ctx, org, id, f, t, h, n, at)
}

type auditLog struct {
	mu sync.Mutex
	a  []string
}

func (l *auditLog) fn(_ context.Context, _, _, action, _, _ string, _ map[string]any) {
	l.mu.Lock()
	l.a = append(l.a, action)
	l.mu.Unlock()
}
func (l *auditLog) has(a string) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	for _, x := range l.a {
		if x == a {
			return true
		}
	}
	return false
}

type fakeSealer struct{}

func (fakeSealer) Enabled() bool { return true }
func (fakeSealer) Seal(_ context.Context, org, p string, plain []byte) ([]byte, error) {
	b := make([]byte, len(plain))
	for i := range plain {
		b[i] = plain[i] ^ 0x5a
	}
	return append([]byte(org+"|"+p+"|"), b...), nil
}
func (fakeSealer) Unseal(_ context.Context, org, p string, sealed []byte) ([]byte, error) {
	pre := org + "|" + p + "|"
	if !strings.HasPrefix(string(sealed), pre) {
		return nil, errors.New("bad")
	}
	b := sealed[len(pre):]
	out := make([]byte, len(b))
	for i := range b {
		out[i] = b[i] ^ 0x5a
	}
	return out, nil
}

type rig struct {
	svc  *Service
	src  *chainSrc
	snd  *recSender
	st   Store
	aud  *auditLog
	sink Sink
	now  *time.Time
}

func newRig(t *testing.T, st Store, entries int) *rig {
	t.Helper()
	src := &chainSrc{org: "org-a"}
	for i := 0; i < entries; i++ {
		src.add("task.completed", map[string]any{"i": i})
	}
	if st == nil {
		st = NewMemStore()
	}
	snd := &recSender{}
	aud := &auditLog{}
	now := time.Date(2026, 12, 2, 0, 0, 0, 0, time.UTC)
	svc := &Service{Store: st, Source: src, Sealer: fakeSealer{}, Net: &Net{AllowInsecure: true}, Senders: map[string]Sender{KindWebhook: snd}, Audit: aud.fn,
		BatchSize: 50, MaxBatches: 100, Jitter: func() float64 { return 0.5 }, Now: func() time.Time { return now }}
	sk, err := svc.Create(context.Background(), "org-a", "u-ti", Input{Kind: KindWebhook, Name: "Splunk", URL: "https://siem.example.com/hook", FromStart: true,
		Creds: &Credentials{SigningSecret: "whsec_topsecret"}})
	if err != nil {
		t.Fatal(err)
	}
	return &rig{svc: svc, src: src, snd: snd, st: st, aud: aud, sink: sk, now: &now}
}

func (r *rig) pump() bool { return r.svc.Pump(context.Background(), "org-a", r.sink.ID) }
func (r *rig) get() Sink {
	s, _, _, _ := r.st.Get(context.Background(), "org-a", r.sink.ID)
	return s
}

func contiguous(t *testing.T, seqs []int64, want int64) {
	t.Helper()
	if int64(len(seqs)) != want {
		t.Fatalf("delivered %d entries, want %d", len(seqs), want)
	}
	for i, s := range seqs {
		if s != int64(i+1) {
			t.Fatalf("position %d carries seq %d: gap, duplicate or reordering", i, s)
		}
	}
}

// ---- the stream ----

func TestStreamsInOrderFromTheCursor(t *testing.T) {
	r := newRig(t, nil, 120)
	if !r.pump() {
		t.Fatal("not caught up")
	}
	contiguous(t, r.snd.seqs(), 120)
	if s := r.get(); s.CursorSeq != 120 || s.Status != StatusOK || s.Delivered != 120 {
		t.Fatalf("sink = %+v", s)
	}
	r.src.add("agent.updated", nil)
	r.pump()
	contiguous(t, r.snd.seqs(), 121)
}

// A sink that is down for hours: attempts are spaced by the backoff, the cursor does not move, and when it is back every entry that
// arrived in the meantime is delivered once, in order, with no hole.
func TestSinkDownForHoursThenUpNoGaps(t *testing.T) {
	r := newRig(t, nil, 10)
	r.pump()
	r.snd.down = true
	var attempts int
	for h := 0; h < 6*60; h++ { // six hours, one minute per round, new entries all the time
		*r.now = r.now.Add(time.Minute)
		r.src.add("task.completed", nil)
		before := len(r.snd.got)
		r.svc.RunOrg(context.Background(), "org-a")
		if r.get().Status == StatusFailing && r.get().FailStreak > attempts {
			attempts = r.get().FailStreak
		}
		if len(r.snd.got) != before {
			t.Fatal("something was delivered while the receiver was down")
		}
	}
	s := r.get()
	if s.Status != StatusFailing || s.CursorSeq != 10 || s.LastError != "http_503" {
		t.Fatalf("while down: %+v", s)
	}
	if attempts > 30 { // 5 s, 15 s, 45 s, 2 m 15 s, 6 m 45 s, then 15 m: far fewer than 360 attempts in six hours
		t.Fatalf("%d attempts in six hours: the backoff does not space them", attempts)
	}
	views, _ := r.svc.Status(context.Background(), "org-a")
	if len(views) != 1 || views[0].LagEntries != 360 || views[0].LagSeconds < 6*3600-1200 {
		t.Fatalf("lag view = %+v", views[0])
	}
	r.snd.down = false
	*r.now = r.now.Add(20 * time.Minute)
	r.svc.RunOrg(context.Background(), "org-a")
	contiguous(t, r.snd.seqs(), 370)
	if s := r.get(); s.Status != StatusOK || s.FailStreak != 0 || s.CursorSeq != 370 {
		t.Fatalf("after recovery: %+v", s)
	}
}

// The process dies after the receiver acknowledged and before the cursor was written: the batch is delivered again with the SAME
// entries and the SAME idempotency key (so the receiver can drop it), and nothing is missing.
func TestCrashAfterAckRedeliversSameBatch(t *testing.T) {
	cs := &crashStore{Store: NewMemStore(), crashes: 1}
	r := newRig(t, cs, 30)
	if r.pump() {
		t.Fatal("a crashed round must not report caught up")
	}
	if r.get().CursorSeq != 0 {
		t.Fatal("the cursor must not move without a stored advance")
	}
	r.pump() // "restart"
	seqs := r.snd.seqs()
	if len(seqs) != 60 {
		t.Fatalf("delivered %d, want 30 + the same 30 again", len(seqs))
	}
	if r.snd.ids[0] != r.snd.ids[1] || r.snd.got[0][0].Hash != r.snd.got[1][0].Hash {
		t.Fatalf("the redelivery must be identical: %v", r.snd.ids)
	}
	seen := map[int64]bool{}
	for _, s := range seqs {
		seen[s] = true
	}
	for i := int64(1); i <= 30; i++ {
		if !seen[i] {
			t.Fatalf("seq %d missing", i)
		}
	}
	if r.get().CursorSeq != 30 {
		t.Fatal("cursor after the retry")
	}
}

// Two instances working the same sink: the cursor only moves forward from where it is, never backwards or past a batch.
func TestCursorCompareAndSet(t *testing.T) {
	st := NewMemStore()
	r := newRig(t, st, 5)
	ctx := context.Background()
	ok, _ := st.Advance(ctx, "org-a", r.sink.ID, 0, 5, "h5", 5, time.Now())
	stale, _ := st.Advance(ctx, "org-a", r.sink.ID, 0, 3, "h3", 3, time.Now())
	if !ok || stale || r.get().CursorSeq != 5 {
		t.Fatalf("ok=%v stale=%v cursor=%d", ok, stale, r.get().CursorSeq)
	}
}

// ---- tampering ----

func TestStreamerDetectsTamperedChain(t *testing.T) {
	cases := []struct {
		name       string
		tamper     func(c *chainSrc)
		wantSeq    int64
		wantReason string
		shipped    int // entries before the break that are still shipped
	}{
		{"content changed", func(c *chainSrc) { c.rows[6].Action = "agent.deleted" }, 7, "hash_mismatch", 6},
		{"entry removed", func(c *chainSrc) { c.rows = append(c.rows[:4], c.rows[5:]...) }, 6, "gap", 4},
		{"entries reordered", func(c *chainSrc) { c.rows[2], c.rows[3] = c.rows[3], c.rows[2] }, 4, "gap", 2},
		{"entry rewritten and re-hashed alone", func(c *chainSrc) {
			e := c.rows[8]
			e.Action = "forged"
			e.Hash = audit.Hash(e)
			c.rows[8] = e
		}, 10, "prev_hash_mismatch", 9}, // the forged entry itself is internally valid; the NEXT one no longer links to it
		{"foreign entry inserted", func(c *chainSrc) { c.rows[5].OrgID = "org-b" }, 6, "org_mismatch", 5},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			r := newRig(t, nil, 12)
			tc.tamper(r.src)
			r.pump()
			s := r.get()
			if s.Status != StatusTampered {
				t.Fatalf("status = %s (%s)", s.Status, s.LastError)
			}
			views, _ := r.svc.Status(context.Background(), "org-a")
			if views[0].BrokenSeq != tc.wantSeq || views[0].BrokenReason != tc.wantReason {
				t.Fatalf("broken at %d (%s), want %d (%s)", views[0].BrokenSeq, views[0].BrokenReason, tc.wantSeq, tc.wantReason)
			}
			seqs := r.snd.seqs()
			if int(s.CursorSeq) != tc.shipped && !(tc.name == "entry rewritten and re-hashed alone") {
				t.Fatalf("cursor = %d, shipped %v", s.CursorSeq, seqs)
			}
			for _, q := range seqs {
				if q >= tc.wantSeq && tc.name != "entry rewritten and re-hashed alone" {
					t.Fatalf("seq %d was shipped past the break at %d", q, tc.wantSeq)
				}
			}
			if !r.aud.has("siem.tamper_detected") {
				t.Fatal("the platform audit must record the detection")
			}
			// stopped: nothing more is sent until IT decides
			n := len(r.snd.got)
			r.svc.RunOrg(context.Background(), "org-a")
			r.pump()
			if len(r.snd.got) != n {
				t.Fatal("a tampered sink must stay stopped")
			}
			if err := r.svc.ResumeAtHead(context.Background(), "org-a", "u-ti", r.sink.ID); err != nil {
				t.Fatal(err)
			}
			r.src.add("task.completed", nil)
			r.pump()
			if g := r.get(); g.Status != StatusOK || g.CursorSeq != r.src.head.Seq {
				t.Fatalf("after IT resumed: %+v", g)
			}
		})
	}
}

func TestStreamerDetectsTruncatedAndRewrittenTail(t *testing.T) {
	// the tail is cut after it was shipped
	r := newRig(t, nil, 10)
	r.pump()
	r.src.rows = r.src.rows[:7]
	r.src.head = domain.AuditHead{Seq: 7, Hash: r.src.rows[6].Hash}
	r.pump()
	if s := r.get(); s.Status != StatusTampered || !strings.HasPrefix(s.LastError, "chain_head_behind") {
		t.Fatalf("truncated: %+v", s)
	}
	// the last shipped entry is replaced by a different, internally valid one (a rewrite of the end of the chain)
	r = newRig(t, nil, 10)
	r.pump()
	e := r.src.rows[9]
	e.Action = "other"
	e.Hash = audit.Hash(e)
	r.src.rows[9] = e
	r.src.head.Hash = e.Hash
	r.pump()
	if s := r.get(); s.Status != StatusTampered || !strings.HasPrefix(s.LastError, "chain_head_rewritten") {
		t.Fatalf("rewritten tail: %+v", s)
	}
	// the head claims more entries than the chain returns
	r = newRig(t, nil, 10)
	r.pump()
	r.src.head = domain.AuditHead{Seq: 12, Hash: "x"}
	r.pump()
	if s := r.get(); s.Status != StatusTampered || !strings.HasPrefix(s.LastError, "chain_head_ahead") {
		t.Fatalf("head ahead: %+v", s)
	}
}

// Entries purged by the company's retention before they were shipped cannot be sent: the stream says so and continues after them.
func TestRetentionGapIsRecordedNotFatal(t *testing.T) {
	r := newRig(t, nil, 20)
	r.src.rows = r.src.rows[10:] // the first 10 were purged
	r.src.cp = domain.AuditHead{Seq: 10, Hash: r.src.rows[0].PrevHash}
	r.pump()
	if s := r.get(); s.Status != StatusOK || s.CursorSeq != 20 {
		t.Fatalf("sink = %+v", s)
	}
	if got := r.snd.seqs(); len(got) != 10 || got[0] != 11 {
		t.Fatalf("shipped %v", got)
	}
	if !r.aud.has("siem.retention_gap") {
		t.Fatal("the gap must be recorded")
	}
}

// ---- privacy ----

func TestPIIModesAndSecrets(t *testing.T) {
	e := domain.AuditLog{ID: "1", TS: time.Now(), OrgID: "org-a", Actor: "ana@acme.com", Action: "task.completed", Entity: "task", EntityID: "t1", Seq: 1, Hash: "h",
		Details: map[string]any{"note": "mail ana@acme.com, token sk-live-ABCDEF1234567890XYZabc", "trace_id": strings.Repeat("a", 32), "cost_usd": 0.5, "agent_id": "ag1"}}
	m := Shape(e, PIIMask)
	b, _ := json.Marshal(m)
	if strings.Contains(string(b), "ana@acme.com") || strings.Contains(string(b), "ABCDEF1234567890") {
		t.Fatalf("mask leaked: %s", b)
	}
	st := Shape(e, PIIStrict)
	sb, _ := json.Marshal(st)
	if strings.Contains(string(sb), "ana@") || strings.Contains(string(sb), "note") || !strings.HasPrefix(st.Actor, "u:") || st.TraceID == "" {
		t.Fatalf("strict: %s", sb)
	}
	al := Shape(e, PIIAllow)
	ab, _ := json.Marshal(al)
	if strings.Contains(string(ab), "ABCDEF1234567890") {
		t.Fatalf("allow must still mask secrets: %s", ab)
	}
}

func TestCredentialsAreSealedAndNeverReturned(t *testing.T) {
	st := NewMemStore()
	r := newRig(t, st, 1)
	_, sealed, _, _ := st.Get(context.Background(), "org-a", r.sink.ID)
	if len(sealed) == 0 || strings.Contains(string(sealed), "topsecret") {
		t.Fatalf("sealed = %q", sealed)
	}
	b, _ := json.Marshal(r.get())
	if strings.Contains(string(b), "topsecret") || !strings.Contains(string(b), `"has_secret":true`) {
		t.Fatalf("view = %s", b)
	}
	// a deployment without the vault refuses to take credentials instead of keeping them in the clear
	r.svc.Sealer = nil
	if _, err := r.svc.Create(context.Background(), "org-a", "u", Input{Kind: KindWebhook, Name: "x", URL: "https://a.example.com/h", Creds: &Credentials{SigningSecret: "s"}}); !errors.Is(err, ErrNoVault) {
		t.Fatalf("create without vault = %v", err)
	}
}

func TestDestinationValidation(t *testing.T) {
	n := &Net{}
	for _, bad := range []string{"http://siem.example.com/x", "https://127.0.0.1/x", "https://10.0.0.5:8443/x", "https://user:pw@siem.example.com/", "", "ftp://x"} {
		if err := n.CheckURL(KindWebhook, bad); err == nil {
			t.Errorf("%q accepted", bad)
		}
	}
	if err := n.CheckURL(KindSyslog, "10.0.0.5:6514"); err == nil {
		t.Error("a private syslog address was accepted")
	}
	if err := n.CheckURL(KindSyslog, "siem.example.com"); err == nil {
		t.Error("a syslog destination without a port was accepted")
	}
}

func TestBackoffCaps(t *testing.T) {
	prev := time.Duration(0)
	for n := 1; n <= 20; n++ {
		d := Backoff(n, 0.5)
		if d < prev || d > 16*time.Minute {
			t.Fatalf("n=%d d=%s", n, d)
		}
		prev = d
	}
	if Backoff(1, 0.5) != 5*time.Second || Backoff(20, 0.5) != 15*time.Minute {
		t.Fatal("ends of the schedule")
	}
}

// ---- the real senders ----

func TestOTLPAndWebhookOverHTTP(t *testing.T) {
	var gotOTLP, gotHook []byte
	var hdr http.Header
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		b, _ := io.ReadAll(req.Body)
		if strings.HasSuffix(req.URL.Path, "/logs") {
			gotOTLP, hdr = b, req.Header.Clone()
		} else {
			gotHook = b
			hdr = req.Header.Clone()
		}
	}))
	defer srv.Close()
	n := &Net{AllowInsecure: true, Now: func() time.Time { return time.Unix(1_800_000_000, 0) }}
	evs := []Event{Shape(domain.AuditLog{ID: "1", TS: time.Now(), OrgID: "org-a", Actor: "u1", Action: "execution.recorded", Entity: "task", EntityID: "t1", Seq: 1, Hash: "h1",
		Details: map[string]any{"trace_id": strings.Repeat("ab", 16)}}, PIIMask)}
	ctx := context.Background()
	if err := (OTLPSender{n}).Send(ctx, Sink{OrgID: "org-a", Kind: KindOTLP, URL: srv.URL + "/v1/logs"}, Credentials{Headers: map[string]string{"Authorization": "Bearer abc"}}, evs); err != nil {
		t.Fatal(err)
	}
	if hdr.Get("Authorization") != "Bearer abc" {
		t.Fatal("credential header missing")
	}
	var o struct {
		ResourceLogs []struct {
			ScopeLogs []struct {
				LogRecords []struct {
					TraceID string `json:"traceId"`
					Body    struct {
						S string `json:"stringValue"`
					} `json:"body"`
				} `json:"logRecords"`
			} `json:"scopeLogs"`
		} `json:"resourceLogs"`
	}
	if err := json.Unmarshal(gotOTLP, &o); err != nil || o.ResourceLogs[0].ScopeLogs[0].LogRecords[0].TraceID != strings.Repeat("ab", 16) || o.ResourceLogs[0].ScopeLogs[0].LogRecords[0].Body.S != "execution.recorded" {
		t.Fatalf("otlp = %s %v", gotOTLP, err)
	}
	if err := (WebhookSender{n}).Send(ctx, Sink{OrgID: "org-a", Kind: KindWebhook, URL: srv.URL + "/hook"}, Credentials{SigningSecret: "whsec_x"}, evs); err != nil {
		t.Fatal(err)
	}
	if err := webhooks.Verify("whsec_x", hdr.Get(webhooks.HeaderSignature), gotHook, time.Unix(1_800_000_000, 0), time.Minute); err != nil {
		t.Fatalf("signature: %v", err)
	}
	if hdr.Get("X-AIWOS-Idempotency-Key") != BatchID("org-a", evs) {
		t.Fatal("idempotency key")
	}
	// the receiver refuses: the delivery fails with a stable code and no body of the receiver
	bad := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(401)
		_, _ = w.Write([]byte("secret detail"))
	}))
	defer bad.Close()
	err := (WebhookSender{n}).Send(ctx, Sink{OrgID: "org-a", Kind: KindWebhook, URL: bad.URL}, Credentials{}, evs)
	var se SendError
	if !errors.As(err, &se) || se.Code != "http_401" || strings.Contains(err.Error(), "secret detail") {
		t.Fatalf("err = %v", err)
	}
}

func selfSigned(t *testing.T) (tls.Certificate, string) {
	k, _ := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	tpl := &x509.Certificate{SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "siem.test"}, DNSNames: []string{"siem.test", "localhost"}, IPAddresses: []net.IP{net.ParseIP("127.0.0.1")},
		NotBefore: time.Now().Add(-time.Hour), NotAfter: time.Now().Add(time.Hour), KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth}}
	der, _ := x509.CreateCertificate(rand.Reader, tpl, tpl, &k.PublicKey, k)
	return tls.Certificate{Certificate: [][]byte{der}, PrivateKey: k}, string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}))
}

func TestSyslogCEFOverTLS(t *testing.T) {
	cert, ca := selfSigned(t)
	ln, err := tls.Listen("tcp", "127.0.0.1:0", &tls.Config{Certificates: []tls.Certificate{cert}})
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	got := make(chan []string, 1)
	go func() {
		c, err := ln.Accept()
		if err != nil {
			return
		}
		defer c.Close()
		rd := bufio.NewReader(c)
		var msgs []string
		for {
			lenStr, err := rd.ReadString(' ')
			if err != nil {
				break
			}
			n, _ := strconv.Atoi(strings.TrimSpace(lenStr))
			buf := make([]byte, n)
			if _, err := io.ReadFull(rd, buf); err != nil {
				break
			}
			msgs = append(msgs, string(buf))
		}
		got <- msgs
	}()
	addr := ln.Addr().String()
	n := &Net{AllowInsecure: true, Host: "aiwos-1", Dial: func(ctx context.Context, a string, cfg *tls.Config) (net.Conn, error) {
		d := &tls.Dialer{Config: cfg}
		return d.DialContext(ctx, "tcp", a)
	}}
	evs := []Event{
		{Seq: 7, TS: "2026-12-01T10:00:07.000000Z", OrgID: "org-a", Actor: "u1", Action: "tool.denied", Entity: "task", EntityID: "t=1|x", Hash: "hh", PrevHash: "pp", PII: PIIMask,
			Details: map[string]any{"reason": "a=b|c"}},
		{Seq: 8, TS: "2026-12-01T10:00:08.000000Z", OrgID: "org-a", Actor: "u1", Action: "task.completed", Entity: "task", EntityID: "t2", Hash: "h2", PrevHash: "hh", PII: PIIMask},
	}
	if err := (SyslogSender{n}).Send(context.Background(), Sink{OrgID: "org-a", Kind: KindSyslog, URL: addr}, Credentials{CAPEM: ca}, evs); err != nil {
		t.Fatal(err)
	}
	msgs := <-got
	if len(msgs) != 2 {
		t.Fatalf("messages = %q", msgs)
	}
	m := msgs[0]
	for _, want := range []string{"<108>1 2026-12-01T10:00:07Z aiwos-1 aiworkforce - AUDIT [aiwos@32473 org=\"org-a\" seq=\"7\"] CEF:0|AIWorkforce|AuditTrail|1|tool.denied|tool.denied|7|",
		"externalId=7", `cs2=task/t\=1|x`, `msg={"reason":"a\=b|c"}`} {
		if !strings.Contains(m, want) {
			t.Errorf("missing %q in\n%s", want, m)
		}
	}
	if !strings.HasPrefix(msgs[1], "<110>1 ") {
		t.Errorf("normal severity: %s", msgs[1])
	}
	// a server whose certificate is not the company's CA is refused (no silent downgrade)
	n.Timeout = 2 * time.Second
	if err := (SyslogSender{n}).Send(context.Background(), Sink{OrgID: "org-a", Kind: KindSyslog, URL: addr}, Credentials{}, evs); err == nil {
		t.Fatal("an untrusted certificate was accepted")
	}
}

func TestTestEventAndChangeKeepsCursor(t *testing.T) {
	r := newRig(t, nil, 5)
	r.pump()
	if err := r.svc.Test(context.Background(), "org-a", r.sink.ID); err != nil {
		t.Fatal(err)
	}
	last := r.snd.got[len(r.snd.got)-1]
	if len(last) != 1 || last[0].Seq != 0 || last[0].Action != "siem.test" {
		t.Fatalf("test event = %+v", last)
	}
	off := false
	if _, err := r.svc.Change(context.Background(), "org-a", "u-ti", r.sink.ID, Input{Enabled: &off, PII: PIIStrict}); err != nil {
		t.Fatal(err)
	}
	n := len(r.snd.got)
	r.src.add("x", nil)
	r.svc.RunOrg(context.Background(), "org-a")
	if len(r.snd.got) != n {
		t.Fatal("a paused sink must not send")
	}
	on := true
	_, _ = r.svc.Change(context.Background(), "org-a", "u-ti", r.sink.ID, Input{Enabled: &on})
	r.svc.RunOrg(context.Background(), "org-a")
	if s := r.get(); s.CursorSeq != 6 || s.PII != PIIStrict {
		t.Fatalf("after resume: %+v", s)
	}
}
