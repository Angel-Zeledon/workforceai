package auth

import (
	"context"
	"errors"
	"testing"
)

// An invitation carries the kind of person; the kind is recorded before the membership exists; legacy invitations stay employee.
func TestInvitationCarriesTheKind(t *testing.T) {
	e := newEnv(t)
	owner := e.register(t, "owner@example.com", "acme")
	op := e.principal(t, owner)
	var provisioned []Invitation
	var memberWhenProvisioned error
	failProvision := false
	e.svc.SetKindHooks(
		func(_ context.Context, _, sponsor string) string {
			if sponsor == "contractor-sponsor" {
				return "Quien responde por la persona tiene que ser un empleado."
			}
			return ""
		},
		func(ctx context.Context, org, user string, role Role, inv Invitation) error {
			_, memberWhenProvisioned = e.store.GetMembership(ctx, org, user)
			if failProvision {
				return errors.New("no se pudo")
			}
			provisioned = append(provisioned, inv)
			return nil
		})
	end := e.clock.Now().AddDate(0, 0, 30).Format("2006-01-02")

	// server-side validation
	bad := []struct {
		name string
		in   InviteInput
	}{
		{"unknown kind", InviteInput{Email: "a@example.com", Role: RoleMember, Kind: "vip"}},
		{"no sponsor", InviteInput{Email: "a@example.com", Role: RoleMember, Kind: KindContractor, EndsAt: end}},
		{"no end", InviteInput{Email: "a@example.com", Role: RoleMember, Kind: KindExternal, SponsorID: op.UserID}},
		{"end in the past", InviteInput{Email: "a@example.com", Role: RoleMember, Kind: KindExternal, SponsorID: op.UserID, EndsAt: "2020-01-01"}},
		{"end too far", InviteInput{Email: "a@example.com", Role: RoleMember, Kind: KindExternal, SponsorID: op.UserID, EndsAt: e.clock.Now().AddDate(2, 0, 0).Format("2006-01-02")}},
		{"end not a date", InviteInput{Email: "a@example.com", Role: RoleMember, Kind: KindExternal, SponsorID: op.UserID, EndsAt: "pronto"}},
		{"sponsor refused", InviteInput{Email: "a@example.com", Role: RoleMember, Kind: KindExternal, SponsorID: "contractor-sponsor", EndsAt: end}},
		{"admin cannot be a guest", InviteInput{Email: "a@example.com", Role: RoleAdmin, Kind: KindContractor, SponsorID: op.UserID, EndsAt: end}},
	}
	for _, c := range bad {
		if _, err := e.svc.Invite(bg, op, c.in); !errors.Is(err, ErrValidation) {
			t.Errorf("%s: got %v, want a validation error", c.name, err)
		}
	}

	// a legacy invitation (no kind) means employee and never touches the kind
	legacy, err := e.svc.CreateInvitation(bg, op, "old@example.com", RoleMember)
	if err != nil || legacy.Kind != KindEmployee && legacy.Kind != "" {
		t.Fatalf("legacy: %+v %v", legacy, err)
	}
	if _, err := e.svc.AcceptInvitation(bg, AcceptInput{Token: legacy.Token, Name: "Vieja", Password: goodPW}, ClientMeta{}); err != nil || len(provisioned) != 0 {
		t.Fatalf("legacy accept: %v provisioned=%d", err, len(provisioned))
	}

	// an auditor: the kind is recorded first, the membership is born read-only
	inv, err := e.svc.Invite(bg, op, InviteInput{Email: "aud@example.com", Role: RoleMember, Kind: KindAuditor, SponsorID: op.UserID, Company: "Auditores SA", EndsAt: end})
	if err != nil || inv.Kind != KindAuditor || inv.SponsorID != op.UserID || inv.EndsAt == nil || inv.Company != "Auditores SA" {
		t.Fatalf("invite: %+v %v", inv, err)
	}
	s, err := e.svc.AcceptInvitation(bg, AcceptInput{Token: inv.Token, Name: "Aud", Password: goodPW}, ClientMeta{})
	if err != nil || s.Role != RoleViewer {
		t.Fatalf("accept: %+v %v", s, err)
	}
	if !errors.Is(memberWhenProvisioned, ErrNotFound) {
		t.Fatalf("the kind must be recorded before the membership exists, got %v", memberWhenProvisioned)
	}
	if len(provisioned) != 1 || provisioned[0].Kind != KindAuditor || provisioned[0].SponsorID != op.UserID {
		t.Fatalf("provisioned: %+v", provisioned)
	}

	// if the kind cannot be recorded, nobody joins
	failProvision = true
	inv2, err := e.svc.Invite(bg, op, InviteInput{Email: "con@example.com", Role: RoleMember, Kind: KindContractor, SponsorID: op.UserID, EndsAt: end})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := e.svc.AcceptInvitation(bg, AcceptInput{Token: inv2.Token, Name: "Con", Password: goodPW}, ClientMeta{}); err == nil {
		t.Fatal("accepting without recording the kind must fail")
	}
	if u, err := e.store.UserByEmail(bg, "con@example.com"); err == nil {
		if _, err := e.store.GetMembership(bg, owner.OrgID, u.ID); err == nil {
			t.Fatal("the person joined without their kind")
		}
	}
}
