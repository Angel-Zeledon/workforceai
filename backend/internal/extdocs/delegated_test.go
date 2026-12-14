package extdocs

import (
	"context"
	"errors"
	"net/url"
	"strings"
	"testing"
	"time"
)

const (
	ana  = "ana@contoso.com"
	beto = "beto@contoso.com"
)

// dworld is newWorld with the people's own accounts switched on.
type dworld struct {
	*world
	members map[string]bool
}

func newDWorld(t *testing.T) *dworld {
	w := newWorld(t)
	d := &dworld{world: w, members: map[string]bool{"u-ana": true, "u-beto": true}}
	w.svc.cfg.Users = w.st
	w.svc.cfg.RedirectURL = "https://app.example/api/v1/extdocs/oauth/callback"
	w.svc.cfg.AppURL = "https://app.example"
	w.svc.cfg.IsMember = func(_ context.Context, _, u string) bool { return d.members[u] }
	w.f.clock = func() time.Time { return w.now }
	w.connect()
	// what each person may open at the source (Graph's own answer)
	w.f.readable[ana] = map[string]bool{"plan": true, "manual": true}
	w.f.readable[beto] = map[string]bool{"secreto": true, "manual": true}
	return d
}

// consent runs the whole consent flow for a person whose Microsoft account is acct.
func (d *dworld) consent(user, acct string) error {
	d.t.Helper()
	u, err := d.svc.ConnectStart(context.Background(), "org1", user, M365)
	if err != nil {
		return err
	}
	pu, _ := url.Parse(u)
	q := pu.Query()
	if q.Get("code_challenge_method") != "S256" || q.Get("code_challenge") == "" || q.Get("login_hint") == "" {
		d.t.Fatalf("the consent address must carry PKCE and a login hint: %s", u)
	}
	d.f.mu.Lock()
	d.f.codes["code-"+acct] = acct
	d.f.mu.Unlock()
	_, _, _, err = d.svc.ConnectFinish(context.Background(), q.Get("state"), "code-"+acct)
	return err
}

func (d *dworld) userCalls() []string {
	d.f.mu.Lock()
	defer d.f.mu.Unlock()
	return append([]string(nil), d.f.UserAuth...)
}

func TestPersonalAccountIsAskedAtTheSource(t *testing.T) {
	d := newDWorld(t)
	if err := d.consent("u-ana", ana); err != nil {
		t.Fatal(err)
	}
	got := d.names("u-ana", "presupuesto salario vacaciones")
	if !has(got, "plan.txt") || !has(got, "manual.txt") || has(got, "secreto.txt") {
		t.Fatalf("Ana: %v", got)
	}
	used := false
	for _, c := range d.userCalls() {
		if strings.HasPrefix(c, ana+" /v1.0/drives/d1/items/") {
			used = true
		}
		if strings.HasPrefix(c, beto) {
			t.Fatalf("Beto's token was never involved: %v", d.userCalls())
		}
	}
	if !used {
		t.Fatalf("the document check must run with Ana's own token: %v", d.userCalls())
	}
	// the source is the authority: it stops saying yes to Ana for the plan, and the index (which still lists her group) yields
	d.f.mu.Lock()
	delete(d.f.readable[ana], "plan")
	d.f.mu.Unlock()
	if got := d.names("u-ana", "presupuesto"); has(got, "plan.txt") {
		t.Fatalf("the source said no for Ana: %v", got)
	}
}

