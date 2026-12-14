package config

import (
	"strings"
	"testing"
)

func clearEnv(t *testing.T) {
	t.Helper()
	for _, k := range []string{"AUTH_ENABLED", "JWT_SECRET", "ALLOWED_ORIGINS", "ENABLE_DEMO_RESET", "DATABASE_URL", "TRUSTED_PROXIES", "MIGRATE_DATABASE_URL", "DB_APP_ROLE"} {
		t.Setenv(k, "")
	}
}

func TestDefaultsAreDevFriendlyButSafe(t *testing.T) {
	clearEnv(t)
	c := Load()
	if err := c.Validate(); err != nil {
		t.Fatal(err)
	}
	if c.AuthEnabled || c.EnableDemoReset || len(c.AllowedOrigins) != 0 {
		t.Fatalf("unexpected defaults: %+v", c)
	}
	if c.ReadTimeout <= 0 || c.IdleTimeout <= 0 || c.MaxBodyBytes <= 0 {
		t.Fatalf("timeouts/limits must have defaults: %+v", c)
	}
	if c.DBAppRole != "app_user" {
		t.Fatalf("DBAppRole = %q", c.DBAppRole)
	}
}

func TestAuthRequiresStrongSecret(t *testing.T) {
	clearEnv(t)
	t.Setenv("AUTH_ENABLED", "true")
	t.Setenv("DATABASE_URL", "postgres://x")

	if err := Load().Validate(); err == nil || !strings.Contains(err.Error(), "JWT_SECRET") {
		t.Fatalf("missing secret must fail, got %v", err)
	}
	t.Setenv("JWT_SECRET", strings.Repeat("a", 31))
	if err := Load().Validate(); err == nil {
		t.Fatal("31-byte secret must fail")
	}
	t.Setenv("JWT_SECRET", strings.Repeat("a", 32))
	if err := Load().Validate(); err != nil {
		t.Fatalf("32-byte secret must pass: %v", err)
	}
}

func TestAuthRequiresDatabaseAndRejectsWildcardOrigin(t *testing.T) {
	clearEnv(t)
	t.Setenv("AUTH_ENABLED", "1")
	t.Setenv("JWT_SECRET", strings.Repeat("s", 40))
	if err := Load().Validate(); err == nil || !strings.Contains(err.Error(), "DATABASE_URL") {
		t.Fatalf("auth without DB must fail, got %v", err)
	}
	t.Setenv("DATABASE_URL", "postgres://x")
	t.Setenv("ALLOWED_ORIGINS", "https://app.example.com, *")
	if err := Load().Validate(); err == nil || !strings.Contains(err.Error(), "ALLOWED_ORIGINS") {
		t.Fatalf("wildcard origin with auth must fail, got %v", err)
	}
}

func TestParsing(t *testing.T) {
	clearEnv(t)
	t.Setenv("ALLOWED_ORIGINS", " https://a.com/ ,https://b.com,, ")
	t.Setenv("ENABLE_DEMO_RESET", "true")
	t.Setenv("TRUSTED_PROXIES", "10.0.0.0/8, 192.168.1.1")
	c := Load()
	if err := c.Validate(); err != nil {
		t.Fatal(err)
	}
	if len(c.AllowedOrigins) != 2 || c.AllowedOrigins[0] != "https://a.com" || c.AllowedOrigins[1] != "https://b.com" {
		t.Fatalf("origins = %v", c.AllowedOrigins)
	}
	if !c.EnableDemoReset || len(c.TrustedProxies) != 2 {
		t.Fatalf("cfg = %+v", c)
	}
}

func TestInvalidValuesFailBoot(t *testing.T) {
	clearEnv(t)
	t.Setenv("AUTH_ENABLED", "maybe")
	if err := Load().Validate(); err == nil {
		t.Fatal("invalid AUTH_ENABLED must fail")
	}
	clearEnv(t)
	t.Setenv("TRUSTED_PROXIES", "not-an-ip")
	if err := Load().Validate(); err == nil {
		t.Fatal("invalid TRUSTED_PROXIES must fail")
	}
}

// Owner's decision of 2026-12-13: Slack and Gmail are available by default (each company still installs and enables them
// per department); the other vendor integrations stay off unless VENDOR_INTEGRATIONS turns them on.
func TestVendorIntegrationsDefaultOff(t *testing.T) {
	clearEnv(t)
	t.Setenv("VENDOR_INTEGRATIONS", "")
	c := Load()
	if !c.VendorIntegrations.Enabled("google_gmail") || !c.VendorIntegrations.Enabled("slack") || c.VendorIntegrations.Enabled("github") || !c.VendorIntegrations.Enabled("custom_api") {
		t.Fatalf("default: Slack and Gmail on, other vendors off, the generic API source on: %+v", c.VendorIntegrations.State())
	}
	t.Setenv("VENDOR_INTEGRATIONS", "github,unknown_x")
	c = Load()
	if !c.VendorIntegrations.Enabled("github") || c.VendorIntegrations.Enabled("slack") || len(c.VendorIntegrationsUnknown) != 1 {
		t.Fatalf("list: %+v unknown=%v", c.VendorIntegrations.State(), c.VendorIntegrationsUnknown)
	}
}

