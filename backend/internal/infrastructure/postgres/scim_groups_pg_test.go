package postgres

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/scim"
)

// Integration test of migration 1351 (TEST_DATABASE_URL, see store_rls_test.go): custom SCIM groups and their members
// round trip, the name is unique per organization, an organization sees nothing of another's groups, and deleting a
// group deletes its members.
func TestSCIMGroupStorePostgres(t *testing.T) {
	env := testStore(t)
	st := scim.NewPGStore(env.Store.Pool())
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	ctx := context.Background()
	now := time.Now().UTC().Truncate(time.Microsecond)

	g := scim.CustomGroup{OrgID: "org-a", ID: "g1", ExternalID: "x1", DisplayName: "Finanzas", CreatedAt: now, UpdatedAt: now}
	if err := st.PutGroup(ctx, g); err != nil {
		t.Fatal(err)
	}
	if err := st.PutGroup(ctx, scim.CustomGroup{OrgID: "org-a", ID: "g2", DisplayName: "FINANZAS", CreatedAt: now, UpdatedAt: now}); err == nil {
		t.Fatal("two groups with the same name in one organization")
	}
	if err := st.PutGroup(ctx, scim.CustomGroup{OrgID: "org-b", ID: "g1", DisplayName: "Finanzas", CreatedAt: now, UpdatedAt: now}); err != nil {
		t.Fatalf("the same name in another organization must be fine: %v", err)
	}
	g.Kind, g.Target, g.MappedBy, g.MappedAt = scim.TargetOffice, "d-fin", "boss", now
	if err := st.PutGroup(ctx, g); err != nil {
		t.Fatal(err)
	}
	got, err := st.GetGroup(ctx, "org-a", "g1")
	if err != nil || got.Kind != scim.TargetOffice || got.Target != "d-fin" || got.MappedBy != "boss" || !got.MappedAt.Equal(now) || got.ExternalID != "x1" {
		t.Fatalf("round trip = %+v %v", got, err)
	}
	if byName, err := st.FindGroupByName(ctx, "org-a", "finanzas"); err != nil || byName.ID != "g1" {
		t.Fatalf("by name = %+v %v", byName, err)
	}
	if err := st.PutGroup(ctx, scim.CustomGroup{OrgID: "org-a", ID: "g3", DisplayName: "x", Kind: "bogus", CreatedAt: now, UpdatedAt: now}); err == nil {
		t.Fatal("unknown target kind stored")
	}

	m := scim.GroupMember{OrgID: "org-a", GroupID: "g1", UserID: "ana", Applied: true, Added: true, CreatedAt: now}
	if err := st.PutGroupMember(ctx, m); err != nil {
		t.Fatal(err)
	}
	m.Added = false
	if err := st.PutGroupMember(ctx, m); err != nil { // upsert
		t.Fatal(err)
	}
	ms, err := st.ListGroupMembers(ctx, "org-a", "g1")
	if err != nil || len(ms) != 1 || !ms[0].Applied || ms[0].Added {
		t.Fatalf("members = %+v %v", ms, err)
	}
	if of, _ := st.MembershipsOf(ctx, "org-a", "ana"); len(of) != 1 {
		t.Fatalf("memberships of = %+v", of)
	}
	// a member row cannot point at a group of another organization
	if err := st.PutGroupMember(ctx, scim.GroupMember{OrgID: "org-b", GroupID: "g-nope", UserID: "bob", CreatedAt: now}); err == nil {
		t.Fatal("member of a group that does not exist")
	}
	// isolation
	if _, err := st.GetGroup(ctx, "org-b", "g1"); err != nil {
		t.Fatal(err)
	}
	if gs, _ := st.ListGroups(ctx, "org-b"); len(gs) != 1 || gs[0].Kind != "" {
		t.Fatalf("org-b sees %+v", gs)
	}
	if ms, _ := st.ListGroupMembers(ctx, "org-b", "g1"); len(ms) != 0 {
		t.Fatalf("org-b sees org-a's members: %+v", ms)
	}
	// delete cascades
	if err := st.DeleteGroup(ctx, "org-a", "g1"); err != nil {
		t.Fatal(err)
	}
	if ms, _ := st.ListGroupMembers(ctx, "org-a", "g1"); len(ms) != 0 {
		t.Fatalf("members survived the group: %+v", ms)
	}
	if _, err := st.GetGroup(ctx, "org-a", "g1"); err != scim.ErrNotFound {
		t.Fatalf("deleted group = %v", err)
	}
}
