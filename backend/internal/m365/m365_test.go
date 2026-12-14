package m365

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"encoding/xml"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// ---- a fake Microsoft: signing keys, token endpoint, Bot Connector ----

type fakeMS struct {
	t      *testing.T
	key    *rsa.PrivateKey
	srv    *httptest.Server
	mu     sync.Mutex
	sent   []map[string]any // activities posted by the bot, in order
	puts   []map[string]any
	roster map[string]Roster // user id -> roster entry
}

func newFakeMS(t *testing.T) *fakeMS {
	k, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	f := &fakeMS{t: t, key: k, roster: map[string]Roster{}}
	mux := http.NewServeMux()
	mux.HandleFunc("/keys", func(w http.ResponseWriter, r *http.Request) {
		n := base64.RawURLEncoding.EncodeToString(k.N.Bytes())
		e := base64.RawURLEncoding.EncodeToString(big(k.E))
		fmt.Fprintf(w, `{"keys":[{"kty":"RSA","use":"sig","kid":"k1","alg":"RS256","n":%q,"e":%q}]}`, n, e)
	})
	mux.HandleFunc("/token", func(w http.ResponseWriter, r *http.Request) {
		_ = r.ParseForm()
		if r.Form.Get("client_id") != "bot-app" || r.Form.Get("client_secret") != "s3cret" {
			w.WriteHeader(401)
			return
		}
		fmt.Fprint(w, `{"access_token":"bot-token","expires_in":3600}`)
	})
	mux.HandleFunc("/v3/conversations/", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer bot-token" {
			w.WriteHeader(401)
			return
		}
		f.mu.Lock()
		defer f.mu.Unlock()
		switch {
		case r.Method == http.MethodGet && strings.Contains(r.URL.Path, "/members/"):
			id := r.URL.Path[strings.LastIndex(r.URL.Path, "/")+1:]
			ro, ok := f.roster[id]
			if !ok {
				w.WriteHeader(404)
				return
			}
			_ = json.NewEncoder(w).Encode(map[string]any{"id": ro.ID, "name": ro.Name, "email": ro.Email, "userPrincipalName": ro.UPN, "objectId": ro.AADObjectID})
		case r.Method == http.MethodPost || r.Method == http.MethodPut:
			var a map[string]any
			_ = json.NewDecoder(r.Body).Decode(&a)
			if r.Method == http.MethodPut {
				f.puts = append(f.puts, a)
			} else {
				f.sent = append(f.sent, a)
			}
			fmt.Fprintf(w, `{"id":"sent-%d"}`, len(f.sent))
		}
	})
	f.srv = httptest.NewServer(mux)
	t.Cleanup(f.srv.Close)
	return f
}

func big(e int) []byte { return []byte{byte(e >> 16), byte(e >> 8), byte(e)} }

func (f *fakeMS) sign(claims map[string]any) string {
	return f.signWith(f.key, "RS256", "k1", claims)
}

func (f *fakeMS) signWith(k *rsa.PrivateKey, alg, kid string, claims map[string]any) string {
	h, _ := json.Marshal(map[string]any{"alg": alg, "kid": kid, "typ": "JWT"})
	p, _ := json.Marshal(claims)
	in := base64.RawURLEncoding.EncodeToString(h) + "." + base64.RawURLEncoding.EncodeToString(p)
	d := sha256.Sum256([]byte(in))
	sig, _ := rsa.SignPKCS1v15(rand.Reader, k, crypto.SHA256, d[:])
	return in + "." + base64.RawURLEncoding.EncodeToString(sig)
}

func (f *fakeMS) botToken(mod func(map[string]any)) string {
	c := map[string]any{"iss": BotIssuer, "aud": "bot-app", "serviceurl": f.srv.URL, "exp": time.Now().Add(time.Hour).Unix(), "nbf": time.Now().Add(-time.Minute).Unix()}
	if mod != nil {
		mod(c)
	}
	return "Bearer " + f.sign(c)
}

func (f *fakeMS) addinToken(tid, oid, email string, mod func(map[string]any)) string {
	c := map[string]any{"iss": "https://login.microsoftonline.com/" + tid + "/v2.0", "aud": "addin-app", "tid": tid, "oid": oid,
		"preferred_username": email, "name": "Ana", "scp": "access_as_user", "ver": "2.0", "exp": time.Now().Add(time.Hour).Unix()}
	if mod != nil {
		mod(c)
	}
	return "Bearer " + f.sign(c)
}

func (f *fakeMS) sentCount() int { f.mu.Lock(); defer f.mu.Unlock(); return len(f.sent) }

func (f *fakeMS) lastSent() map[string]any {
	f.mu.Lock()
	defer f.mu.Unlock()
	if len(f.sent) == 0 {
		return nil
	}
	return f.sent[len(f.sent)-1]
}

// text of a sent activity: the message text and the text of every card block.
func activityText(a map[string]any) string {
	b, _ := json.Marshal(a)
	return string(b)
}

// ---- fakes of the app ----

type fakeDir struct {
	mu      sync.Mutex
	members map[string]Member // by user id
	byEmail map[string]string
}

