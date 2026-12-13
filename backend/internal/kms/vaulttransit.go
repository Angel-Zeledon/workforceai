package kms

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/url"
	"regexp"
	"strings"
)

// VaultTransit is HashiCorp Vault's Transit engine. The server (Addr), the token and the namespace belong to the deployment; the
// key reference is "NAME" (mount "transit") or "MOUNT/NAME": the key a company keeps there.
type VaultTransit struct {
	Addr      string
	Token     func(ctx context.Context) (string, error)
	Namespace string
	HTTP      *http.Client
}

var vtRef = regexp.MustCompile(`^(?:([A-Za-z0-9_\-]{1,64})/)?([A-Za-z0-9_\-]{1,64})$`)

func (v *VaultTransit) call(ctx context.Context, keyRef, op string, in map[string]any) (map[string]any, error) {
	m := vtRef.FindStringSubmatch(keyRef)
	if m == nil || v.Addr == "" {
		return nil, ErrBadKeyRef
	}
	mount := m[1]
	if mount == "" {
		mount = "transit"
	}
	tok, err := v.Token(ctx)
	if err != nil || tok == "" {
		return nil, unavailable("vault: the platform has no Vault token", 0)
	}
	in["context"] = base64.StdEncoding.EncodeToString([]byte("aiworkforce"))
	req, _, err := jsonReq(ctx, http.MethodPost, strings.TrimRight(v.Addr, "/")+"/v1/"+url.PathEscape(mount)+"/"+op+"/"+url.PathEscape(m[2]), in)
	if err != nil {
		return nil, err
	}
	req.Header.Set("X-Vault-Token", tok)
	if v.Namespace != "" {
		req.Header.Set("X-Vault-Namespace", v.Namespace)
	}
	status, body, err := newHTTP(v.HTTP).do(req)
	if err != nil {
		return nil, err
	}
	if status == http.StatusOK {
		var out struct {
			Data map[string]any `json:"data"`
		}
		if json.Unmarshal(body, &out) != nil || out.Data == nil {
			return nil, unavailable("vault: unreadable answer", status)
		}
		return out.Data, nil
	}
	var e struct {
		Errors []string `json:"errors"`
	}
	_ = json.Unmarshal(body, &e)
	msg := strings.ToLower(strings.Join(e.Errors, " "))
	switch {
	case status == http.StatusForbidden:
		// "permission denied" is also what an expired or invalid token of the platform gets: only a token that still works
		// and is refused the key means that the company took the access away.
		lr, _, _ := jsonReq(ctx, http.MethodGet, strings.TrimRight(v.Addr, "/")+"/v1/auth/token/lookup-self", nil)
		lr.Header.Set("X-Vault-Token", tok)
		if v.Namespace != "" {
			lr.Header.Set("X-Vault-Namespace", v.Namespace)
		}
		if st, _, err := newHTTP(v.HTTP).do(lr); err == nil && st == http.StatusOK {
			return nil, revoked("vault: the policy no longer reaches the key")
		}
	case status == http.StatusNotFound && strings.Contains(msg, "key"), // the key was deleted
		status == http.StatusBadRequest && (strings.Contains(msg, "disabled") || strings.Contains(msg, "min_decryption_version") || strings.Contains(msg, "not found")):
		return nil, revoked("vault: the key is gone or disabled")
	}
	return nil, unavailable("vault", status) // sealed (503), standby, rate limits, bad token (403 without a policy message)...
}

func (v *VaultTransit) Encrypt(ctx context.Context, keyRef string, plain []byte) ([]byte, error) {
	out, err := v.call(ctx, keyRef, "encrypt", map[string]any{"plaintext": base64.StdEncoding.EncodeToString(plain)})
	if err != nil {
		return nil, err
	}
	s, _ := out["ciphertext"].(string)
	if !strings.HasPrefix(s, "vault:v") {
		return nil, unavailable("vault: no ciphertext", 200)
	}
	return []byte(s), nil
}

func (v *VaultTransit) Decrypt(ctx context.Context, keyRef string, ct []byte) ([]byte, error) {
	out, err := v.call(ctx, keyRef, "decrypt", map[string]any{"ciphertext": string(ct)})
	if err != nil {
		return nil, err
	}
	s, _ := out["plaintext"].(string)
	b, err := base64.StdEncoding.DecodeString(s)
	if err != nil || len(b) == 0 {
		return nil, unavailable("vault: no plaintext", 200)
	}
	return b, nil
}
