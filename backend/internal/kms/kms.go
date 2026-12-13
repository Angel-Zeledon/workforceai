// Package kms holds the production key services of the platform: AWS KMS, Google Cloud KMS, Azure Key Vault and HashiCorp Vault
// Transit. Each one is a small Backend (encrypt / decrypt a short secret under a named key, over plain signed HTTPS: no cloud
// SDK is linked) and is used in two places:
//
//   - as the company's own key (BYOK, internal/byok): BYOK(backend) is a byok.KMS whose key reference is the customer's key (the
//     ARN, the resource name, the key URL, the transit key) kept per organization;
//   - as the platform's key-encryption key (internal/vault): NewWrapper(backend, ref) is a vault.KeyWrapper, so CONNECTIONS_KEK
//     in the environment stays a development convenience.
//
// The platform's own credentials for each service come from the environment of the deployment (FromEnv); the customer only
// grants them access to its key. When the customer takes that access away, disables or deletes the key, every call fails with
// ErrRevoked and the platform fails closed (byok marks the company revoked); any other failure (network, throttling, our own
// credentials) is ErrUnavailable, which is NOT treated as a revocation.
package kms

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

// Errors every Backend maps its failures to.
var (
	// ErrRevoked: the key is disabled, scheduled for deletion, deleted, or the platform's access to it was removed.
	ErrRevoked = errors.New("kms: the key is disabled, deleted or its access was revoked")
	// ErrUnavailable: the service cannot be reached or refused for a reason that is not the customer's decision.
	ErrUnavailable = errors.New("kms: the key service is not available")
	// ErrBadKeyRef: the key reference is not one of this service (it is never sent anywhere).
	ErrBadKeyRef = errors.New("kms: the key reference is not valid for this service")
)

// Backend encrypts and decrypts a short secret (a data key) under the key named by keyRef.
type Backend interface {
	Encrypt(ctx context.Context, keyRef string, plain []byte) ([]byte, error)
	Decrypt(ctx context.Context, keyRef string, ct []byte) ([]byte, error)
}

// Kinds of service (the value of org_byok_keys.kms_kind and the id prefix of wrapped platform keys).
const (
	KindAWS   = "aws-kms"
	KindGCP   = "gcp-kms"
	KindAzure = "azure-keyvault"
	KindVault = "vault-transit"
)

// httpDo is the one place that talks HTTP: it bounds the answer and never returns the body in an error.
type httpDo struct {
	c *http.Client
}

func newHTTP(c *http.Client) httpDo {
	if c == nil {
		c = &http.Client{Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	}
	return httpDo{c}
}

// do sends the request and returns status and body (at most 1 MiB). A transport failure is ErrUnavailable.
func (h httpDo) do(req *http.Request) (int, []byte, error) {
	resp, err := h.c.Do(req)
	if err != nil {
		if errors.Is(err, context.Canceled) {
			return 0, nil, err
		}
		return 0, nil, fmt.Errorf("%w: the service did not answer", ErrUnavailable)
	}
	defer resp.Body.Close()
	b, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return 0, nil, fmt.Errorf("%w: the answer was cut", ErrUnavailable)
	}
	return resp.StatusCode, b, nil
}

func jsonReq(ctx context.Context, method, url string, body any) (*http.Request, []byte, error) {
	var raw []byte
	if body != nil {
		var err error
		if raw, err = json.Marshal(body); err != nil {
			return nil, nil, err
		}
	}
	req, err := http.NewRequestWithContext(ctx, method, url, bytes.NewReader(raw))
	if err != nil {
		return nil, nil, err
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	return req, raw, nil
}

func unavailable(what string, status int) error {
	return fmt.Errorf("%w: %s (%d)", ErrUnavailable, what, status)
}

func revoked(what string) error { return fmt.Errorf("%w: %s", ErrRevoked, what) }

// ---- the company's key (byok.KMS) ----

// BYOK adapts a Backend to byok.KMS (the signature below is byok.KMS; kept structural so this package does not import byok).
type BYOK struct {
	B Backend
	// Err maps ErrRevoked / ErrUnavailable to the caller's own sentinels (cmd/server passes byok.ErrKeyRevoked).
	Revoked error
}

func (k BYOK) Wrap(ctx context.Context, keyRef string, dek []byte) ([]byte, error) {
	out, err := k.B.Encrypt(ctx, keyRef, dek)
	return out, k.mapErr(err)
}

func (k BYOK) Unwrap(ctx context.Context, keyRef string, wrapped []byte) ([]byte, error) {
	out, err := k.B.Decrypt(ctx, keyRef, wrapped)
	return out, k.mapErr(err)
}

func (k BYOK) mapErr(err error) error {
	if err != nil && k.Revoked != nil && errors.Is(err, ErrRevoked) {
		return k.Revoked
	}
	return err
}

// ---- the platform's key-encryption key (vault.KeyWrapper) ----

// Wrapper is a vault.KeyWrapper over a Backend: data keys are wrapped under one platform key (Ref). Older key references can still
// unwrap (rotation to another key, or another service): list them in Previous as "kind:ref".
type Wrapper struct {
	B        Backend
	Kind     string
	Ref      string
	Previous map[string]Backend // "kind:ref" -> backend able to open what was wrapped under it
}

// NewWrapper builds the wrapper of the platform key ref of the given kind.
func NewWrapper(kind string, b Backend, ref string) *Wrapper {
	return &Wrapper{B: b, Kind: kind, Ref: ref, Previous: map[string]Backend{}}
}

// ID is the key-encryption key id stored next to every wrapped data key.
func (w *Wrapper) ID() string { return "kms:" + w.Kind + ":" + w.Ref }

func (w *Wrapper) Wrap(ctx context.Context, dek []byte) ([]byte, string, error) {
	out, err := w.B.Encrypt(ctx, w.Ref, dek)
	if err != nil {
		return nil, "", err
	}
	return out, w.ID(), nil
}

func (w *Wrapper) Unwrap(ctx context.Context, kekID string, wrapped []byte) ([]byte, error) {
	if kekID == w.ID() {
		return w.B.Decrypt(ctx, w.Ref, wrapped)
	}
	rest, ok := strings.CutPrefix(kekID, "kms:")
	if !ok {
		return nil, fmt.Errorf("kms: %q is not a key service key", kekID)
	}
	b, ok := w.Previous[rest]
	if !ok {
		return nil, fmt.Errorf("kms: unknown key %q", kekID)
	}
	_, ref, _ := strings.Cut(rest, ":")
	return b.Decrypt(ctx, ref, wrapped)
}
