package m365

import (
	"context"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"net/url"
	"slices"
	"strconv"
	"strings"
	"time"
)

// PROOF OF OWNERSHIP of a Microsoft tenant.
//
// Claiming a tenant id (Ajustes) only creates a PENDING claim: Teams and the add-ins refuse the tenant until an Entra administrator of
// THAT tenant signs in through our OpenID Connect flow and the id_token we get back carries that very tenant (tid), our application as
// audience, our nonce, and a directory role that can grant admin consent. Knowing a tenant id (it is not a secret) proves nothing.
//
//	start    the platform administrator of the organization asks for the sign-in address (ProofStart): a signed state binds the
//	         organization, the person, the tenant and a nonce, and expires in 15 minutes.
//	callback Microsoft posts the id_token and the state (form_post) to our public callback; ProofFinish checks everything and,
//	         only then, Store.Verify marks the claim as proven. A state is used once.

// Errors of the proof.
var (
	ErrProofState  = errors.New("m365: the proof request is invalid or expired")
	ErrProofTenant = errors.New("m365: the signed-in directory is not the tenant being claimed")
	ErrProofAdmin  = errors.New("m365: the signed-in person is not an administrator of the tenant")
	ErrProofReplay = errors.New("m365: the proof request was already used")
)

// ProofTTL is how long a sign-in for a proof may take.
const ProofTTL = 15 * time.Minute

// adminRoles are the Entra directory roles (role template ids, the `wids` claim) that can grant admin consent for a tenant:
// Global Administrator, Privileged Role Administrator, Cloud Application Administrator and Application Administrator.
var adminRoles = []string{
	"62e90394-69f5-4237-9190-012177145e10",
	"e8611ab8-c189-46e8-94e1-60213ab1f814",
	"158c047a-c907-4556-b7ef-446551a6b5f7",
	"9b895d92-2cd3-44c7-9d02-a6ac2d5ea5c3",
}

// ProofState is what the signed state of a proof carries.
type ProofState struct {
	Org, User, Tenant, Nonce string
	Exp                      int64
}

func proofMAC(key []byte, org, user, tenant, nonce string, exp int64) string {
	m := hmac.New(sha256.New, key)
	fmt.Fprintf(m, "m365-proof\x00%s\x00%s\x00%s\x00%s\x00%d", org, user, tenant, nonce, exp)
	return hex.EncodeToString(m.Sum(nil))
}

var b64s = base64.RawURLEncoding

// EncodeState makes the opaque, signed `state` of the authorize request.
func EncodeState(key []byte, st ProofState) string {
	body := strings.Join([]string{st.Org, st.User, st.Tenant, st.Nonce, strconv.FormatInt(st.Exp, 10)}, "\x00")
	return b64s.EncodeToString([]byte(body)) + "." + proofMAC(key, st.Org, st.User, st.Tenant, st.Nonce, st.Exp)
}

// DecodeState checks the signature and the expiry (constant time) and returns the state.
func DecodeState(key []byte, state string, now time.Time) (ProofState, error) {
	if len(key) == 0 || len(state) > 2048 {
		return ProofState{}, ErrProofState
	}
	body, sig, ok := strings.Cut(state, ".")
	if !ok {
		return ProofState{}, ErrProofState
	}
	raw, err := b64s.DecodeString(body)
	if err != nil {
		return ProofState{}, ErrProofState
	}
	f := strings.Split(string(raw), "\x00")
	if len(f) != 5 {
		return ProofState{}, ErrProofState
	}
	exp, err := strconv.ParseInt(f[4], 10, 64)
	if err != nil {
		return ProofState{}, ErrProofState
	}
	st := ProofState{Org: f[0], User: f[1], Tenant: f[2], Nonce: f[3], Exp: exp}
	if !hmac.Equal([]byte(proofMAC(key, st.Org, st.User, st.Tenant, st.Nonce, st.Exp)), []byte(sig)) || now.Unix() > exp || st.Nonce == "" {
		return ProofState{}, ErrProofState
	}
	return st, nil
}

