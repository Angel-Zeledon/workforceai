package main

import (
	"context"
	"log/slog"
	"os"
	"strings"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/infrastructure/runtime"
	"aiworkforce/backend/internal/integrations"
	"aiworkforce/backend/internal/license"
	"aiworkforce/backend/internal/onprem"
	"aiworkforce/backend/internal/policy"
)

// licenseMgr is the on-premise license of this process (docs/onprem/licencias.md). Hosted installs get a manager in hosted
// mode that never restricts anything. Set once, early in run(), before the plans are wired.
var licenseMgr *license.Manager

// buildDate is the release date of this build (set by the release build: -ldflags "-X main.buildDate=2027-01-31"). It only
// matters for perpetual licenses: builds released after maintenance-until are not covered.
var buildDate string

// initLicense creates the manager and starts the daily check. It performs no network access. In on-premise mode a build
// without vendor keys refuses every license (the doctor says so), it never trusts a key from the environment.
func initLicense(ctx context.Context, log *slog.Logger, pg *postgres.Store) *license.Manager {
	m := &license.Manager{Mode: license.ModeFromEnv(), Log: log, File: strings.TrimSpace(os.Getenv("LICENSE_FILE")),
		InstallID: strings.TrimSpace(os.Getenv("INSTALL_ID"))}
	if bd, err := time.Parse("2006-01-02", strings.TrimSpace(buildDate)); err == nil {
		m.BuildDate = bd
	}
	if m.Mode == license.ModeOnPrem {
		keys, err := license.VendorKeys()
		if err != nil {
			log.Error("vendor license keys of this build are malformed", "err", err)
		}
		if len(keys) == 0 {
			log.Error("this build carries no vendor license key: every license will be refused (see docs/onprem/licencias.md)")
		}
		m.Keys = keys
		if pg != nil {
			ls := postgres.LicenseStore{S: pg}
			m.Store = ls
			m.Witness = ls.NewestAuditTime
			if m.InstallID == "" {
				if id, err := ls.InstallID(ctx); err == nil {
					m.InstallID = id
				}
			}
		} else {
			m.Store = &license.MemStore{}
		}
		m.OnChange = func(old, cur license.Status) {
			log.Warn("license state changed", "from", old.State, "to", cur.State, "read_only", cur.ReadOnly, "days_left", cur.DaysLeft)
		}
	}
	m.Refresh(ctx)
	if m.Mode == license.ModeOnPrem {
		st := m.Status()
		log.Info("on-premise mode", "license_state", st.State, "customer", st.Customer, "edition", st.Edition, "read_only", st.ReadOnly, "offline", onprem.Offline())
		go m.Run(ctx, 24*time.Hour)
	}
	return m
}

// licenseOwnLimits clamps the organization's limits to what the license sells: a license of 500 seats and 20 departments
// is a ceiling no org_limits row can raise. Zero in the license means unlimited and leaves the row alone.
func licenseOwnLimits(m *license.Manager, inner func(ctx context.Context, org string) (policy.OrgLimits, bool, error)) func(context.Context, string) (policy.OrgLimits, bool, error) {
	if m == nil || m.Mode != license.ModeOnPrem {
		return inner
	}
	return func(ctx context.Context, org string) (policy.OrgLimits, bool, error) {
		var own policy.OrgLimits
		var ok bool
		if inner != nil {
			if l, has, err := inner(ctx, org); err == nil {
				own, ok = l, has
			}
		}
		st := m.Status()
		if st.Seats > 0 && (own.Seats == 0 || own.Seats > st.Seats) {
			own.Seats, ok = st.Seats, true
		}
		if st.Departments > 0 && (own.Departments == 0 || own.Departments > st.Departments) {
			own.Departments, ok = st.Departments, true
		}
		return own, ok, nil
	}
}

// wireOnPrem hands the API what the license and offline screens need.
func wireOnPrem(log *slog.Logger, deps *api.Deps, rt *runtime.Client, authStore auth.Store) {
	deps.License = licenseMgr
	deps.LicenseUsage = func(ctx context.Context, org string) (int, int) {
		seats, depts := -1, -1
		if authStore != nil {
			if ms, err := authStore.ListMembers(ctx, org); err == nil {
				seats = len(ms)
			}
		}
		if deps.OrgChart != nil {
			if all, err := deps.OrgChart.Departments(ctx); err == nil {
				depts = len(all)
			}
		}
		return seats, depts
	}
	deps.RuntimeEndpoints = func(ctx context.Context) []onprem.Endpoint {
		c, cancel := context.WithTimeout(ctx, 3*time.Second)
		defer cancel()
		list, _, err := rt.ExternalEndpoints(c)
		if err != nil {
			// The runtime did not answer: say so instead of reporting a clean install.
			return []onprem.Endpoint{{Component: "runtime", Setting: "RUNTIME_URL", Host: "unreachable", External: true,
				Note: "the runtime did not answer: its model endpoints could not be checked"}}
		}
		out := make([]onprem.Endpoint, 0, len(list))
		for _, e := range list {
			out = append(out, onprem.Endpoint{Component: "models", Setting: "runtime:" + e.Provider, Host: e.Host, External: true})
		}
		return out
	}
}

// applyDeploymentMode switches off what only makes sense on our hosted servers when the install is on-premise, and what
// cannot work without internet when it is offline. It runs right after the configuration loads.
func applyDeploymentMode(log *slog.Logger, cfg *config.Config) {
	if !onprem.OnPrem() && !onprem.Offline() {
		return
	}
	if cfg.TrialEnabled {
		log.Warn("TRIAL_ENABLED ignored: trial accounts are a hosted-demo feature, not part of the on-premise product")
		cfg.TrialEnabled = false
	}
	for _, k := range []string{"ONVO_SECRET_KEY", "FREE_PLAN_CAP_USD", "PLANS", "PLAN_SELF_SERVE"} {
		if os.Getenv(k) != "" {
			log.Warn("ignored on-premise: card billing and subscription plans do not exist here (limits come from the license)", "setting", k)
			_ = os.Unsetenv(k)
		}
	}
	if onprem.Offline() {
		onprem.GuardDefaultTransport()
		cfg.VendorIntegrations = integrations.Only() // Slack, Gmail, Google, Microsoft: none can work without internet
		log.Info("OFFLINE_MODE=true: connections outside the private network are refused by this process")
	}
}
