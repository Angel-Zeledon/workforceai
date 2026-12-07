package main

import (
	"context"
	"log/slog"

	"aiworkforce/backend/internal/academy"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/infrastructure/postgres"
)

// wireAcademy builds the training centre (internal/academy): Postgres (migration 840) when there is a database, the
// in-memory store otherwise. The people come from the members of the organization (name on the certificate, Mi
// equipo); without authentication nobody is known and certificates carry a generic name. A question bank that is
// missing or invalid leaves its certification marked as not available instead of stopping the server.
func wireAcademy(log *slog.Logger, pg *postgres.Store, authStore auth.Store) *academy.Service {
	var st academy.Store = academy.NewMemStore()
	if pg != nil {
		st = &postgres.AcademyStore{S: pg}
	}
	cfg := academy.Config{Store: st}
	if authStore != nil {
		cfg.People = func(ctx context.Context, org string) ([]academy.Person, error) {
			ms, err := authStore.ListMembers(ctx, org)
			out := make([]academy.Person, 0, len(ms))
			for _, m := range ms {
				out = append(out, academy.Person{UserID: m.UserID, Name: m.Name, Email: m.Email})
			}
			return out, err
		}
	}
	svc := academy.New(cfg)
	for _, p := range svc.Catalog().Problems {
		log.Warn("academy: a question bank was left out", "problem", p.Error())
	}
	log.Info("academy ready")
	return svc
}