func TestTokenIsSealedUnderThePersonAndNeverShown(t *testing.T) {
	d := newDWorld(t)
	if err := d.consent("u-ana", ana); err != nil {
		t.Fatal(err)
	}
	uc, err := d.st.UserConn(context.Background(), "org1", "u-ana", M365)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(uc.Sealed), "u:"+ana) && !strings.HasPrefix(string(uc.Sealed), "sealed:org1extdocs:user:m365:u-ana:") {
		t.Fatalf("sealed under the person's purpose: %q", uc.Sealed)
	}
	if !strings.HasPrefix(string(uc.Sealed), "sealed:org1extdocs:user:m365:u-ana:") {
		t.Fatalf("the purpose names the person: %q", uc.Sealed)
	}
	st, _ := d.svc.MyStatus(context.Background(), "org1", "u-ana")
	if len(st) != 1 || !st[0].Connected || st[0].Account != ana {
		t.Fatalf("status: %+v", st)
	}
	sts, _ := d.svc.Statuses(context.Background(), "org1")
	if sts[0].PeopleConnected != 1 || sts[0].AuthMode != AuthPrefer {
		t.Fatalf("admin view: %+v", sts[0])
	}
}

func TestAPersonCannotConnectSomeoneElsesAccount(t *testing.T) {
	d := newDWorld(t)
	// Beto starts his flow but signs in at Microsoft as Ana
	err := d.consent("u-beto", ana)
	if !errors.Is(err, ErrAccount) {
		t.Fatalf("the account must be his own: %v", err)
	}
	if _, err := d.st.UserConn(context.Background(), "org1", "u-beto", M365); !errors.Is(err, ErrNotFound) {
		t.Fatal("nothing is stored for Beto")
	}
	if _, err := d.st.UserConn(context.Background(), "org1", "u-ana", M365); !errors.Is(err, ErrNotFound) {
		t.Fatal("nothing is stored for Ana either")
	}
}

func TestOneMansTokenCopiedUnderAnotherPersonIsNeverUsed(t *testing.T) {
	d := newDWorld(t)
	if err := d.consent("u-ana", ana); err != nil {
		t.Fatal(err)
	}
	uc, _ := d.st.UserConn(context.Background(), "org1", "u-ana", M365)
	// a copy of Ana's row under Beto's name (a database tampering): the seal is bound to the person, and the account differs
	uc.UserID = "u-beto"
	_ = d.st.PutUserConn(context.Background(), uc)
	d.f.mu.Lock()
	d.f.UserAuth = nil
	d.f.mu.Unlock()
	got := d.names("u-beto", "presupuesto salario vacaciones")
	if has(got, "plan.txt") {
		t.Fatalf("Beto must not read Ana's documents: %v", got)
	}
	for _, c := range d.userCalls() {
		if strings.HasPrefix(c, ana) {
			t.Fatalf("Ana's token was used for Beto: %v", d.userCalls())
		}
	}
	if _, err := d.st.UserConn(context.Background(), "org1", "u-beto", M365); !errors.Is(err, ErrNotFound) {
		t.Fatal("the planted row is removed")
	}
}

func TestALeaversTokenIsNotUsedAndIsRevoked(t *testing.T) {
	d := newDWorld(t)
	if err := d.consent("u-ana", ana); err != nil {
		t.Fatal(err)
	}
	// the leaver flow has not run yet, but she is no longer a member: her token is not used
	d.members["u-ana"] = false
	d.f.mu.Lock()
	d.f.UserAuth = nil
	d.f.mu.Unlock()
	d.names("u-ana", "presupuesto")
	if len(d.userCalls()) != 0 {
		t.Fatalf("a person who left must not be served with their token: %v", d.userCalls())
	}
	if _, err := d.st.UserConn(context.Background(), "org1", "u-ana", M365); !errors.Is(err, ErrNotFound) {
		t.Fatal("and it is deleted")
	}
	// the leaver hook
	d.members["u-ana"] = true
	if err := d.consent("u-ana", ana); err != nil {
		t.Fatal(err)
	}
	n, err := d.svc.RevokeUser(context.Background(), "org1", "u-ana")
	if err != nil || n != 1 {
		t.Fatalf("revoked %d: %v", n, err)
	}
	if _, err := d.st.UserConn(context.Background(), "org1", "u-ana", M365); !errors.Is(err, ErrNotFound) {
		t.Fatal("deleted")
	}
	// and nothing is left to be served with, even if she is somehow a member again
	d.f.mu.Lock()
	d.f.UserAuth = nil
	d.f.mu.Unlock()
	d.names("u-ana", "presupuesto")
	if len(d.userCalls()) != 0 {
		t.Fatalf("no token, no personal calls: %v", d.userCalls())
	}
}