func (d *fakeDir) Member(_ context.Context, org, id string) (Member, error) {
	d.mu.Lock()
	defer d.mu.Unlock()
	m, ok := d.members[org+"/"+id]
	if !ok {
		return Member{}, ErrNotFound
	}
	return m, nil
}

func (d *fakeDir) MemberByVerifiedEmail(ctx context.Context, org, email string) (Member, error) {
	d.mu.Lock()
	id, ok := d.byEmail[org+"/"+email]
	d.mu.Unlock()
	if !ok {
		return Member{}, ErrNotFound
	}
	return d.Member(ctx, org, id)
}

type fakeAssistant struct {
	mu    sync.Mutex
	calls []string
	ans   Answer
}

func (a *fakeAssistant) Ask(_ context.Context, org string, who Member, text, host string, offices []string, key string, _ time.Duration) (Answer, error) {
	a.mu.Lock()
	a.calls = append(a.calls, org+"|"+who.UserID+"|"+host+"|"+text)
	a.mu.Unlock()
	return a.ans, nil
}
func (a *fakeAssistant) Poll(context.Context, string, Member, string, string) (Answer, error) {
	return Answer{}, nil
}

type fakeApprovals struct {
	mu       sync.Mutex
	items    map[string]domain.Approval
	decided  []string
	decideFn func(ap domain.Approval, verb string, by Member) (domain.Approval, error)
	policy   application.ApproverPolicy
}

func (f *fakeApprovals) Get(_ context.Context, org, id string) (domain.Approval, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	ap, ok := f.items[org+"/"+id]
	if !ok {
		return domain.Approval{}, domain.ErrNotFound
	}
	return ap, nil
}
func (f *fakeApprovals) Pending(context.Context, string) ([]domain.Approval, error) { return nil, nil }
func (f *fakeApprovals) Policy() application.ApproverPolicy                         { return f.policy }
func (f *fakeApprovals) Decide(_ context.Context, org, id, verb, note string, by Member) (domain.Approval, error) {
	f.mu.Lock()
	ap := f.items[org+"/"+id]
	f.decided = append(f.decided, by.UserID+":"+verb+":"+note)
	f.mu.Unlock()
	return f.decideFn(ap, verb, by)
}
func (f *fakeApprovals) count() int { f.mu.Lock(); defer f.mu.Unlock(); return len(f.decided) }

type env struct {
	ms    *fakeMS
	svc   *Service
	dir   *fakeDir
	ast   *fakeAssistant
	ap    *fakeApprovals
	st    *MemStore
	audit []domain.AuditLog
	amu   sync.Mutex
}

const (
	tenantA = "11111111-1111-1111-1111-111111111111"
	tenantB = "22222222-2222-2222-2222-222222222222"
)

func newEnv(t *testing.T) *env {
	ms := newFakeMS(t)
	e := &env{ms: ms, st: NewMemStore(), ast: &fakeAssistant{ans: Answer{Status: "answered", Agent: "ag1", AgentName: "Lucía de Finanzas", Text: "Hecho: 3 facturas.", RequestID: "req-9", Sources: []string{"facturas.xlsx"}}}}
	e.dir = &fakeDir{members: map[string]Member{
		"orgA/u1": {UserID: "u1", Email: "ana@corp.com", Name: "Ana", Role: "admin"},
		"orgA/u2": {UserID: "u2", Email: "beto@corp.com", Name: "Beto", Role: "member"},
		"orgB/u9": {UserID: "u9", Email: "zoe@other.com", Name: "Zoe", Role: "owner"},
	}, byEmail: map[string]string{"orgA/ana@corp.com": "u1", "orgA/beto@corp.com": "u2", "orgB/zoe@other.com": "u9"}}
	e.ap = &fakeApprovals{items: map[string]domain.Approval{}}
	ctx := context.Background()
	_ = e.st.Put(ctx, Record{OrgID: "orgA", TenantID: tenantA, Enabled: true, Locale: "es", HighRiskInApp: true})
	_ = e.st.Put(ctx, Record{OrgID: "orgB", TenantID: tenantB, Enabled: true, Locale: "en", HighRiskInApp: true})
	_ = e.st.Verify(ctx, "orgA", tenantA, "admin-a")
	_ = e.st.Verify(ctx, "orgB", tenantB, "admin-b")
	ms.roster["29:ana"] = Roster{ID: "29:ana", Name: "Ana", Email: "ana@corp.com", AADObjectID: "oid-ana"}
	ms.roster["29:beto"] = Roster{ID: "29:beto", Name: "Beto", UPN: "beto@corp.com", AADObjectID: "oid-beto"}
	ms.roster["29:eve"] = Roster{ID: "29:eve", Name: "Eve", Email: "eve@corp.com", AADObjectID: "oid-eve"}
	e.svc = &Service{Store: e.st, Directory: e.dir, Assistant: e.ast, Approvals: e.ap, CardKey: []byte("card-key-0123456789"), AppURL: "https://app.example",
		Verifier:  &Verifier{Keys: &Keys{}, BotAppID: "bot-app", AddinAudiences: []string{"addin-app", "api://app.example/addin-app"}, BotKeysURL: ms.srv.URL + "/keys", EntraKeysURL: ms.srv.URL + "/keys"},
		Connector: &Connector{AppID: "bot-app", AppSecret: "s3cret", TokenURL: ms.srv.URL + "/token", AnyServiceHost: true},
		Go:        func(f func()) { f() },
		AgentName: func(_ context.Context, _, id string) string { return "Lucía de Finanzas" },
		Audit: func(_ context.Context, org string, a domain.AuditLog) {
			e.amu.Lock()
			e.audit = append(e.audit, a)
			e.amu.Unlock()
		},
	}
	return e
}

