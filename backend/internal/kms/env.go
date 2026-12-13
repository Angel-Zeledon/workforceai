package kms

import (
	"context"
	"fmt"
	"os"
	"sort"
	"strings"
)

// Environment of a deployment. A service is available when its credentials are set:
//
//	AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY[, AWS_SESSION_TOKEN]        aws-kms
//	GCP_KMS_SERVICE_ACCOUNT_JSON | GCP_KMS_SERVICE_ACCOUNT_FILE          gcp-kms
//	AZURE_TENANT_ID, AZURE_CLIENT_ID, AZURE_CLIENT_SECRET                azure-keyvault
//	VAULT_ADDR, VAULT_TOKEN | VAULT_TOKEN_FILE[, VAULT_NAMESPACE]        vault-transit
//
// The platform's own key-encryption key (instead of CONNECTIONS_KEK):
//
//	PLATFORM_KMS_KIND=aws-kms|gcp-kms|azure-keyvault|vault-transit, PLATFORM_KMS_KEY=<key reference>
//	PLATFORM_KMS_PREVIOUS=kind:ref,kind:ref   keys that wrapped data before a rotation (they only unwrap)
//
// The companies' keys (BYOK) are not here: each company stores its own key reference.

// Getenv reads one variable (os.Getenv in production).
type Getenv func(string) string

// Backends returns the services configured in the environment, by kind.
func Backends(get Getenv, readFile func(string) ([]byte, error)) (map[string]Backend, error) {
	if readFile == nil {
		readFile = os.ReadFile
	}
	v := func(k string) string { return strings.TrimSpace(get(k)) }
	out := map[string]Backend{}
	if id, secret := v("AWS_ACCESS_KEY_ID"), v("AWS_SECRET_ACCESS_KEY"); id != "" && secret != "" {
		c := AWSCreds{AccessKeyID: id, SecretAccessKey: secret, SessionToken: v("AWS_SESSION_TOKEN")}
		out[KindAWS] = &AWS{Creds: func(context.Context) (AWSCreds, error) { return c, nil }}
	}
	sa := []byte(v("GCP_KMS_SERVICE_ACCOUNT_JSON"))
	if f := v("GCP_KMS_SERVICE_ACCOUNT_FILE"); len(sa) == 0 && f != "" {
		b, err := readFile(f)
		if err != nil {
			return nil, fmt.Errorf("kms: the Google service account file cannot be read: %w", err)
		}
		sa = b
	}
	if len(sa) > 0 {
		tok, err := ServiceAccountToken(sa, "https://www.googleapis.com/auth/cloudkms", "", nil)
		if err != nil {
			return nil, err
		}
		out[KindGCP] = &GCP{Token: tok}
	}
	if t, c, s := v("AZURE_TENANT_ID"), v("AZURE_CLIENT_ID"), v("AZURE_CLIENT_SECRET"); t != "" && c != "" && s != "" {
		out[KindAzure] = &Azure{Token: AzureClientCredentials(t, c, s, "", nil)}
	}
	if addr := v("VAULT_ADDR"); addr != "" {
		token := v("VAULT_TOKEN")
		file := v("VAULT_TOKEN_FILE")
		if token != "" || file != "" {
			out[KindVault] = &VaultTransit{Addr: addr, Namespace: v("VAULT_NAMESPACE"), Token: func(context.Context) (string, error) {
				if file == "" { // a file is re-read each time: the agent that renews the token rewrites it
					return token, nil
				}
				b, err := readFile(file)
				return strings.TrimSpace(string(b)), err
			}}
		}
	}
	return out, nil
}

// Kinds lists the kinds of a set of backends, sorted.
func Kinds(b map[string]Backend) []string {
	out := make([]string, 0, len(b))
	for k := range b {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// PlatformWrapper builds the vault's key wrapper from PLATFORM_KMS_*; (nil, nil) when it is not configured.
func PlatformWrapper(get Getenv, backends map[string]Backend) (*Wrapper, error) {
	kind, ref := strings.TrimSpace(get("PLATFORM_KMS_KIND")), strings.TrimSpace(get("PLATFORM_KMS_KEY"))
	if kind == "" && ref == "" {
		return nil, nil
	}
	b, ok := backends[kind]
	if !ok || ref == "" {
		return nil, fmt.Errorf("kms: PLATFORM_KMS_KIND %q has no credentials in this environment, or PLATFORM_KMS_KEY is empty", kind)
	}
	w := NewWrapper(kind, b, ref)
	for _, p := range strings.Split(get("PLATFORM_KMS_PREVIOUS"), ",") {
		p = strings.TrimSpace(p)
		if p == "" {
			continue
		}
		k, _, ok := strings.Cut(p, ":")
		pb, have := backends[k]
		if !ok || !have {
			return nil, fmt.Errorf("kms: PLATFORM_KMS_PREVIOUS names a service without credentials: %q", k)
		}
		w.Previous[p] = pb
	}
	return w, nil
}