func TestStateIsSingleUseExpiresAndKeepsToItsOrganization(t *testing.T) {
	d := newDWorld(t)
	u, _ := d.svc.ConnectStart(context.Background(), "org1", "u-ana", M365)
	pu, _ := url.Parse(u)
	state := pu.Query().Get("state")
	d.f.mu.Lock()
	d.f.codes["c1"], d.f.codes["c2"], d.f.codes["c3"] = ana, ana, ana
	d.f.mu.Unlock()
	// the same state under another organization's name
	other := "org2~" + strings.SplitN(state, "~", 2)[1]
	if _, _, _, err := d.svc.ConnectFinish(context.Background(), other, "c1"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("a state of another organization: %v", err)
	}
	if _, _, _, err := d.svc.ConnectFinish(context.Background(), "garbage", "c1"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("garbage: %v", err)
	}
	if _, _, _, err := d.svc.ConnectFinish(context.Background(), state, "c1"); err != nil {
		t.Fatal(err)
	}
	if _, _, _, err := d.svc.ConnectFinish(context.Background(), state, "c2"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("replayed state: %v", err)
	}
	// expiry
	u, _ = d.svc.ConnectStart(context.Background(), "org1", "u-ana", M365)
	pu, _ = url.Parse(u)
	d.now = d.now.Add(11 * time.Minute)
	if _, _, _, err := d.svc.ConnectFinish(context.Background(), pu.Query().Get("state"), "c3"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("expired state: %v", err)
	}
}

func TestRefreshRotatesAndAClosedGrantFallsBackToTheApp(t *testing.T) {
	d := newDWorld(t)
	if err := d.consent("u-ana", ana); err != nil {
		t.Fatal(err)
	}
	d.now = d.now.Add(2 * time.Hour) // the access token expired: it is renewed with the refresh token
	d.f.mu.Lock()
	before := d.f.TokenCalls
	d.f.UserAuth = nil
	d.f.mu.Unlock()
	if got := d.names("u-ana", "presupuesto"); !has(got, "plan.txt") {
		t.Fatalf("after refreshing: %v", got)
	}
	d.f.mu.Lock()
	refreshed := d.f.TokenCalls > before
	d.f.mu.Unlock()
	if !refreshed || len(d.userCalls()) == 0 {
		t.Fatal("the personal token was renewed and used")
	}
	// Ana (or the company) closes the grant at Microsoft: the next use deletes it and, in prefer mode, the app answers
	d.f.mu.Lock()
	d.f.closed[ana] = true
	d.f.UserAuth = nil
	d.f.mu.Unlock()
	d.now = d.now.Add(2 * time.Hour)
	if got := d.names("u-ana", "presupuesto"); !has(got, "plan.txt") {
		t.Fatalf("prefer mode falls back to the company's app: %v", got)
	}
	if _, err := d.st.UserConn(context.Background(), "org1", "u-ana", M365); !errors.Is(err, ErrNotFound) {
		t.Fatal("a closed grant is removed")
	}
}

func (d *dworld) setMode(mode string) {
	d.t.Helper()
	err := d.svc.Connect(context.Background(), "org1", "admin", M365, Config{TenantID: "tenant", ClientID: "app", AuthMode: mode}, Secret{})
	if err != nil {
		d.t.Fatal(err)
	}
	d.svc.Wait()
}