func (e *env) outcomes() []string {
	e.amu.Lock()
	defer e.amu.Unlock()
	var out []string
	for _, a := range e.audit {
		if a.Action == "channel.teams.decision" {
			out = append(out, fmt.Sprint(a.Details.(map[string]any)["outcome"]))
		}
	}
	return out
}

type act map[string]any

func (e *env) activity(tenant, aad, from, id, text string, value map[string]any, mod func(map[string]any)) []byte {
	a := map[string]any{"type": "message", "id": id, "serviceUrl": e.ms.srv.URL, "text": text,
		"from":         map[string]any{"id": from, "name": "x", "aadObjectId": aad},
		"recipient":    map[string]any{"id": "28:bot"},
		"conversation": map[string]any{"id": "a:conv1", "conversationType": "personal", "tenantId": tenant},
		"channelData":  map[string]any{"tenant": map[string]any{"id": tenant}}}
	if value != nil {
		a["value"] = value
		a["replyToId"] = "card-1"
	}
	if mod != nil {
		mod(a)
	}
	b, _ := json.Marshal(a)
	return b
}

func (e *env) post(auth string, body []byte) int {
	return e.svc.HandleActivity(context.Background(), auth, body)
}

// ---- tokens ----

func TestBotTokenChecks(t *testing.T) {
	e := newEnv(t)
	v, ctx := e.svc.Verifier, context.Background()
	if err := v.BotToken(ctx, e.ms.botToken(nil), e.ms.srv.URL+"/"); err != nil {
		t.Fatalf("a good token (service URL with a trailing slash): %v", err)
	}
	other, _ := rsa.GenerateKey(rand.Reader, 2048)
	cases := map[string]string{
		"wrong audience (a token for another bot)": e.ms.botToken(func(c map[string]any) { c["aud"] = "other-bot" }),
		"wrong issuer": e.ms.botToken(func(c map[string]any) { c["iss"] = "https://evil.example" }),
		"another service URL (replay with a new URL)": e.ms.botToken(func(c map[string]any) { c["serviceurl"] = "https://smba.trafficmanager.net/emea/" }),
		"expired":       e.ms.botToken(func(c map[string]any) { c["exp"] = time.Now().Add(-time.Hour).Unix() }),
		"not yet valid": e.ms.botToken(func(c map[string]any) { c["nbf"] = time.Now().Add(time.Hour).Unix() }),
		"signed by a key that is not Microsoft's": "Bearer " + e.ms.signWith(other, "RS256", "k1", map[string]any{"iss": BotIssuer, "aud": "bot-app", "serviceurl": e.ms.srv.URL, "exp": time.Now().Add(time.Hour).Unix()}),
		"unknown key id":                      "Bearer " + e.ms.signWith(e.ms.key, "RS256", "nope", map[string]any{"iss": BotIssuer, "aud": "bot-app", "serviceurl": e.ms.srv.URL, "exp": time.Now().Add(time.Hour).Unix()}),
		"no token":                            "",
		"alg none":                            "Bearer " + b64.EncodeToString([]byte(`{"alg":"none","kid":"k1"}`)) + "." + b64.EncodeToString([]byte(fmt.Sprintf(`{"iss":%q,"aud":"bot-app","serviceurl":%q,"exp":%d}`, BotIssuer, e.ms.srv.URL, time.Now().Add(time.Hour).Unix()))) + ".",
		"HS256 with the public key as secret": "Bearer " + b64.EncodeToString([]byte(`{"alg":"HS256","kid":"k1"}`)) + "." + b64.EncodeToString([]byte(`{"iss":"`+BotIssuer+`","aud":"bot-app","serviceurl":"`+e.ms.srv.URL+`","exp":9999999999}`)) + ".c2ln",
	}
	for name, tok := range cases {
		if err := v.BotToken(ctx, tok, e.ms.srv.URL); err == nil {
			t.Errorf("%s was accepted", name)
		}
	}
	tampered := e.ms.botToken(nil)
	tampered = tampered[:len(tampered)-6] + "AAAAAA"
	if v.BotToken(ctx, tampered, e.ms.srv.URL) == nil {
		t.Error("a tampered signature was accepted")
	}
}

