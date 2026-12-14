package main

import (
	"log/slog"
	"os"
	"sync"

	"aiworkforce/backend/internal/byok"
	"aiworkforce/backend/internal/kms"
)

// The production key services (internal/kms): configured by the environment of the deployment, shared by the platform key of the
// vault (PLATFORM_KMS_*) and by the companies' own keys (BYOK).
var (
	kmsOnce     sync.Once
	kmsServices map[string]kms.Backend
)

func kmsBackends(log *slog.Logger) map[string]kms.Backend {
	kmsOnce.Do(func() {
		b, err := kms.Backends(os.Getenv, nil)
		if err != nil {
			log.Error("key services not available: a credential of the environment is not valid", "err", err)
			b = map[string]kms.Backend{}
		}
		kmsServices = b
		if len(b) > 0 {
			log.Info("key services configured", "kinds", kms.Kinds(b))
		}
	})
	return kmsServices
}

// byokServices are the key services a company can point its own key at.
func byokServices(log *slog.Logger) map[string]byok.KMS {
	out := map[string]byok.KMS{}
	for kind, b := range kmsBackends(log) {
		out[kind] = kms.BYOK{B: b, Revoked: byok.ErrKeyRevoked}
	}
	return out
}
