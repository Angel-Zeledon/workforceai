package extdocs

import (
	"context"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
)

// A fake Google: token, userinfo, revoke and the Drive file check, answering for the token it is shown.
func TestGoogleDelegated(t *testing.T) {
	revoked := ""
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_ = r.ParseForm()
		switch {
		case r.URL.Path == "/token":
			if r.Form.Get("client_secret") != "gsecret" || r.Form.Get("code") == "bad" {
				w.WriteHeader(http.StatusBadRequest)
				return
			}
			_, _ = w.Write([]byte(`{"access_token":"gacc-ana","refresh_token":"gref-ana","expires_in":3600}`))
		case r.URL.Path == "/userinfo":
			if r.Header.Get("Authorization") != "Bearer gacc-ana" {
				w.WriteHeader(http.StatusUnauthorized)
				return
			}
			_, _ = w.Write([]byte(`{"email":"Ana@Contoso.com","email_verified":true}`))
		case r.URL.Path == "/revoke":
			revoked = r.Form.Get("token")
		case strings.HasPrefix(r.URL.Path, "/files/"):
			if r.Header.Get("Authorization") != "Bearer gacc-ana" {
				w.WriteHeader(http.StatusUnauthorized)
				return
			}
			switch strings.TrimPrefix(r.URL.Path, "/files/") {
			case "ok":
				_, _ = w.Write([]byte(`{"id":"ok","trashed":false}`))
			case "trashed":
				_, _ = w.Write([]byte(`{"id":"trashed","trashed":true}`))
			case "private":
				w.WriteHeader(http.StatusForbidden)
			default:
				w.WriteHeader(http.StatusNotFound)
			}
		}
	}))
	defer srv.Close()
	d := &DriveAPI{OAuthClientID: "cid", OAuthClientSecret: "gsecret", TokenURL: srv.URL + "/token", OAuthRevokeURL: srv.URL + "/revoke",
		UserInfoURL: srv.URL + "/userinfo", OAuthAuthURL: srv.URL + "/auth", HTTP: srv.Client(), DriveBase: srv.URL}
	ctx := context.Background()
	if !d.Ready() || (&DriveAPI{}).Ready() {
		t.Fatal("ready only with an OAuth client")
	}
	u, err := d.AuthURL("https://app/cb", "st", "ch", "ana@contoso.com")
	pu, _ := url.Parse(u)
	if err != nil || pu.Query().Get("access_type") != "offline" || pu.Query().Get("code_challenge_method") != "S256" || !strings.Contains(pu.Query().Get("scope"), "drive") {
		t.Fatalf("auth url: %s %v", u, err)
	}
	if _, err := d.Exchange(ctx, "bad", "v", "https://app/cb"); err == nil {
		t.Fatal("a bad code is refused")
	}
	tok, err := d.Exchange(ctx, "good", "v", "https://app/cb")
	if err != nil || tok.Refresh != "gref-ana" {
		t.Fatalf("exchange: %+v %v", tok, err)
	}
	if a, err := d.WhoAmI(ctx, tok.Access); err != nil || a[0] != "ana@contoso.com" {
		t.Fatalf("who: %v %v", a, err)
	}
	if _, err := d.WhoAmI(ctx, "other"); err == nil {
		t.Fatal("a token that is not valid says nothing")
	}
	for id, want := range map[string]bool{"ok": true, "private": false} {
		if got, err := d.CanReadAs(ctx, tok.Access, id); err != nil || got != want {
			t.Fatalf("%s: %v %v", id, got, err)
		}
	}
	if _, err := d.CanReadAs(ctx, tok.Access, "trashed"); err != ErrGone {
		t.Fatalf("trashed: %v", err)
	}
	if _, err := d.CanReadAs(ctx, tok.Access, "missing"); err != ErrGone {
		t.Fatalf("hidden: %v", err)
	}
	if _, err := d.CanReadAs(ctx, "stranger", "ok"); err != ErrAuth {
		t.Fatalf("another token: %v", err)
	}
	if err := d.Revoke(ctx, tok); err != nil || revoked != "gref-ana" {
		t.Fatalf("revoke: %q %v", revoked, err)
	}
}
