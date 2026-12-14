package main

import (
	"context"
	"log/slog"
	"os"
	"strings"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/docindex"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/extdocs"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/vault"
)

// wireExtDocs installs the company's Microsoft 365 (SharePoint, OneDrive) and Google Drive read where they live
// (internal/extdocs, migration 1070): the credentials are sealed with the vault, the text is split and embedded
// with the passage index's own rules (data policy, budget, daily cap), the person's address comes from the accounts,
// and fs.search adds the passages the person may open at the source. A round runs in the background for every
// connected company.
func wireExtDocs(ctx context.Context, log *slog.Logger, pg *postgres.Store, authStore auth.Store, v *vault.Vault, doc *docindex.Service,
	dsvc *drive.Service, store application.Store, rec *application.Recorder, deps *api.Deps, uiBase string) {
	var st extdocs.Store = extdocs.NewMemStore()
	if pg != nil {
		st = &extdocs.PgStore{DB: pg}
	}
	cfg := extdocs.ServiceConfig{Store: st, Log: log,
		Seal: func(c context.Context, org, purpose string, plain []byte) ([]byte, error) {
			if !v.Enabled() {
				return nil, extdocs.ErrUnavailable // no key to seal with: nothing is saved
			}
			return v.Seal(c, org, purpose, plain)
		},
		Unseal: func(c context.Context, org, purpose string, sealed []byte) ([]byte, error) {
			return v.Unseal(c, org, purpose, sealed)
		},
	}
	if us, ok := st.(extdocs.UserStore); ok { // people's own accounts: each person's permissions enforced by the source itself
		cfg.Users = us
		api := strings.TrimRight(os.Getenv("PUBLIC_API_URL"), "/")
		if api == "" {
			api = strings.TrimRight(uiBase, "/") + "/api/v1"
		}
		if strings.HasPrefix(api, "/") {
			api = "http://localhost:8080/api/v1"
		}
		cfg.RedirectURL = api + "/extdocs/oauth/callback"
		cfg.AppURL = strings.TrimRight(uiBase, "/")
		if cfg.AppURL == "" {
			cfg.AppURL = "http://localhost:3000"
		}
		if authStore != nil {
			cfg.IsMember = func(c context.Context, org, userID string) bool {
				_, err := authStore.GetMembership(c, org, userID)
				return err == nil
			}
		}
	}
	if doc != nil {
		cfg.Embed, cfg.EmbedQuery = doc.EmbedTexts, doc.EmbedQueryTexts
	}
	if authStore != nil {
		cfg.PersonEmail = func(c context.Context, _, userID string) (string, error) {
			u, err := authStore.UserByID(c, userID)
			if err != nil {
				return "", err
			}
			return u.Email, nil
		}
	}
	if l, ok := store.(application.OrgLister); ok {
		cfg.Orgs = l.ListOrgIDs
	}
	if rec != nil {
		cfg.Audit = func(c context.Context, org, actor, action string, d map[string]any) {
			rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: "extdocs", EntityID: org, Details: d})
		}
	}
	svc := extdocs.New(cfg)
	svc.Start(ctx)
	if dsvc != nil {
		dsvc.SetExternal(svc)
	}
	deps.ExtDocs = svc
}