func TestModes(t *testing.T) {
	d := newDWorld(t)
	if err := d.consent("u-ana", ana); err != nil {
		t.Fatal(err)
	}
	// required: Ana (connected) is served with her token; Beto (not connected) gets nothing, there is no fallback to the app
	d.setMode(AuthRequired)
	if got := d.names("u-ana", "presupuesto vacaciones"); !has(got, "plan.txt") {
		t.Fatalf("Ana: %v", got)
	}
	if got := d.names("u-beto", "salario vacaciones"); len(got) != 0 {
		t.Fatalf("required: nobody without a personal account sees documents: %v", got)
	}
	// app_only: tokens are ignored and cannot be created
	d.setMode(AuthAppOnly)
	d.f.mu.Lock()
	d.f.UserAuth = nil
	d.f.mu.Unlock()
	if got := d.names("u-beto", "salario vacaciones"); !has(got, "secreto.txt") {
		t.Fatalf("app_only is the old path: %v", got)
	}
	d.names("u-ana", "presupuesto")
	if len(d.userCalls()) != 0 {
		t.Fatalf("app_only never uses a personal token: %v", d.userCalls())
	}
	if _, err := d.svc.ConnectStart(context.Background(), "org1", "u-ana", M365); !errors.Is(err, ErrMode) {
		t.Fatalf("no personal accounts in app_only: %v", err)
	}
	if st, _ := d.svc.MyStatus(context.Background(), "org1", "u-ana"); len(st) != 0 {
		t.Fatalf("not offered: %+v", st)
	}
	if err := d.svc.Connect(context.Background(), "org1", "admin", M365, Config{TenantID: "tenant", ClientID: "app", AuthMode: "everything"}, Secret{}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("unknown mode: %v", err)
	}
}

func TestDisconnectAndOnBehalfOf(t *testing.T) {
	d := newDWorld(t)
	ctx := context.Background()
	// On-Behalf-Of: the person's own Entra token is traded for a Graph token
	if err := d.svc.ConnectOBO(ctx, "org1", "u-ana", "a:"+ana); err != nil {
		t.Fatal(err)
	}
	if st, _ := d.svc.MyStatus(ctx, "org1", "u-ana"); !st[0].Connected {
		t.Fatal("connected through OBO")
	}
	// somebody's else assertion presented by Beto
	if err := d.svc.ConnectOBO(ctx, "org1", "u-beto", "a:"+ana); !errors.Is(err, ErrAccount) {
		t.Fatalf("Beto cannot trade Ana's token: %v", err)
	}
	if err := d.svc.ConnectOBO(ctx, "org1", "u-beto", "garbage"); err == nil {
		t.Fatal("garbage assertion")
	}
	// disconnecting a source also removes everybody's personal accounts
	if err := d.svc.ConnectOff(ctx, "org1", "u-ana", M365); err != nil {
		t.Fatal(err)
	}
	if st, _ := d.svc.MyStatus(ctx, "org1", "u-ana"); st[0].Connected {
		t.Fatal("disconnected")
	}
	_ = d.svc.ConnectOBO(ctx, "org1", "u-ana", "a:"+ana)
	_ = d.svc.Disconnect(ctx, "org1", "admin", M365)
	if n, _ := d.st.CountUserConns(ctx, "org1", M365); n != 0 {
		t.Fatalf("disconnecting the source erases the personal accounts: %d", n)
	}
}

func TestPersonalAccountsAreIsolatedByOrganization(t *testing.T) {
	d := newDWorld(t)
	if err := d.consent("u-ana", ana); err != nil {
		t.Fatal(err)
	}
	if _, err := d.st.UserConn(context.Background(), "org2", "u-ana", M365); !errors.Is(err, ErrNotFound) {
		t.Fatal("another organization does not see the row")
	}
	if n, _ := d.svc.RevokeUser(context.Background(), "org2", "u-ana"); n != 0 {
		t.Fatal("revoking in another organization touches nothing")
	}
	if n, _ := d.st.CountUserConns(context.Background(), "org1", M365); n != 1 {
		t.Fatal("Ana's account is intact")
	}
}