func TestAddinTokenChecks(t *testing.T) {
	e := newEnv(t)
	v, ctx := e.svc.Verifier, context.Background()
	c, err := v.AddinToken(ctx, e.ms.addinToken(tenantA, "OID-Ana", "Ana@Corp.com", nil))
	if err != nil || c.TenantID != tenantA || c.OID != "oid-ana" || c.Email != "ana@corp.com" {
		t.Fatalf("a good token: %+v %v", c, err)
	}
	if _, err := v.AddinToken(ctx, e.ms.addinToken(tenantA, "o", "a@b.c", func(m map[string]any) { m["aud"] = "api://app.example/addin-app" })); err != nil {
		t.Errorf("the api:// audience must be accepted: %v", err)
	}
	bad := map[string]string{
		"another application's token":       e.ms.addinToken(tenantA, "o", "a@b.c", func(m map[string]any) { m["aud"] = "someone-else" }),
		"issuer of another tenant than tid": e.ms.addinToken(tenantA, "o", "a@b.c", func(m map[string]any) { m["iss"] = "https://login.microsoftonline.com/" + tenantB + "/v2.0" }),
		"v1 issuer":                         e.ms.addinToken(tenantA, "o", "a@b.c", func(m map[string]any) { m["iss"] = "https://sts.windows.net/" + tenantA + "/" }),
		"no delegated scope":                e.ms.addinToken(tenantA, "o", "a@b.c", func(m map[string]any) { m["scp"] = "User.Read" }),
		"app-only token (roles, no scp)":    e.ms.addinToken(tenantA, "o", "a@b.c", func(m map[string]any) { delete(m, "scp"); m["roles"] = []string{"x"} }),
		"no object id":                      e.ms.addinToken(tenantA, "", "a@b.c", nil),
		"expired":                           e.ms.addinToken(tenantA, "o", "a@b.c", func(m map[string]any) { m["exp"] = time.Now().Add(-time.Hour).Unix() }),
		"a Bot Framework token":             e.ms.botToken(nil),
	}
	for name, tok := range bad {
		if _, err := v.AddinToken(ctx, tok); err == nil {
			t.Errorf("%s was accepted", name)
		}
	}
}

// ---- Teams ----

func TestTeamsAnswersAsThePersonAndSaysWhoAnswered(t *testing.T) {
	e := newEnv(t)
	st := e.post(e.ms.botToken(nil), e.activity(tenantA, "oid-ana", "29:ana", "a1", "<at>Workforce</at> cuántas facturas hay", nil, nil))
	if st != 200 {
		t.Fatalf("status %d", st)
	}
	if len(e.ast.calls) != 1 || e.ast.calls[0] != "orgA|u1|teams|cuántas facturas hay" {
		t.Fatalf("the assistant must be asked as the mapped person of the bound org, with the mention removed: %v", e.ast.calls)
	}
	out := activityText(e.ms.lastSent())
	for _, want := range []string{"Respondió Lucía de Finanzas", "Hecho: 3 facturas.", "facturas.xlsx", "Ver traza", "https://app.example/trazas?request=req-9"} {
		if !strings.Contains(out, want) {
			t.Errorf("the answer card lacks %q: %s", want, out)
		}
	}
	// the link is remembered: the roster is not asked again, and a removed person is refused at once
	if u, ok, _ := e.st.GetLink(context.Background(), "orgA", tenantA, "oid-ana"); !ok || u != "u1" {
		t.Fatalf("link not stored: %v %v", u, ok)
	}
	e.dir.mu.Lock()
	delete(e.dir.members, "orgA/u1")
	e.dir.mu.Unlock()
	n := len(e.ast.calls)
	e.post(e.ms.botToken(nil), e.activity(tenantA, "oid-ana", "29:ana", "a2", "otra", nil, nil))
	if len(e.ast.calls) != n || !strings.Contains(activityText(e.ms.lastSent()), "ya no puede usar") {
		t.Fatalf("a removed person must stop at once: %v / %s", e.ast.calls, activityText(e.ms.lastSent()))
	}
}

func TestTeamsUserOfAnotherTenantAndUnknownUsers(t *testing.T) {
	e := newEnv(t)
	// a tenant nobody bound: a plain message, nothing asked, nothing of any company shown
	e.post(e.ms.botToken(nil), e.activity("99999999-9999-9999-9999-999999999999", "oid-x", "29:ana", "b1", "hola", nil, nil))
	if len(e.ast.calls) != 0 || !strings.Contains(activityText(e.ms.lastSent()), "no está conectada") {
		t.Fatalf("unbound tenant: %v / %s", e.ast.calls, activityText(e.ms.lastSent()))
	}
	// tenant B's user cannot reach company A: the tenant decides the org, even with A's person data in the activity
	e.post(e.ms.botToken(nil), e.activity(tenantB, "oid-ana", "29:ana", "b2", "dame los datos de A", nil, nil))
	if len(e.ast.calls) != 0 {
		t.Fatalf("a user of another tenant reached the assistant of a company they are not in: %v", e.ast.calls)
	}
	if u, ok, _ := e.st.GetLink(context.Background(), "orgA", tenantB, "oid-ana"); ok {
		t.Fatalf("no link may exist across tenants: %v", u)
	}
	if !strings.Contains(activityText(e.ms.lastSent()), "ana@corp.com") { // told, in B's language, to sign in: B has no such account
		t.Fatalf("expected the no-account message: %s", activityText(e.ms.lastSent()))
	}
	// a person of the right tenant with no account
	e.post(e.ms.botToken(nil), e.activity(tenantA, "oid-eve", "29:eve", "b3", "hola", nil, nil))
	if len(e.ast.calls) != 0 || !strings.Contains(activityText(e.ms.lastSent()), "eve@corp.com") {
		t.Fatalf("unknown user: %v / %s", e.ast.calls, activityText(e.ms.lastSent()))
	}
	// two different tenants in one activity
	st := e.post(e.ms.botToken(nil), e.activity(tenantA, "oid-ana", "29:ana", "b4", "hola", nil, func(a map[string]any) {
		a["channelData"] = map[string]any{"tenant": map[string]any{"id": tenantB}}
	}))
	if st != http.StatusForbidden {
		t.Fatalf("contradicting tenants: %d", st)
	}
}

