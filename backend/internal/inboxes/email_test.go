package inboxes_test

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"mime/multipart"
	"net/url"
	"os"
	"strconv"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/inboxes"
)

// fakeSealer is a reversible stand-in of the vault.
type fakeSealer struct{}

func (fakeSealer) Enabled() bool { return true }
func (fakeSealer) Seal(_ context.Context, org, purpose string, plain []byte) ([]byte, error) {
	return []byte(org + "|" + purpose + "|" + string(plain)), nil
}
func (fakeSealer) Unseal(_ context.Context, org, purpose string, sealed []byte) ([]byte, error) {
	p := org + "|" + purpose + "|"
	if !strings.HasPrefix(string(sealed), p) {
		return nil, errors.New("wrong key")
	}
	return sealed[len(p):], nil
}

const mgKey = "key-0123456789abcdef"

func fixture(t *testing.T, name string) []byte {
	t.Helper()
	b, err := os.ReadFile("testdata/" + name)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func (te *trigEnv) emailInbox(t *testing.T, email *inboxes.EmailInput, allowed ...string) inboxes.Created {
	t.Helper()
	te.svc.SetSealer(fakeSealer{})
	return te.create(t, inboxes.Input{Name: "Correo", Mode: inboxes.ModeEmail, Allowed: allowed, Trigger: trigger(0), Email: email})
}

func (te *trigEnv) pushEmail(t *testing.T, c inboxes.Created, ct string, body []byte) (inboxes.Result, error) {
	t.Helper()
	org, ibx, err := te.svc.Authenticate(context.Background(), c.ID, c.Token)
	if err != nil {
		t.Fatalf("authenticate: %v", err)
	}
	return te.svc.PushEmail(context.Background(), org, ibx, inboxes.EmailPush{ContentType: ct, Body: bytes.NewReader(body)})
}

func (te *trigEnv) read(t *testing.T, path string) string {
	t.Helper()
	ctx := application.WithOrg(context.Background(), "o1")
	f, err := te.drive.FileByPath(ctx, path)
	if err != nil {
		t.Fatalf("file %s: %v", path, err)
	}
	rc, _, err := te.drive.Open(ctx, f, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer rc.Close()
	b, _ := io.ReadAll(rc)
	return string(b)
}

// mailgunForm builds the urlencoded body of a Mailgun route with a signature made with key at ts.
func mailgunForm(t *testing.T, key string, ts time.Time, token string, mutate func(url.Values)) []byte {
	t.Helper()
	m := fixtureMap(t, "mailgun.json")
	v := url.Values{}
	for k, val := range m {
		v.Set(k, val)
	}
	stamp := strconv.FormatInt(ts.Unix(), 10)
	mac := hmac.New(sha256.New, []byte(key))
	mac.Write([]byte(stamp + token))
	v.Set("timestamp", stamp)
	v.Set("token", token)
	v.Set("signature", hex.EncodeToString(mac.Sum(nil)))
	if mutate != nil {
		mutate(v)
	}
	return []byte(v.Encode())
}

func fixtureMap(t *testing.T, name string) map[string]string {
	t.Helper()
	m := map[string]string{}
	if err := json.Unmarshal(fixture(t, name), &m); err != nil {
		t.Fatal(err)
	}
	return m
}

func sendgridBody(t *testing.T, files map[string]string, mutate func(map[string]string)) (string, []byte) {
	t.Helper()
	f := fixtureMap(t, "sendgrid_fields.json")
	if mutate != nil {
		mutate(f)
	}
	var b bytes.Buffer
	w := multipart.NewWriter(&b)
	for k, v := range f {
		_ = w.WriteField(k, v)
	}
	for name, content := range files {
		fw, _ := w.CreateFormFile("attachment1", name)
		_, _ = fw.Write([]byte(content))
	}
	_ = w.Close()
	return w.FormDataContentType(), b.Bytes()
}

const formCT = "application/x-www-form-urlencoded"

func TestEmailPostmarkHTMLStrippedAttachmentsAndTaintedTrigger(t *testing.T) {
	te := newTrigEnv(t)
	c := te.emailInbox(t, nil) // provider auto
	if c.Mode != inboxes.ModeEmail || !strings.HasSuffix(c.EmailPath, "/email") {
		t.Fatalf("view: %+v", c.View)
	}
	res, err := te.pushEmail(t, c, "application/json", fixture(t, "postmark.json"))
	if err != nil {
		t.Fatal(err)
	}
	if len(res.Files) != 2 || res.RequestID == "" || te.reqs.n() != 1 {
		t.Fatalf("files=%d req=%q n=%d", len(res.Files), res.RequestID, te.reqs.n())
	}
	md := te.read(t, res.Files[0].Path)
	for _, want := range []string{"Pedido urgente 4411", "ana@acme.com", "Hola equipo", "50 unidades", "factura.pdf", "update.exe (not stored"} {
		if !strings.Contains(md, want) {
			t.Fatalf("message misses %q:\n%s", want, md)
		}
	}
	for _, bad := range []string{"<script", "alert(1)", "<p>", "hidden text", "color:red"} {
		if strings.Contains(md, bad) {
			t.Fatalf("HTML must be stripped, found %q:\n%s", bad, md)
		}
	}
	if !strings.HasSuffix(res.Files[1].Name, "factura.pdf") {
		t.Fatalf("attachment name: %s", res.Files[1].Name)
	}
	// The request goes through SubmitTriggered, the adapter that marks it tainted (cmd/server/inbox_triggers.go), so an
	// external send it asks for is held for human approval. The text carries the path, never the email content.
	r := te.reqs.got[0]
	if !strings.Contains(r.Text, res.Files[0].Path) || strings.Contains(r.Text, "50 unidades") {
		t.Fatalf("request text: %q", r.Text)
	}
	// Message-ID makes a provider redelivery harmless.
	again, err := te.pushEmail(t, c, "application/json", fixture(t, "postmark.json"))
	if err != nil || !again.Replayed || te.reqs.n() != 1 {
		t.Fatalf("redelivery: %+v %v reqs=%d", again, err, te.reqs.n())
	}
}

func TestEmailMailgunSignature(t *testing.T) {
	te := newTrigEnv(t)
	key := mgKey
	c := te.emailInbox(t, &inboxes.EmailInput{Provider: "mailgun", SigningKey: &key})
	if !c.Email.HasSigningKey {
		t.Fatal("has_signing_key")
	}
	now := te.clock()

	if _, err := te.pushEmail(t, c, formCT, mailgunForm(t, key, now, "tok-1", nil)); err != nil {
		t.Fatalf("good signature: %v", err)
	}
	if te.reqs.n() != 1 {
		t.Fatal("a signed email starts the work")
	}
	cases := map[string][]byte{
		"wrong key":    mailgunForm(t, "key-someone-else-123", now, "tok-2", nil),
		"stale":        mailgunForm(t, key, now.Add(-time.Hour), "tok-3", nil),
		"future":       mailgunForm(t, key, now.Add(time.Hour), "tok-4", nil),
		"replayed":     mailgunForm(t, key, now, "tok-1", func(v url.Values) { v.Set("Message-Id", "<other@x>") }),
		"no signature": mailgunForm(t, key, now, "tok-5", func(v url.Values) { v.Del("signature") }),
		"tampered":     mailgunForm(t, key, now, "tok-6", func(v url.Values) { v.Set("timestamp", strconv.FormatInt(now.Unix()+1, 10)) }),
	}
	for name, body := range cases {
		if _, err := te.pushEmail(t, c, formCT, body); !errors.Is(err, inboxes.ErrBadSignature) {
			t.Errorf("%s: want ErrBadSignature, got %v", name, err)
		}
	}
	if te.reqs.n() != 1 {
		t.Fatal("refused mail must not start work")
	}
	// JSON is not a Mailgun route when a signing key is set and no signature comes along.
	if _, err := te.pushEmail(t, c, "application/json", fixture(t, "mailgun.json")); !errors.Is(err, inboxes.ErrBadSignature) {
		t.Fatalf("unsigned json: %v", err)
	}
	// A provider-pinned inbox refuses another provider's payload.
	if _, err := te.pushEmail(t, c, "application/json", fixture(t, "postmark.json")); err == nil {
		t.Fatal("a Postmark payload must not pass for a mailgun inbox")
	}
}

func TestEmailSigningKeyNeedsMailgunAndEncryption(t *testing.T) {
	te := newTrigEnv(t)
	key := mgKey
	te.svc.SetSealer(fakeSealer{})
	if _, err := te.svc.Create(te.ctx, "u_admin", inboxes.Input{Name: "x", Mode: inboxes.ModeEmail, Email: &inboxes.EmailInput{Provider: "postmark", SigningKey: &key}}); err == nil {
		t.Fatal("signing key only for mailgun")
	}
	te.svc.SetSealer(nil)
	if _, err := te.svc.Create(te.ctx, "u_admin", inboxes.Input{Name: "y", Mode: inboxes.ModeEmail, Email: &inboxes.EmailInput{Provider: "mailgun", SigningKey: &key}}); err == nil {
		t.Fatal("no encryption, no stored key")
	}
	if _, err := te.svc.Create(te.ctx, "u_admin", inboxes.Input{Name: "z", Email: &inboxes.EmailInput{Provider: "mailgun"}}); err == nil {
		t.Fatal("email settings on a data inbox")
	}
}

func TestEmailMailgunPlainAndSecretsRedacted(t *testing.T) {
	te := newTrigEnv(t)
	c := te.emailInbox(t, nil)
	res, err := te.pushEmail(t, c, "application/json", fixture(t, "mailgun.json"))
	if err != nil {
		t.Fatal(err)
	}
	md := te.read(t, res.Files[0].Path)
	if !strings.Contains(md, "invoice 77") || strings.Contains(md, "hunter2hunter2") || strings.Contains(md, "sk-abcdefghijklmnopqrstuvwxyz123456") {
		t.Fatalf("secrets must be redacted:\n%s", md)
	}
}

func TestEmailSendGridMultipartInjectionMarked(t *testing.T) {
	te := newTrigEnv(t)
	c := te.emailInbox(t, nil)
	ct, body := sendgridBody(t, map[string]string{"contrato.pdf": "%PDF-1.4 x", "notes.txt": "hello"}, nil)
	res, err := te.pushEmail(t, c, ct, body)
	if err != nil {
		t.Fatal(err)
	}
	if len(res.Files) != 3 || res.RequestID == "" {
		t.Fatalf("files=%d req=%q", len(res.Files), res.RequestID)
	}
	md := te.read(t, res.Files[0].Path)
	if !strings.Contains(md, "tries to give instructions to an AI assistant") || !strings.Contains(md, "Message-ID: <sg-1@initech.io>") {
		t.Fatalf("injection must be marked:\n%s", md)
	}
	if got := te.actions("inbox.push_received"); len(got) != 1 || got[0].d["injection_suspected"] != true || got[0].d["provider"] != "sendgrid" {
		t.Fatalf("audit: %+v", got)
	}
}

func TestEmailSenderAllowlist(t *testing.T) {
	te := newTrigEnv(t)
	c := te.emailInbox(t, &inboxes.EmailInput{SenderAllow: []string{"globex.com", "Carla@Initech.io", "carla@initech.io"}})
	if got := c.Email.SenderAllow; len(got) != 2 || got[0] != "@globex.com" || got[1] != "carla@initech.io" {
		t.Fatalf("normalized allowlist: %v", got)
	}
	// allowed by domain
	if _, err := te.pushEmail(t, c, "application/json", fixture(t, "mailgun.json")); err != nil || te.reqs.n() != 1 {
		t.Fatalf("domain allowed: %v n=%d", err, te.reqs.n())
	}
	// not allowed: stored, no work, audited
	res, err := te.pushEmail(t, c, "application/json", fixture(t, "postmark.json"))
	if err != nil {
		t.Fatal(err)
	}
	if te.reqs.n() != 1 || res.RequestID != "" {
		t.Fatalf("a sender outside the allowlist must start no work (n=%d)", te.reqs.n())
	}
	if len(res.Files) != 1 || !strings.Contains(te.read(t, res.Files[0].Path), "NOT in this inbox's allowlist") {
		t.Fatalf("the message is stored, without attachments: %+v", res.Files)
	}
	sk := te.actions("inbox.trigger_skipped")
	if len(sk) != 1 || sk[0].d["reason"] != "sender_not_allowed" {
		t.Fatalf("audit: %+v", sk)
	}
	// exact address allowed
	ct, body := sendgridBody(t, nil, nil)
	if _, err := te.pushEmail(t, c, ct, body); err != nil || te.reqs.n() != 2 {
		t.Fatalf("exact address: %v n=%d", err, te.reqs.n())
	}
	// the provider's own SPF failure verdict never passes an allowlist
	ct, body = sendgridBody(t, nil, func(f map[string]string) { f["SPF"] = "fail"; f["headers"] = "Message-ID: <sg-2@initech.io>" })
	if _, err := te.pushEmail(t, c, ct, body); err != nil || te.reqs.n() != 2 {
		t.Fatalf("spoofed sender: %v n=%d", err, te.reqs.n())
	}
}

func TestEmailAttachmentLimitsAndTypes(t *testing.T) {
	te := newTrigEnv(t)
	te.svc.SetSealer(fakeSealer{})
	// only documents (kind files) and a tiny budget
	c := te.create(t, inboxes.Input{Name: "Pequeno", Mode: inboxes.ModeEmail, Allowed: []string{"files"}, MaxBytes: 4096, Trigger: trigger(0)})
	ct, body := sendgridBody(t, map[string]string{
		"big.pdf":   "%PDF" + strings.Repeat("x", 3000),
		"data.csv":  "a,b\n1,2",
		"run.exe":   "MZ",
		"page.html": "<b>x</b>",
		"ok.txt":    "fine",
	}, nil)
	res, err := te.pushEmail(t, c, ct, body)
	if err != nil {
		t.Fatal(err)
	}
	md := te.read(t, res.Files[0].Path)
	for _, want := range []string{"big.pdf (not stored: over the size limit", "data.csv (not stored: this inbox does not accept csv", "run.exe (not stored: executable", "page.html (not stored: executable", "ok.txt (stored"} {
		if !strings.Contains(md, want) {
			t.Fatalf("missing %q:\n%s", want, md)
		}
	}
	if len(res.Files) != 2 {
		t.Fatalf("only the message and ok.txt are stored: %+v", res.Files)
	}
	// a body over the inbox limit is refused
	big := bytes.Repeat([]byte("a"), 3*4096+inboxes.MultipartOverhead)
	if _, err := te.pushEmail(t, c, "application/json", big); !errors.Is(err, inboxes.ErrTooLarge) {
		t.Fatalf("too large: %v", err)
	}
}

func TestEmailRefusedOnDataInboxAndGates(t *testing.T) {
	te := newTrigEnv(t)
	d := te.create(t, inboxes.Input{Name: "Datos"})
	if _, err := te.pushEmail(t, d, "application/json", fixture(t, "postmark.json")); !errors.Is(err, inboxes.ErrNotEmailInbox) {
		t.Fatalf("data inbox: %v", err)
	}
	c := te.emailInbox(t, nil)
	te.gate = inboxes.ErrKillSwitch
	if _, err := te.pushEmail(t, c, "application/json", fixture(t, "postmark.json")); !errors.Is(err, inboxes.ErrKillSwitch) {
		t.Fatalf("kill switch: %v", err)
	}
	te.gate = nil
	if _, err := te.pushEmail(t, c, "application/json", []byte(`{"foo":1}`)); !errors.Is(err, inboxes.ErrBadPayload) {
		t.Fatalf("unknown shape: %v", err)
	}
	if _, err := te.pushEmail(t, c, "text/plain", []byte("x")); !errors.Is(err, inboxes.ErrUnsupportedType) {
		t.Fatalf("content type: %v", err)
	}
}