// ProofStart returns the address the administrator is sent to: the sign-in of the CLAIMED tenant (never "common"), for our add-in
// application, asking only for an id_token. redirectURI must be registered on that application.
func (s *Service) ProofStart(org, user, tenant, clientID, redirectURI string) (string, error) {
	if len(s.CardKey) == 0 || clientID == "" || redirectURI == "" || tenant == "" {
		return "", ErrInvalid
	}
	nonce := make([]byte, 16)
	if _, err := rand.Read(nonce); err != nil {
		return "", err
	}
	st := ProofState{Org: org, User: user, Tenant: strings.ToLower(tenant), Nonce: hex.EncodeToString(nonce), Exp: s.now().Add(ProofTTL).Unix()}
	q := url.Values{
		"client_id": {clientID}, "response_type": {"id_token"}, "response_mode": {"form_post"}, "scope": {"openid profile"},
		"redirect_uri": {redirectURI}, "state": {EncodeState(s.CardKey, st)}, "nonce": {st.Nonce}, "prompt": {"select_account"},
	}
	return s.Verifier.authority() + "/" + url.PathEscape(st.Tenant) + "/oauth2/v2.0/authorize?" + q.Encode(), nil
}

// Admin is who proved the tenant.
type Admin struct{ OID, Name, TenantID string }

// ProofFinish is the callback: it decodes the state, refuses a state that was used, validates the id_token and records the proof.
// On success it returns the state (the caller audits with it) and who proved it. Every refusal is an error the caller audits.
func (s *Service) ProofFinish(ctx context.Context, state, idToken, clientID string) (ProofState, Admin, error) {
	st, err := DecodeState(s.CardKey, state, s.now())
	if err != nil {
		return ProofState{}, Admin{}, err
	}
	adm, err := s.Verifier.IDToken(ctx, idToken, st.Tenant, clientID, st.Nonce)
	if err != nil {
		return st, Admin{}, err
	}
	if fresh, err := s.Store.Claim(ctx, st.Org, "proof:"+st.Nonce); err != nil {
		return st, adm, err
	} else if !fresh {
		return st, adm, ErrProofReplay
	}
	by := adm.Name
	if by == "" {
		by = adm.OID
	}
	if err := s.Store.Verify(ctx, st.Org, st.Tenant, by+" ("+adm.OID+")"); err != nil {
		return st, adm, err
	}
	return st, adm, nil
}

// IDToken validates the OpenID Connect id_token of the proof: RS256 signed by Microsoft, issued by exactly the tenant being claimed
// (iss and tid), for our application, with our nonce, and with an administrator role of that tenant in `wids`.
func (v *Verifier) IDToken(ctx context.Context, raw, tenant, clientID, nonce string) (Admin, error) {
	if clientID == "" || tenant == "" || nonce == "" {
		return Admin{}, ErrToken
	}
	c, err := v.Keys.verify(ctx, raw, v.entraKeys())
	if err != nil {
		return Admin{}, err
	}
	tid := strings.ToLower(strClaim(c, "tid"))
	if tid == "" || strClaim(c, "iss") != "https://login.microsoftonline.com/"+strClaim(c, "tid")+"/v2.0" {
		return Admin{}, ErrIssuer
	}
	if tid != strings.ToLower(tenant) {
		return Admin{}, ErrProofTenant
	}
	if !slices.Contains(audClaim(c), clientID) {
		return Admin{}, ErrAudience
	}
	if n := strClaim(c, "nonce"); n == "" || !hmac.Equal([]byte(n), []byte(nonce)) {
		return Admin{}, ErrProofState
	}
	oid := strings.ToLower(strClaim(c, "oid"))
	if oid == "" {
		return Admin{}, ErrToken
	}
	isAdmin := false
	if w, ok := c["wids"].([]any); ok {
		for _, x := range w {
			if id, ok := x.(string); ok && slices.Contains(adminRoles, strings.ToLower(id)) {
				isAdmin = true
			}
		}
	}
	if !isAdmin {
		return Admin{}, ErrProofAdmin
	}
	return Admin{OID: oid, Name: firstNonEmpty(strClaim(c, "preferred_username"), strClaim(c, "name")), TenantID: tid}, nil
}
