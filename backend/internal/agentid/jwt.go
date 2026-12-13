package agentid

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"strings"
)

// The credential is a compact JWS (RFC 7515) signed with EdDSA (RFC 8037). The verifier accepts nothing else: the
// algorithm is not read from the token to choose how to verify it ("alg": "none" or HS256 with the public key as a
// secret are the classic forgeries), it must be EdDSA and the key must be one of the organization.

type header struct {
	Alg string `json:"alg"`
	Typ string `json:"typ"`
	Kid string `json:"kid"`
}

func sign(priv ed25519.PrivateKey, kid string, cl Claims) (string, error) {
	h, err := json.Marshal(header{Alg: "EdDSA", Typ: "agent+jwt", Kid: kid})
	if err != nil {
		return "", err
	}
	p, err := json.Marshal(cl)
	if err != nil {
		return "", err
	}
	signing := b64(h) + "." + b64(p)
	return signing + "." + b64(ed25519.Sign(priv, []byte(signing))), nil
}

// parse reads a token WITHOUT trusting it: it returns the claims, the key id, the signed bytes and the signature, and
// the caller verifies them against the keys of the organization it expects.
func parse(token string) (cl Claims, kid string, signed, sig []byte, err error) {
	if len(token) == 0 || len(token) > MaxTokenBytes {
		return cl, "", nil, nil, ErrBadToken
	}
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		return cl, "", nil, nil, ErrBadToken
	}
	dec := base64.RawURLEncoding.Strict()
	hb, e1 := dec.DecodeString(parts[0])
	pb, e2 := dec.DecodeString(parts[1])
	sg, e3 := dec.DecodeString(parts[2])
	if e1 != nil || e2 != nil || e3 != nil || len(sg) != ed25519.SignatureSize {
		return cl, "", nil, nil, ErrBadToken
	}
	var h header
	if err := strictJSON(hb, &h); err != nil || h.Alg != "EdDSA" || h.Kid == "" {
		return cl, "", nil, nil, ErrBadToken
	}
	if err := strictJSON(pb, &cl); err != nil || cl.JTI == "" || cl.Sub == "" || cl.Org == "" {
		return cl, "", nil, nil, ErrBadToken
	}
	return cl, h.Kid, []byte(parts[0] + "." + parts[1]), sg, nil
}

func strictJSON(b []byte, v any) error {
	d := json.NewDecoder(bytes.NewReader(b))
	d.DisallowUnknownFields()
	if err := d.Decode(v); err != nil {
		return err
	}
	if d.More() {
		return ErrBadToken
	}
	return nil
}

// ---- the credential travels in the context of a call ----

type ctxKey struct{}

// WithCredential puts the credential a call carries in its context; the transports that reach the company's own
// systems (its MCP, its API, an external agent) write it in the header HeaderName.
func WithCredential(ctx context.Context, token string) context.Context {
	return context.WithValue(ctx, ctxKey{}, token)
}

// CredentialFrom returns the credential of the context ("" when there is none).
func CredentialFrom(ctx context.Context) string {
	t, _ := ctx.Value(ctxKey{}).(string)
	return t
}

// Attach writes the credential of the context in the request, if there is one.
func Attach(ctx context.Context, req *http.Request) {
	if t := CredentialFrom(ctx); t != "" {
		req.Header.Set(HeaderName, t)
	}
}
