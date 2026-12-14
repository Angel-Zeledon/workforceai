package main

import (
	"context"
	"log/slog"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/calendar"
	"aiworkforce/backend/internal/connections/customapi"
	"aiworkforce/backend/internal/connections/database"
	"aiworkforce/backend/internal/connections/warehouse"
	"aiworkforce/backend/internal/connections/drive"
	"aiworkforce/backend/internal/connections/github"
	"aiworkforce/backend/internal/connections/gmail"
	"aiworkforce/backend/internal/connections/linkedin"
	"aiworkforce/backend/internal/connections/mcp"
	"aiworkforce/backend/internal/connections/slack"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/gateway"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/kms"
	"aiworkforce/backend/internal/sanitize"
	"aiworkforce/backend/internal/vault"
)

type connWiring struct {
	conns *connections.Service
	ctl   *controls.Service
	gw    *gateway.Gateway
	sus   *sanitize.Suspects // known secret values, redacted from anything an agent reads
	vault *vault.Vault       // envelope encryption (also seals the organizations' own model keys)
}

// wireConnections builds the vault, connections service, controls, Tool
// Gateway and plugs them into the orchestrator. Without CONNECTIONS_KEK the
// vault stays disabled (fail closed for live credentials) while simulated
// connections keep working.
func wireConnections(ctx context.Context, cfg config.Config, log *slog.Logger, pg *postgres.Store, authStore auth.Store,
	rec *application.Recorder, orch *application.Orchestrator) (connWiring, error) {

	var cstore connections.Store
	var kstore controls.Store
	var vrepo vault.Repo
	var orgIDs func(context.Context) []string
	if pg != nil {
		cs := &postgres.ConnStore{S: pg, ExtraOrgs: []string{cfg.App.OrgID}}
		cstore, kstore, vrepo = cs, cs, &postgres.VaultRepo{S: pg}
		orgIDs = func(ctx context.Context) []string {
			ids, _ := pg.ListOrgIDs(ctx)
			return append(ids, cfg.App.OrgID)
		}
	} else {
		cstore, kstore, vrepo = connections.NewMemStore(), controls.NewMemStore(), vault.NewMemRepo()
		orgIDs = func(context.Context) []string { return []string{cfg.App.OrgID} }
	}

	var kw vault.KeyWrapper
	if w, err := kms.PlatformWrapper(os.Getenv, kmsBackends(log)); err != nil {
		return connWiring{}, err
	} else if w != nil {
		// The platform key lives in a key service (AWS KMS, Google Cloud KMS, Azure Key Vault, Vault Transit), not in the environment.
		kw = w
		log.Info("the vault's key-encryption key is in a key service", "kind", w.Kind)
	} else if cfg.ConnectionsKEK != "" {
		w, err := vault.NewEnvKeyWrapper(cfg.ConnectionsKEK, cfg.ConnectionsKEKPrevious)
		if err != nil {
			return connWiring{}, err
		}
		kw = w
		if cfg.AppEnv == "production" {
			log.Warn("CONNECTIONS_KEK is read from the environment in production: prefer a KMS-backed KeyWrapper and back the key up separately from the database")
		}
	} else {
		log.Warn("CONNECTIONS_KEK not set: live connections are disabled (simulated connections still work)")
	}
	sus := sanitize.NewSuspects()
	sus.Add(cfg.GoogleClientSecret)
	v := vault.New(vrepo, kw)
	v.Suspects = sus

	audit := func(ctx context.Context, org, actor, action, entity, id string, details map[string]any) {
		rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: entity, EntityID: id, Details: details})
	}
	emit := func(ctx context.Context, org, typ string, payload map[string]any) {
		rec.Emit(application.WithOrg(ctx, org), application.Action{Type: typ, Entity: "connection", Payload: payload, SkipAudit: true})
	}

	gm, err := gmail.New(gmail.Config{})
	if err != nil {
		return connWiring{}, err
	}
	cal, err := calendar.New(calendar.Config{})
	if err != nil {
		return connWiring{}, err
	}
	drv, err := drive.New(drive.Config{})
	if err != nil {
		return connWiring{}, err
	}
	gh, err := github.New(github.Config{APIBase: os.Getenv("GITHUB_API_URL")}) // empty = api.github.com
	if err != nil {
		return connWiring{}, err
	}
	sl, err := slack.New(slack.Config{})
	if err != nil {
		return connWiring{}, err
	}
	li, err := linkedin.New(linkedin.Config{})
	if err != nil {
		return connWiring{}, err
	}
	capi, err := customapi.New()
	if err != nil {
		return connWiring{}, err
	}
	mcpsrc, err := mcp.New() // MCP servers: same network guard as the generic API source (SourceTransport)
	if err != nil {
		return connWiring{}, err
	}
	dbAllowPrivate, _ := strconv.ParseBool(strings.TrimSpace(os.Getenv("DATABASE_ALLOW_PRIVATE")))
	if dbAllowPrivate {
		log.Warn("DATABASE_ALLOW_PRIVATE=true: read-only database sources may reach private addresses (only for self-hosted installs on a trusted network)")
	}
	dbsrc, err := database.New(dbAllowPrivate) // read-only database sources (docs/architecture/database-sources.md)
	if err != nil {
		return connWiring{}, err
	}
	providers := map[string]connections.Provider{"google_gmail": gm, "google_calendar": cal, "google_drive": drv, "github": gh, "slack": sl, "linkedin": li,
		connections.SourceProvider: capi, connections.DatabaseProvider: dbsrc, connections.MCPProvider: mcpsrc}
	// Cloud data warehouses, read only (docs/architecture/data-warehouse-sources.md): one provider per warehouse.
	for _, kind := range []string{warehouse.Snowflake, warehouse.BigQuery, warehouse.Databricks} {
		wh, err := warehouse.New(kind)
		if err != nil {
			return connWiring{}, err
		}
		providers[kind] = wh
	}
	if st := cfg.VendorIntegrations.State(); st.Enabled {
		log.Info("VENDOR_INTEGRATIONS: vendor-specific connectors enabled", "providers", st.Providers)
	} else {
		log.Info("VENDOR_INTEGRATIONS off: only generic imports (API source, link imports) are offered; vendor connectors, Slack and Gmail are disabled")
	}
	if len(cfg.VendorIntegrationsUnknown) > 0 {
		log.Warn("VENDOR_INTEGRATIONS lists unknown provider ids (ignored)", "ids", cfg.VendorIntegrationsUnknown)
	}
	allowPrivate, _ := strconv.ParseBool(strings.TrimSpace(os.Getenv("CUSTOM_API_ALLOW_PRIVATE")))
	if allowPrivate {
		log.Warn("CUSTOM_API_ALLOW_PRIVATE=true: generic API sources may reach private addresses (only for self-hosted installs on a trusted network)")
	}
	apps := map[string]connections.OAuthApp{}
	if cfg.LinkedInClientID != "" && cfg.LinkedInClientSecret != "" {
		apps["linkedin"] = connections.OAuthApp{ClientID: cfg.LinkedInClientID, ClientSecret: cfg.LinkedInClientSecret, RedirectURL: cfg.OAuthRedirectURL}
	} else {
		log.Info("LINKEDIN_OAUTH_CLIENT_ID/SECRET not set: live LinkedIn is unavailable; simulated connections work")
	}
	if cfg.GoogleClientID != "" && cfg.GoogleClientSecret != "" {
		// One Google OAuth client serves every Google adapter; each connection
		// still asks only for the scopes of its own capabilities.
		google := connections.OAuthApp{ClientID: cfg.GoogleClientID, ClientSecret: cfg.GoogleClientSecret, RedirectURL: cfg.OAuthRedirectURL}
		for _, id := range []string{"google_gmail", "google_calendar", "google_drive"} {
			apps[id] = google
		}
	} else {
		log.Info("GOOGLE_OAUTH_CLIENT_ID/SECRET not set: Google OAuth (Gmail, Calendar, Drive) is unavailable (bring your own OAuth app); simulated connections work")
	}
	// meetings: Google Calendar / Microsoft 365 for the Meetings screen (cmd/server/meetings.go)
	if err := addMeetingCalendarProviders(log, providers, apps, cfg.OAuthRedirectURL); err != nil {
		return connWiring{}, err
	}
	adminCount := func(ctx context.Context, org string) int {
		if authStore == nil {
			return 1
		}
		ms, err := authStore.ListMembers(ctx, org)
		if err != nil {
			return 2 // cannot tell: assume more than one admin (the safer side)
		}
		n := 0
		for _, m := range ms {
			if m.Role == auth.RoleOwner || m.Role == auth.RoleAdmin {
				n++
			}
		}
		return n
	}
	cs, err := connections.NewService(connections.Config{Store: cstore, Vault: v, Apps: apps, Suspects: sus,
		Providers: providers, Audit: audit, Emit: emit, AdminCount: adminCount, UIBase: cfg.UIBaseURL, RedirectURL: cfg.OAuthRedirectURL,
		SourceTransport: customapi.Transport(allowPrivate), ProviderEnabled: cfg.VendorIntegrations.Enabled,
		IsMember: func(c context.Context, org, userID string) bool { // a person who left never has their own login used
			if authStore == nil {
				return true
			}
			_, err := authStore.GetMembership(c, org, userID)
			return err == nil
		}})
	if err != nil {
		return connWiring{}, err
	}
	ctl := controls.New(kstore, controls.AuditFunc(audit), controls.EmitFunc(emit))
	ctl.Counters = counterStore(pg) // anomaly windows survive restarts (Postgres)
	gw := gateway.New(cs, ctl, sus, log)
	gw.Audit, gw.Emit, gw.HoldSeconds, gw.OrgIDs = audit, emit, cfg.EmailHoldSeconds, orgIDs
	gw.OutboundLabel = aiLabel.Outbound // «generated with AI» legend on what an agent sends out (company setting)
	gw.RequestOffice = orch.OfficeOfRequest // a call without the office of its request in its context gets it from the request
	if pg != nil {
		// Durable at-most-once of approved actions (migration 350): the same
		// approval never runs twice, across restarts, the outbox and the task.
		gw.Executions = pg
	}
	cs.OnRevoke = func(ctx context.Context, org, id, reason string) { gw.CancelHoldsFor(ctx, org, id, reason) }
	ctl.Hooks = controls.Hooks{OnKillSwitch: gw.OnKillSwitch, OnRelease: gw.OnRelease}
	orch.SetConnections(gateway.Guard{G: gw}, gw, gw)
	go gw.Run(ctx, 5*time.Second)

	// SIGHUP re-reads KILL_SWITCH from the environment (redundant path when the UI/API do not answer).
	hup := make(chan os.Signal, 1)
	signal.Notify(hup, syscall.SIGHUP)
	go func() {
		for {
			select {
			case <-ctx.Done():
				return
			case <-hup:
				log.Warn("SIGHUP: KILL_SWITCH reloaded", "level", ctl.ReloadEnv())
			}
		}
	}()
	if lvl := ctl.ReloadEnv(); lvl != controls.LevelNone {
		log.Warn("KILL_SWITCH is set in the environment: nothing will run until it is unset and the process is reloaded", "level", lvl)
	}
	return connWiring{conns: cs, ctl: ctl, gw: gw, sus: sus, vault: v}, nil
}