func TestCostControlEnv(t *testing.T) {
	clearEnv(t)
	c := Load()
	if c.App.ConfirmThresholdUSD != 1.0 || c.App.RequestBudgetCapUSD != 0 || c.App.AgentBudgetCapUSD != 0 {
		t.Fatalf("defaults: %+v", c.App)
	}
	t.Setenv("REQUEST_BUDGET_CAP_USD", "2.5")
	t.Setenv("AGENT_BUDGET_USD", "10")
	t.Setenv("COST_CONFIRM_THRESHOLD_USD", "0") // 0 disables the confirmation
	t.Setenv("BUDGET_PAUSE_TIMEOUT", "5m")
	c = Load()
	if c.App.RequestBudgetCapUSD != 2.5 || c.App.AgentBudgetCapUSD != 10 || c.App.ConfirmThresholdUSD != 0 || c.App.PauseTimeout.Minutes() != 5 {
		t.Fatalf("env not applied: %+v", c.App)
	}
	t.Setenv("COST_CONFIRM_THRESHOLD_USD", "-3") // invalid: keep the default
	if got := Load().App.ConfirmThresholdUSD; got != 1.0 {
		t.Fatalf("invalid value must keep the default, got %v", got)
	}
}

func TestMaxParallelPerOrg(t *testing.T) {
	t.Setenv("MAX_PARALLEL_PER_ORG", "")
	if got := Load().App.MaxParallelPerOrg; got != 8 {
		t.Fatalf("default = %d, want 8", got)
	}
	t.Setenv("MAX_PARALLEL_PER_ORG", "3")
	if got := Load().App.MaxParallelPerOrg; got != 3 {
		t.Fatalf("env = %d, want 3", got)
	}
	t.Setenv("MAX_PARALLEL_PER_ORG", "0") // invalid values keep the default
	if got := Load().App.MaxParallelPerOrg; got != 8 {
		t.Fatalf("zero = %d, want 8", got)
	}
}

func TestProjectLimitsAndPlanDepth(t *testing.T) {
	c := Load()
	if c.Projects.MaxNodesPerProject != 20000 || c.Projects.MaxChildrenPerGroup != 200 || c.Projects.MaxActiveProjects != 20 || c.App.MaxPlanDepth != 30 {
		t.Fatalf("defaults: %+v depth %d", c.Projects, c.App.MaxPlanDepth)
	}
	t.Setenv("PROJECT_MAX_NODES", "500")
	t.Setenv("PROJECT_MAX_CHILDREN_PER_GROUP", "40")
	t.Setenv("PROJECT_MAX_ACTIVE", "2")
	t.Setenv("PLANNER_CONCURRENCY", "5")
	t.Setenv("MAX_PLAN_DEPTH", "12")
	c = Load()
	if c.Projects.MaxNodesPerProject != 500 || c.Projects.MaxChildrenPerGroup != 40 || c.Projects.MaxActiveProjects != 2 || c.Projects.PlannerConcurrency != 5 || c.App.MaxPlanDepth != 12 {
		t.Fatalf("env: %+v depth %d", c.Projects, c.App.MaxPlanDepth)
	}
}

func TestEmailVerificationNeedsAuthURLAndMail(t *testing.T) {
	clear := func() {
		for _, k := range []string{"AUTH_ENABLED", "JWT_SECRET", "DATABASE_URL", "ALLOWED_ORIGINS", "EMAIL_VERIFICATION", "EMAIL_DEV_LOG", "UI_BASE_URL", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "SMTP_FROM", "SMTP_TLS"} {
			t.Setenv(k, "")
		}
	}
	clear()
	t.Setenv("EMAIL_VERIFICATION", "true")
	if err := Load().Validate(); err == nil {
		t.Fatal("EMAIL_VERIFICATION without auth, URL and SMTP must fail")
	}
	// A complete setup passes.
	clear()
	t.Setenv("AUTH_ENABLED", "true")
	t.Setenv("JWT_SECRET", "0123456789abcdef0123456789abcdef-secret")
	t.Setenv("DATABASE_URL", "postgres://x")
	t.Setenv("ALLOWED_ORIGINS", "https://app.example.com")
	t.Setenv("EMAIL_VERIFICATION", "true")
	t.Setenv("UI_BASE_URL", "https://app.example.com")
	t.Setenv("SMTP_HOST", "smtp.example.com")
	t.Setenv("SMTP_FROM", "AI Workforce OS <no-reply@example.com>")
	t.Setenv("SMTP_USER", "u")
	t.Setenv("SMTP_PASS", "p")
	c := Load()
	if err := c.Validate(); err != nil {
		t.Fatalf("complete setup rejected: %v", err)
	}
	if c.SMTP.TLS != "tls" || c.SMTP.Port != 465 {
		t.Fatalf("defaults: port %d tls %q, want 465/tls", c.SMTP.Port, c.SMTP.TLS)
	}
	t.Setenv("SMTP_PORT", "587")
	t.Setenv("SMTP_TLS", "")
	if got := Load().SMTP.TLS; got != "starttls" {
		t.Fatalf("port 587 must default to starttls, got %q", got)
	}
	// Development: links are logged instead of sent.
	t.Setenv("SMTP_HOST", "")
	t.Setenv("EMAIL_DEV_LOG", "true")
	if err := Load().Validate(); err != nil {
		t.Fatalf("EMAIL_DEV_LOG must not need SMTP: %v", err)
	}
}