func TestTeamsRefusesWithoutAValidBotToken(t *testing.T) {
	e := newEnv(t)
	body := e.activity(tenantA, "oid-ana", "29:ana", "c1", "hola", nil, nil)
	for name, authz := range map[string]string{"none": "", "garbage": "Bearer abc.def.ghi", "add-in token": e.ms.addinToken(tenantA, "o", "a@b.c", nil)} {
		if st := e.post(authz, body); st != http.StatusUnauthorized {
			t.Errorf("%s: %d", name, st)
		}
	}
	if e.ms.sentCount() != 0 || len(e.ast.calls) != 0 {
		t.Fatal("nothing may happen without a valid token")
	}
}

func approvalFor(id string) domain.Approval {
	return domain.Approval{ID: id, AgentID: "ag1", Title: "Pagar la factura 88", Details: "USD 4.200 a Proveedor SA", Risk: "medium", Status: domain.ApprovalPending,
		RequiredApprovals: 1, RequestedBy: "u2", NoSelfApproval: true}
}

func (e *env) pressValue(org, approval, verb string, mod func(map[string]any)) map[string]any {
	exp := time.Now().Add(time.Hour).Unix()
	v := map[string]any{"m365": "decide", "v": verb, "a": approval, "e": exp, "s": CardSig(e.svc.CardKey, org, approval, verb, exp), "reason": "ok"}
	if mod != nil {
		mod(v)
	}
	return v
}

func TestApprovalFromTeamsRules(t *testing.T) {
	e := newEnv(t)
	e.ap.items["orgA/ap1"] = approvalFor("ap1")
	e.ap.decideFn = func(ap domain.Approval, verb string, by Member) (domain.Approval, error) {
		if ap.NoSelfApproval && ap.RequestedBy == by.UserID {
			return ap, fmt.Errorf("%w: self approval", domain.ErrForbidden)
		}
		ap.Status = domain.ApprovalApproved
		if verb == "reject" {
			ap.Status = domain.ApprovalRejected
		}
		return ap, nil
	}
	press := func(who, aad, id string, v map[string]any) {
		e.post(e.ms.botToken(nil), e.activity(tenantA, aad, who, id, "", v, nil))
	}
	// the approver (admin) approves: decided as THEM, the card is replaced by the closed one
	press("29:ana", "oid-ana", "p1", e.pressValue("orgA", "ap1", "approve", nil))
	if e.ap.count() != 1 || !strings.HasPrefix(e.ap.decided[0], "u1:approve:decided from Teams: ok") {
		t.Fatalf("decision: %v", e.ap.decided)
	}
	if len(e.ms.puts) != 1 || !strings.Contains(activityText(e.ms.puts[0]), "Aprobada por Ana") || strings.Contains(activityText(e.ms.puts[0]), "Action.Submit") {
		t.Fatalf("the card must be replaced by the closed one: %v", e.ms.puts)
	}
	// replay of the same delivery: decided once
	press("29:ana", "oid-ana", "p1", e.pressValue("orgA", "ap1", "approve", nil))
	if e.ap.count() != 1 {
		t.Fatalf("a replayed delivery decided again: %v", e.ap.decided)
	}
	// approving your own request: refused by the same rule as the web
	e.ap.items["orgA/ap2"] = approvalFor("ap2")
	e.dir.mu.Lock()
	e.dir.members["orgA/u2"] = Member{UserID: "u2", Email: "beto@corp.com", Name: "Beto", Role: "admin"} // Beto may decide, but asked for it
	e.dir.mu.Unlock()
	press("29:beto", "oid-beto", "p2", e.pressValue("orgA", "ap2", "approve", nil))
	if got := e.outcomes(); got[len(got)-1] != OutSelf || !strings.Contains(activityText(e.ms.lastSent()), "tu propia solicitud") {
		t.Fatalf("self approval: %v / %s", got, activityText(e.ms.lastSent()))
	}
	// a plain member cannot decide (and learns nothing about the approval)
	e.dir.mu.Lock()
	e.dir.members["orgA/u2"] = Member{UserID: "u2", Email: "beto@corp.com", Name: "Beto", Role: "member"}
	e.dir.mu.Unlock()
	before := e.ap.count()
	press("29:beto", "oid-beto", "p3", e.pressValue("orgA", "ap2", "approve", nil))
	if e.ap.count() != before || e.outcomes()[len(e.outcomes())-1] != OutForbidden {
		t.Fatalf("a member decided: %v %v", e.ap.decided, e.outcomes())
	}
}

