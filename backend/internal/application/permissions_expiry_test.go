package application_test

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

func exceptionOf(t *testing.T, v application.AgentPermissionsView, cat string) application.CategoryView {
	t.Helper()
	for _, c := range v.Categories {
		if c.Category == cat {
			return c
		}
	}
	t.Fatalf("category %s missing", cat)
	return application.CategoryView{}
}

// "Never ask" expires after 90 days (the organization's period), and an expired exception no longer applies: the level decides.
func TestNeverAskExceptionExpires(t *testing.T) {
	svc, _ := permService(t)
	owner := as("owner-1", "owner")
	if _, err := svc.ChooseLevel(owner, "sales", application.LevelImportant); err != nil {
		t.Fatal(err)
	}
	v, err := svc.SetException(owner, "sales", policy.KindPublish, application.ExceptionInput{Mode: policy.ModeNever})
	if err != nil {
		t.Fatal(err)
	}
	c := exceptionOf(t, v, policy.KindPublish)
	days := c.Exception.ExpiresAt.Sub(time.Now()).Hours() / 24
	if c.ExceptionState != policy.StateActive || days < 89 || days > 91 || c.Effective != policy.ModeNever {
		t.Fatalf("90 days by default: %+v (%.1f days)", c, days)
	}
	// the organization chooses another period; only an administrator
	if _, err := svc.SetExceptionDays(as("lead-1", "member"), 30); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a leader cannot change the period: %v", err)
	}
	if _, err := svc.SetExceptionDays(owner, 3); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("too short: %v", err)
	}
	ov, err := svc.SetExceptionDays(owner, 30)
	if err != nil || ov.ExceptionDays != 30 || ov.NoticeDays != 7 {
		t.Fatalf("30 days: %+v %v", ov, err)
	}
	v, _ = svc.SetException(owner, "sales", policy.KindMessages, application.ExceptionInput{Mode: policy.ModeNever})
	if d := exceptionOf(t, v, policy.KindMessages).Exception.ExpiresAt.Sub(time.Now()).Hours() / 24; d < 29 || d > 31 {
		t.Fatalf("the organization's period applies: %.1f", d)
	}
	// an exception created long ago has ended: it is still listed, it no longer applies
	svc.Now = func() time.Time { return time.Now().Add(-100 * 24 * time.Hour) }
	if _, err := svc.SetException(owner, "sales", policy.KindPublish, application.ExceptionInput{Mode: policy.ModeNever}); err != nil {
		t.Fatal(err)
	}
	svc.Now = nil
	v, _ = svc.View(owner, "sales")
	if c := exceptionOf(t, v, policy.KindPublish); c.ExceptionState != policy.StateExpired || c.Effective == policy.ModeNever {
		t.Fatalf("expired exception must not apply: %+v", c)
	}
	// "always ask" adds supervision: it never expires and needs nobody
	v, _ = svc.SetException(as("lead-1", "member"), "sales", policy.KindMessages, application.ExceptionInput{Mode: policy.ModeAsk})
	if c := exceptionOf(t, v, policy.KindMessages); !c.Exception.ExpiresAt.IsZero() || c.ExceptionState != policy.StateActive || c.Effective != policy.ModeAsk {
		t.Fatalf("ask never expires: %+v", c)
	}
}

