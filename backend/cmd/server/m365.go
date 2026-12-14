package main

import (
	"context"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"strings"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/m365"
	"aiworkforce/backend/internal/sso"
)

// wireM365 builds the Microsoft 365 entry (Teams bot and Office add-ins, docs/runbooks/microsoft-365.md). The registrations in
// Microsoft are the platform's, not each company's: one multi-tenant bot and one add-in application; each company only binds its
// own tenant in Settings. Environment:
//
//	M365=off                    do not mount anything
//	M365_BOT_APP_ID / _SECRET   the Azure Bot registration (application id and a client secret of it)
//	M365_ADDIN_CLIENT_ID        the Entra application the add-ins sign in with (Office SSO); its Application ID URI must be
//	                            api://<host of UI_BASE_URL>/<client id>
//	M365_CARD_KEY               key that signs the buttons of approval cards (default: derived from the bot secret)
//
// Without the registrations the service stays up so the Settings card can say what is missing; every call is refused.
func wireM365(log *slog.Logger, cfg config.Config, pg *postgres.Store, store application.Store, approvals *application.Approvals,
	authStore auth.Store, ctl *controls.Service, rec *application.Recorder, obs *m365.Observer) (*m365.Service, api.M365Config) {
	if s := strings.ToLower(strings.TrimSpace(os.Getenv("M365"))); s == "off" || s == "false" || s == "0" {
		log.Info("Microsoft 365 entry disabled (M365=off)")
		return nil, api.M365Config{}
	}
	appURL := strings.TrimRight(cfg.UIBaseURL, "/")
	mc := api.M365Config{PublicURL: strings.TrimRight(firstNonEmpty(os.Getenv("NOTIFY_PUBLIC_URL"), cfg.UIBaseURL), "/"), AppURL: appURL,
		BotAppID: strings.TrimSpace(os.Getenv("M365_BOT_APP_ID")), AddinClientID: strings.TrimSpace(os.Getenv("M365_ADDIN_CLIENT_ID"))}
	secret := os.Getenv("M365_BOT_APP_SECRET")
	key := []byte(os.Getenv("M365_CARD_KEY"))
	if len(key) == 0 {
		if secret != "" {
			m := hmac.New(sha256.New, []byte(secret))
			m.Write([]byte("m365-card-key"))
			key = m.Sum(nil)
		} else {
			key = make([]byte, 32)
			_, _ = rand.Read(key) // no registration yet: nobody can press a card anyway
		}
	}
	var st m365.Store = m365.NewMemStore()
	if pg != nil {
		st = &m365.PG{DB: pg}
	}
	pc := m365.PackageConfig{AppURL: appURL, AddinClientID: mc.AddinClientID}
	svc := &m365.Service{Store: st, Log: log, CardKey: key, AppURL: appURL,
		Verifier:  &m365.Verifier{Keys: &m365.Keys{HC: sso.NewSafeClient()}, BotAppID: mc.BotAppID, AddinAudiences: pc.AddinAudiences()},
		Connector: &m365.Connector{HC: &http.Client{Timeout: 20 * time.Second}, AppID: mc.BotAppID, AppSecret: secret},
		Approvals: m365ApprovalsAdapter{Approvals: approvals, Store: store},
		AgentName: func(ctx context.Context, org, id string) string {
			if a, err := store.GetAgent(ctx, org, id); err == nil {
				return a.Name
			}
			return ""
		},
		Audit: func(ctx context.Context, org string, e domain.AuditLog) { rec.Audit(application.WithOrg(ctx, org), e) },
	}
	if authStore != nil {
		svc.Directory = m365Directory{st: authStore}
		svc.OrgName = func(ctx context.Context, org string) string { n, _ := authStore.OrgName(ctx, org); return n }
	}
	if ctl != nil {
		svc.Controls = func(ctx context.Context, org string) (string, bool) {
			s, err := ctl.State(ctx, org)
			if err != nil {
				return "unknown", false // fail closed: approvals from Teams are refused when the state cannot be read
			}
			return s.KillSwitchLevel, s.Mode == controls.ModeReadOnly
		}
	}
	obs.Bind(svc)
	if mc.BotAppID == "" || secret == "" {
		log.Info("Microsoft 365: the Teams bot is not registered yet (M365_BOT_APP_ID / M365_BOT_APP_SECRET)")
	}
	if mc.AddinClientID == "" {
		log.Info("Microsoft 365: the Office add-ins are not registered yet (M365_ADDIN_CLIENT_ID)")
	}
	return svc, mc
}

// m365Directory maps platform users with the same source of truth as the web session: the membership read now.
type m365Directory struct{ st auth.Store }

func (d m365Directory) Member(ctx context.Context, org, userID string) (m365.Member, error) {
	m, err := d.st.GetMembership(ctx, org, userID)
	if err != nil {
		return m365.Member{}, m365.ErrNotFound
	}
	u, err := d.st.UserByID(ctx, userID)
	if err != nil {
		return m365.Member{}, m365.ErrNotFound
	}
	if !u.TrialExpiresAt.IsZero() && time.Now().After(u.TrialExpiresAt) {
		return m365.Member{}, m365.ErrNotFound
	}
	return m365.Member{UserID: u.ID, Email: u.Email, Name: u.Name, Role: string(m.Role)}, nil
}

func (d m365Directory) MemberByVerifiedEmail(ctx context.Context, org, email string) (m365.Member, error) {
	u, err := d.st.UserByEmail(ctx, strings.ToLower(strings.TrimSpace(email)))
	if err != nil {
		if errors.Is(err, auth.ErrNotFound) {
			return m365.Member{}, m365.ErrNotFound
		}
		return m365.Member{}, err
	}
	if u.VerifiedAt.IsZero() {
		return m365.Member{}, m365.ErrNotFound // an address nobody proved on the platform never maps
	}
	return d.Member(ctx, org, u.ID)
}

// m365ApprovalsAdapter applies a Teams decision with the person's own id and CURRENT role: every rule of the web applies (required
// role, double approval with distinct people, no self-approval, agents never decide).
type m365ApprovalsAdapter struct {
	Approvals *application.Approvals
	Store     application.Store
}

func (a m365ApprovalsAdapter) Get(ctx context.Context, org, id string) (domain.Approval, error) {
	return a.Store.GetApproval(ctx, org, id)
}

func (a m365ApprovalsAdapter) Pending(ctx context.Context, org string) ([]domain.Approval, error) {
	return a.Store.ListApprovals(ctx, org, string(domain.ApprovalPending))
}

func (a m365ApprovalsAdapter) Policy() application.ApproverPolicy { return a.Approvals.Policy() }

func (a m365ApprovalsAdapter) Decide(ctx context.Context, org, id, decision, note string, by m365.Member) (domain.Approval, error) {
	// Never let an empty role fall back to the demo default (owner) of application.ActorRoleFrom.
	if by.UserID == "" || !auth.Role(by.Role).Valid() {
		return domain.Approval{}, fmt.Errorf("%w: no mapped user or role", domain.ErrForbidden)
	}
	ctx = application.WithOrg(ctx, org)
	ctx = application.WithActor(ctx, by.UserID)
	ctx = application.WithActorRole(ctx, by.Role)
	ctx = application.WithChannel(ctx, "teams")
	return a.Approvals.Decide(ctx, id, decision, note)
}
