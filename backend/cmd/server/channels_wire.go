package main

import (
	"context"
	"errors"
	"log/slog"
	"os"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/gmailaddon"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/mcpserver"
	"aiworkforce/backend/internal/publicapi"
)

// wireGmail builds the Gmail add-on (internal/gmailaddon). The platform never holds a Gmail credential: the add-on proves
// who the person is with a Google identity token. GMAIL_ADDON=off does not mount it at all.
func wireGmail(log *slog.Logger, cfg config.Config, pg *postgres.Store, authStore auth.Store, ctl *controls.Service, rec *application.Recorder) *gmailaddon.Service {
	if !cfg.VendorIntegrations.Enabled("google_gmail") || envOff("GMAIL_ADDON") {
		log.Info("Gmail add-on disabled")
		return nil
	}
	var st gmailaddon.Store = gmailaddon.NewMemStore()
	if pg != nil {
		st = &gmailaddon.PG{DB: pg}
	}
	svc := &gmailaddon.Service{Store: st, Verifier: &gmailaddon.GoogleVerifier{}, Log: log,
		PublicURL: strings.TrimRight(firstNonEmpty(strings.TrimSpace(os.Getenv("NOTIFY_PUBLIC_URL")), cfg.UIBaseURL), "/"),
		Audit: func(ctx context.Context, org string, e domain.AuditLog) {
			rec.Audit(application.WithOrg(ctx, org), e)
		}}
	if authStore != nil {
		svc.Directory = gmailDirectory{d: slackDirectory{st: authStore}}
	}
	if ctl != nil {
		svc.Controls = func(ctx context.Context, org string) (string, bool) {
			s, err := ctl.State(ctx, org)
			if err != nil {
				return "unknown", false // fail closed
			}
			return s.KillSwitchLevel, s.Mode == controls.ModeReadOnly
		}
	}
	return svc
}

// gmailDirectory maps the verified e-mail of the Google identity token to a member (same source as Slack and the web session).
type gmailDirectory struct{ d slackDirectory }

func (g gmailDirectory) MemberByVerifiedEmail(ctx context.Context, org, email string) (gmailaddon.Member, error) {
	m, err := g.d.MemberByVerifiedEmail(ctx, org, email)
	if err != nil {
		return gmailaddon.Member{}, err
	}
	return gmailaddon.Member{UserID: m.UserID, Email: m.Email, Name: m.Name, Role: m.Role}, nil
}

// pgDB lets the public-API store run both organization-scoped transactions and the hash lookups.
type pgDB struct{ *postgres.Store }

func (p pgDB) Begin(ctx context.Context) (pgx.Tx, error) { return p.Pool().Begin(ctx) }

// wirePublicApps builds the apps of the public API (keys, scopes, OAuth). Without a database they live in memory.
func wirePublicApps(pg *postgres.Store, authStore auth.Store) (*publicapi.Service, publicapi.Directory) {
	var st publicapi.Store = publicapi.NewMemStore()
	if pg != nil {
		st = &publicapi.PG{DB: pgDB{pg}}
	}
	var dir publicapi.Directory
	if authStore != nil {
		dir = publicDirectory{d: slackDirectory{st: authStore}}
	}
	return &publicapi.Service{Store: st}, dir
}

// wireMCPRules keeps the switches of the MCP tools in Postgres (migration 1630), or in memory without a database.
func wireMCPRules(pg *postgres.Store) mcpserver.RuleStore {
	if pg != nil {
		return &mcpserver.PG{DB: pgDB{pg}}
	}
	return mcpserver.NewMemRules()
}

// wireMCPConfirms keeps the destructive-tool codes in Postgres (migration 1631), or in memory without a database.
func wireMCPConfirms(pg *postgres.Store) mcpserver.ConfirmStore {
	if pg != nil {
		return &mcpserver.PGConfirms{DB: pgDB{pg}}
	}
	return nil
}

// wireMCPPending keeps the confirmations on screen of the destructive tools in Postgres (migration 1661), or in memory.
func wireMCPPending(pg *postgres.Store) mcpserver.PendingStore {
	if pg != nil {
		return &mcpserver.PGPending{DB: pgDB{pg}}
	}
	return nil
}

type publicDirectory struct{ d slackDirectory }

func (p publicDirectory) ByVerifiedEmail(ctx context.Context, org, email string) (publicapi.Member, error) {
	m, err := p.d.MemberByVerifiedEmail(ctx, org, email)
	if err != nil {
		return publicapi.Member{}, err
	}
	return publicapi.Member{UserID: m.UserID, Email: m.Email, Role: m.Role}, nil
}

func (p publicDirectory) ByID(ctx context.Context, org, userID string) (publicapi.Member, error) {
	m, err := p.d.Member(ctx, org, userID)
	if err != nil {
		return publicapi.Member{}, errors.New("not a member")
	}
	return publicapi.Member{UserID: m.UserID, Email: m.Email, Role: m.Role}, nil
}

var _ = time.Second

func envOff(name string) bool {
	switch strings.ToLower(strings.TrimSpace(os.Getenv(name))) {
	case "off", "false", "0", "no":
		return true
	}
	return false
}