// A leader proposes, an independent administrator accepts: the responsible never accepts what raises autonomy.
func TestExceptionRaisingAutonomyNeedsAnIndependentReviewer(t *testing.T) {
	svc, h := permService(t)
	svc.Responsible = func(_ context.Context, _, _ string) string { return "lead-1" }
	owner := as("owner-1", "owner")
	if _, err := svc.ChooseLevel(owner, "sales", application.LevelImportant); err != nil {
		t.Fatal(err)
	}
	lead := as("lead-1", "member")
	v, err := svc.SetException(lead, "sales", policy.KindPublish, application.ExceptionInput{Mode: policy.ModeNever, Source: "approval:ap-1"})
	if err != nil {
		t.Fatal(err)
	}
	if c := exceptionOf(t, v, policy.KindPublish); c.ExceptionState != policy.StateProposed || c.Effective == policy.ModeNever {
		t.Fatalf("a leader only proposes: %+v", c)
	}
	// an administrator who is the responsible cannot accept it either
	svc.Responsible = func(_ context.Context, _, _ string) string { return "admin-1" }
	if _, err := svc.AcceptException(as("admin-1", "admin"), "sales", policy.KindPublish); !errors.Is(err, application.ErrNotIndependent) {
		t.Fatalf("the responsible: %v", err)
	}
	svc.Responsible = func(_ context.Context, _, _ string) string { return "lead-1" }
	if _, err := svc.AcceptException(lead, "sales", policy.KindPublish); !errors.Is(err, application.ErrNotIndependent) {
		t.Fatalf("the proposer without the admin role: %v", err)
	}
	v, err = svc.AcceptException(as("admin-2", "admin"), "sales", policy.KindPublish)
	if err != nil {
		t.Fatal(err)
	}
	c := exceptionOf(t, v, policy.KindPublish)
	if c.ExceptionState != policy.StateActive || c.Effective != policy.ModeNever || c.Exception.AcceptedBy != "admin-2" || c.Exception.ExpiresAt.IsZero() {
		t.Fatalf("accepted: %+v", c)
	}
	if len(h.auditEntries("permissions.exception_accepted")) != 1 || len(h.auditEntries("permissions.refused")) < 2 {
		t.Fatal("acceptance and refusals are audited")
	}
	if _, err := svc.AcceptException(as("admin-2", "admin"), "sales", policy.KindPublish); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("nothing left to accept: %v", err)
	}
}

// The responsible is told 7 days before; renewing asks the independent reviewer, an expired one has to be accepted again.
func TestExceptionRenewalAndNotices(t *testing.T) {
	svc, _ := permService(t)
	svc.Responsible = func(_ context.Context, _, _ string) string { return "lead-1" }
	owner := as("owner-1", "owner")
	lead := as("lead-1", "member")
	_, _ = svc.ChooseLevel(owner, "sales", application.LevelImportant)
	svc.Now = func() time.Time { return time.Now().Add(-84 * 24 * time.Hour) } // ends in 6 days
	if _, err := svc.SetException(owner, "sales", policy.KindPublish, application.ExceptionInput{Mode: policy.ModeNever}); err != nil {
		t.Fatal(err)
	}
	svc.Now = nil
	ns, _ := svc.Notices(owner)
	if len(ns) != 1 || ns[0].State != "expiring" || ns[0].Category != policy.KindPublish {
		t.Fatalf("notice 7 days before: %+v", ns)
	}
	if _, err := svc.RenewException(lead, "sales", policy.KindPublish); err != nil {
		t.Fatal(err)
	}
	ns, _ = svc.Notices(owner)
	if len(ns) != 1 || ns[0].State != "renewal" || ns[0].By != "lead-1" {
		t.Fatalf("the leader asked: %+v", ns)
	}
	v, err := svc.AcceptException(owner, "sales", policy.KindPublish)
	if err != nil || exceptionOf(t, v, policy.KindPublish).Exception.ExpiresAt.Sub(time.Now()).Hours() < 24*89 {
		t.Fatalf("extended from now: %+v %v", v, err)
	}
	if ns, _ = svc.Notices(owner); len(ns) != 0 {
		t.Fatalf("no notice after renewing: %+v", ns)
	}
	// expired: the leader's renewal becomes a proposal again
	svc.Now = func() time.Time { return time.Now().Add(-100 * 24 * time.Hour) }
	_, _ = svc.SetException(owner, "sales", policy.KindMessages, application.ExceptionInput{Mode: policy.ModeNever})
	svc.Now = nil
	if v, err = svc.RenewException(lead, "sales", policy.KindMessages); err != nil || exceptionOf(t, v, policy.KindMessages).ExceptionState != policy.StateProposed {
		t.Fatalf("an expired one needs a new acceptance: %v", err)
	}
	// the owner (independent) renews directly
	if v, err = svc.RenewException(owner, "sales", policy.KindPublish); err != nil || exceptionOf(t, v, policy.KindPublish).ExceptionState != policy.StateActive {
		t.Fatalf("direct renewal: %v", err)
	}
}