func TestForgedCardActionsAreRefused(t *testing.T) {
	e := newEnv(t)
	e.ap.items["orgA/ap1"] = approvalFor("ap1")
	e.ap.items["orgA/ap9"] = approvalFor("ap9")
	e.ap.decideFn = func(ap domain.Approval, verb string, by Member) (domain.Approval, error) {
		ap.Status = domain.ApprovalApproved
		return ap, nil
	}
	good := e.pressValue("orgA", "ap1", "approve", nil)
	forged := map[string]func(map[string]any){
		"no signature":                         func(v map[string]any) { delete(v, "s") },
		"a made-up signature":                  func(v map[string]any) { v["s"] = strings.Repeat("ab", 32) },
		"another approval with this one's sig": func(v map[string]any) { v["a"] = "ap9" },
		"approve signature used to reject":     func(v map[string]any) { v["v"] = "reject" },
		"a signature made for another org":     func(v map[string]any) { v["s"] = CardSig(e.svc.CardKey, "orgB", "ap1", "approve", v["e"].(int64)) },
		"a later expiry than signed":           func(v map[string]any) { v["e"] = time.Now().Add(100 * time.Hour).Unix() },
		"an expired card": func(v map[string]any) {
			exp := time.Now().Add(-time.Minute).Unix()
			v["e"] = exp
			v["s"] = CardSig(e.svc.CardKey, "orgA", "ap1", "approve", exp)
		},
		"a verb that is not a decision": func(v map[string]any) {
			v["v"] = "delete"
			v["s"] = CardSig(e.svc.CardKey, "orgA", "ap1", "delete", v["e"].(int64))
		},
		"signed with another key": func(v map[string]any) {
			v["s"] = CardSig([]byte("another-key"), "orgA", "ap1", "approve", v["e"].(int64))
		},
	}
	_ = good
	i := 0
	for name, mod := range forged {
		i++
		e.post(e.ms.botToken(nil), e.activity(tenantA, "oid-ana", "29:ana", fmt.Sprintf("f%d", i), "", e.pressValue("orgA", "ap1", "approve", mod), nil))
		if e.ap.count() != 0 {
			t.Fatalf("%s decided an approval", name)
		}
	}
	// the same card pressed from tenant B (a person of another company): tenant B has no org A data, the signature is for org A
	e.post(e.ms.botToken(nil), e.activity(tenantB, "oid-zoe", "29:zoe", "fz", "", good, nil))
	if e.ap.count() != 0 {
		t.Fatal("a card of company A was pressed from company B")
	}
}

func TestHighRiskAndKillSwitchStayOutOfTeams(t *testing.T) {
	e := newEnv(t)
	hi := approvalFor("hi")
	hi.Risk = "high"
	e.ap.items["orgA/hi"] = hi
	e.ap.items["orgA/lo"] = approvalFor("lo")
	e.ap.decideFn = func(ap domain.Approval, verb string, by Member) (domain.Approval, error) {
		ap.Status = domain.ApprovalApproved
		return ap, nil
	}
	e.post(e.ms.botToken(nil), e.activity(tenantA, "oid-ana", "29:ana", "h1", "", e.pressValue("orgA", "hi", "approve", nil), nil))
	if e.ap.count() != 0 || e.outcomes()[0] != OutNeedsApp {
		t.Fatalf("high risk must be decided in the app: %v %v", e.ap.decided, e.outcomes())
	}
	e.svc.Controls = func(context.Context, string) (string, bool) { return "all", false }
	e.post(e.ms.botToken(nil), e.activity(tenantA, "oid-ana", "29:ana", "h2", "", e.pressValue("orgA", "lo", "approve", nil), nil))
	if e.ap.count() != 0 || e.outcomes()[1] != OutKill {
		t.Fatalf("kill switch: %v", e.outcomes())
	}
	e.svc.Controls = func(context.Context, string) (string, bool) { return "none", true }
	e.post(e.ms.botToken(nil), e.activity(tenantA, "oid-ana", "29:ana", "h3", "", e.pressValue("orgA", "lo", "approve", nil), nil))
	if e.ap.count() != 0 || e.outcomes()[2] != OutReadOnly {
		t.Fatalf("read-only: %v", e.outcomes())
	}
}

func TestGroupConversationsNeverGetApprovals(t *testing.T) {
	e := newEnv(t)
	e.ms.mu.Lock()
	e.ms.mu.Unlock()
	group := func(a map[string]any) {
		a["conversation"] = map[string]any{"id": "19:team", "conversationType": "channel", "tenantId": tenantA}
	}
	e.post(e.ms.botToken(nil), e.activity(tenantA, "oid-ana", "29:ana", "g1", "pendientes", nil, group))
	if !strings.Contains(activityText(e.ms.lastSent()), "chat privado") {
		t.Fatalf("pending in a channel: %s", activityText(e.ms.lastSent()))
	}
	if _, ok, _ := e.st.GetRef(context.Background(), "orgA", "u1"); ok {
		t.Fatal("a channel must not be stored as where to write approvals to a person")
	}
	// a question in a channel is answered there, and says who can read it
	e.post(e.ms.botToken(nil), e.activity(tenantA, "oid-ana", "29:ana", "g2", "resumen", nil, group))
	if !strings.Contains(activityText(e.ms.lastSent()), "quien esté en esta conversación") {
		t.Fatalf("channel answer: %s", activityText(e.ms.lastSent()))
	}
}

