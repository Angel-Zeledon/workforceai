package application_test

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
)

type brokenSealer struct{}

func (brokenSealer) Enabled() bool { return true }
func (brokenSealer) Seal(context.Context, string, string, []byte) ([]byte, error) {
	return nil, errors.New("seal")
}
func (brokenSealer) Unseal(context.Context, string, string, []byte) ([]byte, error) {
	return nil, errors.New("cannot open")
}

// An organization's own key that cannot be opened must never fall back to the platform's key: the policy still
// says byo_only and carries a credential marked for the provider (empty key), so the runtime refuses it.
func TestUnreadableOwnKeyFailsClosed(t *testing.T) {
	ctx := context.Background()
	st := memory.New()
	org := domain.DemoOrgID
	if err := st.PutLLMCredential(ctx, org, application.LLMCredentialRecord{Provider: "openai", Model: "m", Sealed: []byte("garbage")}); err != nil {
		t.Fatal(err)
	}
	if err := st.PutLLMActive(ctx, org, "openai", "u"); err != nil {
		t.Fatal(err)
	}
	svc := &application.LLMService{Store: st, Sealer: brokenSealer{}, Cfg: application.DefaultConfig()}
	p := svc.Apply(ctx, application.RuntimePolicy{})
	if !p.ByoOnly {
		t.Fatal("ByoOnly must be set so no platform key answers")
	}
	if len(p.ProviderCredentials) != 1 || p.ProviderCredentials[0].Provider != "openai" || p.ProviderCredentials[0].APIKey != "" {
		t.Fatalf("a marked credential with an empty key must be sent: %+v", p.ProviderCredentials)
	}
	if len(p.PreferredProviders) == 0 || p.PreferredProviders[0] != "openai" {
		t.Fatalf("preferred = %v", p.PreferredProviders)
	}
}