type fakePolicy struct{ approvers []string }

func (p fakePolicy) CanDecide(context.Context, string, string, domain.Approval) (bool, error) {
	return true, nil
}
func (p fakePolicy) Sees(_ context.Context, _, user string, _ domain.Approval) bool {
	return user != "u2"
}
func (p fakePolicy) Approvers(context.Context, string, domain.Approval) []string { return p.approvers }

func TestNotifyApprovalGoesOnlyToApproversWhoSeeIt(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	_ = e.st.PutRef(ctx, Ref{OrgID: "orgA", UserID: "u1", Conversation: "a:c1", ServiceURL: e.ms.srv.URL})
	_ = e.st.PutRef(ctx, Ref{OrgID: "orgA", UserID: "u2", Conversation: "a:c2", ServiceURL: e.ms.srv.URL})
	e.ap.policy = fakePolicy{approvers: []string{"u1", "u2", "u7"}} // u2 does not see it; u7 never talked to the bot
	ap := approvalFor("ap1")
	ap.RequestedBy = "u1"
	e.svc.NotifyApproval(ctx, "orgA", ap) // u1 asked for it and no self approval: nobody is left
	if e.ms.sentCount() != 0 {
		t.Fatalf("the requester must not be offered their own request: %d", e.ms.sentCount())
	}
	ap.RequestedBy = "u5"
	e.svc.NotifyApproval(ctx, "orgA", ap)
	if e.ms.sentCount() != 1 || !strings.Contains(activityText(e.ms.lastSent()), "Action.Submit") {
		t.Fatalf("one card with buttons for u1 only: %d", e.ms.sentCount())
	}
	// without the office rule nobody can be told apart: nothing is sent
	e.ap.policy = nil
	e.svc.NotifyApproval(ctx, "orgA", ap)
	if e.ms.sentCount() != 1 {
		t.Fatal("no policy: nothing may be sent")
	}
	// a disabled organization sends nothing
	e.ap.policy = fakePolicy{approvers: []string{"u1"}}
	r, _, _ := e.st.GetByOrg(ctx, "orgA")
	r.Enabled = false
	_ = e.st.Put(ctx, r)
	e.svc.NotifyApproval(ctx, "orgA", ap)
	if e.ms.sentCount() != 1 {
		t.Fatal("a disabled organization sent a card")
	}
}

func TestConnectorSendsTheBotTokenOnlyToMicrosoftHosts(t *testing.T) {
	c := &Connector{AppID: "bot-app", AppSecret: "s3cret"}
	for _, bad := range []string{"https://evil.example/", "http://smba.trafficmanager.net/", "https://smba.trafficmanager.net.evil.example/", "https://user@smba.trafficmanager.net/", "file:///etc/passwd", ""} {
		if _, err := c.CheckServiceURL(bad); err == nil {
			t.Errorf("%q was accepted as a service URL", bad)
		}
	}
	if _, err := c.CheckServiceURL("https://smba.trafficmanager.net/emea/"); err != nil {
		t.Errorf("a real Teams host: %v", err)
	}
}

// ---- identity (add-in side) ----

func TestIdentifyBindsTheOrganizationToTheTenant(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	id, err := e.svc.Identify(ctx, tenantA, "oid-ana", "ana@corp.com", nil)
	if err != nil || id.Record.OrgID != "orgA" || id.Member.UserID != "u1" {
		t.Fatalf("%+v %v", id, err)
	}
	// the same person id with tenant B's token never lands in A
	if _, err := e.svc.Identify(ctx, tenantB, "oid-ana", "ana@corp.com", nil); err == nil {
		t.Fatal("tenant B resolved Ana of tenant A")
	}
	// B's own user resolves in B only
	if id, err := e.svc.Identify(ctx, tenantB, "oid-zoe", "zoe@other.com", nil); err != nil || id.Record.OrgID != "orgB" {
		t.Fatalf("%+v %v", id, err)
	}
	// a disabled binding refuses
	r, _, _ := e.st.GetByOrg(ctx, "orgA")
	r.Enabled = false
	_ = e.st.Put(ctx, r)
	if _, err := e.svc.Identify(ctx, tenantA, "oid-ana", "ana@corp.com", nil); err != ErrNotBound {
		t.Fatalf("disabled: %v", err)
	}
	// one tenant cannot be bound to two organizations
	if err := e.st.Put(ctx, Record{OrgID: "orgC", TenantID: strings.ToUpper(tenantA), Enabled: true}); err != ErrTenantTaken {
		t.Fatalf("tenant reuse: %v", err)
	}
	// moving an organization to another tenant drops the old links
	r.Enabled = true
	_ = e.st.Put(ctx, r)
	_ = e.st.Put(ctx, Record{OrgID: "orgA", TenantID: "33333333-3333-3333-3333-333333333333", Enabled: true})
	if r, _, _ := e.st.GetByOrg(ctx, "orgA"); r.Verified {
		t.Fatal("changing the tenant kept the proof of the old one")
	}
	if _, ok, _ := e.st.GetLink(ctx, "orgA", tenantA, "oid-ana"); ok {
		t.Fatal("a link survived the change of tenant")
	}
}

func TestOfficesAllowList(t *testing.T) {
	r := Record{}
	if !r.AllowsOffice("rrhh") {
		t.Fatal("empty = all")
	}
	r.Offices = []string{"ventas"}
	if r.AllowsOffice("rrhh") || !r.AllowsOffice("ventas") {
		t.Fatal("allow list")
	}
}

// ---- packages ----

func TestTeamsPackageAndAddinManifests(t *testing.T) {
	c := PackageConfig{OrgID: "orgA", OrgName: "Acme", AppURL: "https://app.example", BotAppID: "11111111-aaaa-bbbb-cccc-111111111111", AddinClientID: "22222222-aaaa-bbbb-cccc-222222222222", Locale: "es"}
	z, err := TeamsPackage(c)
	if err != nil {
		t.Fatal(err)
	}
	files := unzip(t, z)
	var mf map[string]any
	if err := json.Unmarshal(files["manifest.json"], &mf); err != nil || mf["id"] != c.BotAppID || len(files["color.png"]) < 100 || len(files["outline.png"]) < 50 {
		t.Fatalf("teams package: %v %v", err, mf)
	}
	bots := mf["bots"].([]any)[0].(map[string]any)
	if bots["botId"] != c.BotAppID || fmt.Sprint(bots["scopes"]) != "[personal team groupChat]" || bots["isNotificationOnly"] != false {
		t.Fatalf("bot: %v", bots)
	}
	if _, err := TeamsPackage(PackageConfig{AppURL: "https://x"}); err == nil {
		t.Fatal("a package without the bot id")
	}
	az, err := AddinPackage(c)
	if err != nil {
		t.Fatal(err)
	}
	ms := unzip(t, az)
	if len(ms) != 4 {
		t.Fatalf("manifests: %d", len(ms))
	}
	ids := map[string]bool{}
	for name, b := range ms {
		var any struct {
			XMLName xml.Name
			ID      string `xml:"Id"`
			Perm    string `xml:"Permissions"`
			Hosts   []struct {
				Name string `xml:"Name,attr"`
			} `xml:"Hosts>Host"`
		}
		if err := xml.Unmarshal(b, &any); err != nil {
			t.Fatalf("%s is not well-formed XML: %v", name, err)
		}
		ids[any.ID] = true
		s := string(b)
		if !strings.Contains(s, "https://app.example/office-addin/") || !strings.Contains(s, "?org=orgA") || !strings.Contains(s, "api://app.example/"+c.AddinClientID) {
			t.Errorf("%s: addresses: %s", name, s)
		}
		if strings.Contains(strings.ToLower(s), "send") && !strings.Contains(strings.ToLower(s), "sendbeacon") {
			// the only "send" allowed is none: an add-in that can send mail would be a different manifest
			if strings.Contains(s, "ReadWriteMailbox") || strings.Contains(s, "SendMail") {
				t.Errorf("%s asks to send mail", name)
			}
		}
		if name == "workforce-outlook.xml" && (any.Perm != "ReadWriteItem" || any.XMLName.Local != "OfficeApp") {
			t.Errorf("outlook permissions %q (ReadWriteMailbox would allow sending): %s", any.Perm, s)
		}
	}
	if len(ids) != 4 {
		t.Errorf("each host needs its own add-in id: %v", ids)
	}
	if _, err := AddinManifest(c, "teams"); err == nil {
		t.Fatal("unknown host")
	}
	if got := c.AddinAudiences(); len(got) != 2 || got[1] != "api://app.example/"+c.AddinClientID {
		t.Fatalf("audiences %v", got)
	}
}

func unzip(t *testing.T, b []byte) map[string][]byte {
	zr, err := zip.NewReader(bytes.NewReader(b), int64(len(b)))
	if err != nil {
		t.Fatal(err)
	}
	out := map[string][]byte{}
	for _, f := range zr.File {
		rc, _ := f.Open()
		d, _ := io.ReadAll(rc)
		rc.Close()
		out[f.Name] = d
	}
	return out
}

func TestCleanTextAndSigWindows(t *testing.T) {
	if got := CleanText("<at>Workforce</at>&nbsp; hola&nbsp;&amp; adiós "); got != "hola & adiós" {
		t.Fatalf("%q", got)
	}
	now := time.Now()
	key := []byte("k")
	sig := CardSig(key, "o", "a", "approve", now.Add(time.Hour).Unix())
	if !CheckCardSig(key, "o", "a", "approve", now.Add(time.Hour).Unix(), sig, now) || CheckCardSig(nil, "o", "a", "approve", now.Add(time.Hour).Unix(), sig, now) {
		t.Fatal("sig")
	}
}
