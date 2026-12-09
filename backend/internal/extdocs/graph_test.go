package extdocs

import (
	"context"
	"errors"
	"slices"
	"strings"
	"testing"
)

func gItem(id, ctag string) string {
	return `{"id":"` + id + `","name":"` + id + `.txt","webUrl":"https://contoso.sharepoint.com/` + id + `","cTag":"` + ctag + `","size":50,` +
		`"lastModifiedDateTime":"2026-12-01T10:00:00Z","file":{"mimeType":"text/plain"},"parentReference":{"id":"root"}}`
}

func gUser(email string) string {
	return `{"roles":["read"],"grantedToV2":{"user":{"id":"id-` + email + `","email":"` + email + `"}}}`
}

func gGroup(id string) string {
	return `{"roles":["write"],"grantedToV2":{"group":{"id":"` + id + `"}}}`
}

const (
	gOrgLink  = `{"roles":["read"],"link":{"scope":"organization"}}`
	gAnonLink = `{"roles":["read"],"link":{"scope":"anonymous"}}`
	gSiteGrp  = `{"roles":["read"],"grantedToV2":{"siteGroup":{"id":"3","displayName":"Members"}}}`
)

func list(items ...string) string { return "[" + strings.Join(items, ",") + "]" }

func TestGraphWrongSecretIsAPlainRefusal(t *testing.T) {
	f := newFakeGraph(t)
	g := f.connector()
	g.ClientSecret = "nope"
	err := g.Check(context.Background())
	if !errors.Is(err, ErrAuth) {
		t.Fatalf("a wrong secret is an auth refusal: %v", err)
	}
	if strings.Contains(err.Error(), "AADSTS") {
		t.Fatalf("provider text must not travel: %v", err)
	}
}

func TestGraphScopesFindTheDrivesOfTheSites(t *testing.T) {
	f := newFakeGraph(t)
	g := f.connector()
	g.DriveIDs = []string{"onedrive-9"}
	got, err := g.Scopes(context.Background())
	if err != nil || !slices.Equal(got, []string{"onedrive-9", "d1"}) {
		t.Fatalf("scopes: %v %v", got, err)
	}
}

func TestGraphDeltaFollowsPagesAndReadsPermissionsAndLabels(t *testing.T) {
	f := newFakeGraph(t)
	f.setDelta("", `{"value":[`+gItem("a", "c1")+`,{"id":"fold","name":"Docs","folder":{"childCount":1},"parentReference":{"id":"root"}}],"@odata.nextLink":"BASE/drives/d1/root/delta?token=&page=1"}`,
		`{"value":[`+gItem("b", "c1")+`],"@odata.deltaLink":"BASE/drives/d1/root/delta?token=r2"}`)
	f.setPerms("a", list(gUser("ana@contoso.com"), gGroup("G-fin")))
	f.setPerms("b", list(gOrgLink, gAnonLink, gSiteGrp))
	f.labels["b"] = `[{"sensitivityLabelId":"LBL-CONF","assignmentMethod":"standard"}]`
	g := f.connector()
	ctx := context.Background()

	p1, err := g.Delta(ctx, "d1", "")
	if err != nil || p1.Final != "" || !strings.Contains(p1.Next, "page=1") || len(p1.Items) != 2 {
		t.Fatalf("first page: %+v %v", p1, err)
	}
	a := p1.Items[0]
	if a.ID != "d1:a" || a.Link == "" || a.ETag != "c1" || a.Modified.IsZero() {
		t.Fatalf("item a: %+v", a)
	}
	for _, k := range []string{"user:ana@contoso.com", "user:id-ana@contoso.com", "group:g-fin"} {
		if !slices.Contains(a.Readers, k) {
			t.Errorf("a readers miss %s: %v", k, a.Readers)
		}
	}
	if !p1.Items[1].Folder {
		t.Errorf("a folder is reported as a folder")
	}
	p2, err := g.Delta(ctx, "d1", p1.Next)
	if err != nil || p2.Final == "" || p2.Next != "" || len(p2.Items) != 1 {
		t.Fatalf("second page: %+v %v", p2, err)
	}
	b := p2.Items[0]
	if !slices.Contains(b.Readers, KeyOrg) || !slices.Contains(b.Readers, KeyAnyone) || len(b.Readers) != 2 {
		t.Errorf("links map to org and anyone, and a SharePoint site group lets nobody in: %v", b.Readers)
	}
	if !slices.Equal(b.Labels, []string{"lbl-conf"}) {
		t.Errorf("labels: %v", b.Labels)
	}
}

func TestGraphDeltaReportsDeletionsAndRestartsOnExpiredCursor(t *testing.T) {
	f := newFakeGraph(t)
	f.setDelta("r2", `{"value":[{"id":"a","deleted":{"state":"deleted"},"parentReference":{"id":"root"}}],"@odata.deltaLink":"BASE/drives/d1/root/delta?token=r3"}`)
	g := f.connector()
	p, err := g.Delta(context.Background(), "d1", f.link("BASE/drives/d1/root/delta?token=r2"))
	if err != nil || len(p.Items) != 1 || !p.Items[0].Deleted || p.Items[0].ID != "d1:a" {
		t.Fatalf("deleted item: %+v %v", p, err)
	}
	_, err = g.Delta(context.Background(), "d1", f.link("BASE/drives/d1/root/delta?token=expired"))
	if !errors.Is(err, ErrGone) {
		t.Fatalf("an expired delta is reported so the round can start over: %v", err)
	}
}

func TestGraphNeverFollowsALinkToAnotherHost(t *testing.T) {
	f := newFakeGraph(t)
	f.setDelta("", `{"value":[],"@odata.nextLink":"https://evil.example/steal?x=1"}`)
	_, err := f.connector().Delta(context.Background(), "d1", "")
	if err == nil {
		t.Fatalf("a round that ends without a delta link on our host cannot be continued")
	}
	for _, p := range f.Auth {
		if strings.Contains(p, "steal") {
			t.Fatalf("followed a foreign link")
		}
	}
}

func TestGraphIdentityPagesGroupsAndKeepsGuestsOutOfTheOrganization(t *testing.T) {
	f := newFakeGraph(t)
	f.users["ana@contoso.com"] = `{"id":"U1","mail":"ana@contoso.com","userPrincipalName":"ana@contoso.com","userType":"Member"}`
	f.groups["U1"] = `[{"id":"G-fin","mail":"finanzas@contoso.com"},{"id":"G-all"}]`
	f.users["guest@partner.com"] = `{"id":"U2","userPrincipalName":"guest_partner.com#EXT#@contoso.com","userType":"Guest"}`
	f.groups["U2"] = `[]`
	g := f.connector()
	id, err := g.Identity(context.Background(), "Ana@Contoso.com")
	if err != nil {
		t.Fatal(err)
	}
	for _, k := range []string{"user:ana@contoso.com", "user:u1", "group:g-fin", "group:finanzas@contoso.com", "group:g-all", KeyOrg, KeyAnyone} {
		if !slices.Contains(id.Keys, k) {
			t.Errorf("identity misses %s: %v", k, id.Keys)
		}
	}
	gid, err := g.Identity(context.Background(), "guest@partner.com")
	if err != nil || slices.Contains(gid.Keys, KeyOrg) {
		t.Fatalf("a guest is not 'the organization': %v %v", gid.Keys, err)
	}
	if _, err := g.Identity(context.Background(), "nadie@contoso.com"); !errors.Is(err, ErrGone) {
		t.Fatalf("an unknown person has no identity: %v", err)
	}
}

func TestGraphCanReadComparesTheLivePermissions(t *testing.T) {
	f := newFakeGraph(t)
	f.setPerms("a", list(gGroup("G-fin")))
	g := f.connector()
	who := Identity{Keys: []string{"user:ana@contoso.com", "group:g-fin"}}
	if ok, err := g.CanRead(context.Background(), "d1:a", "ana@contoso.com", who); err != nil || !ok {
		t.Fatalf("a member of the group reads: %v %v", ok, err)
	}
	f.setPerms("a", list(gGroup("G-legal")))
	if ok, _ := g.CanRead(context.Background(), "d1:a", "ana@contoso.com", who); ok {
		t.Fatalf("after unsharing, no")
	}
	f.remove("a")
	if _, err := g.CanRead(context.Background(), "d1:a", "ana@contoso.com", who); !errors.Is(err, ErrGone) {
		t.Fatalf("a deleted document is gone: %v", err)
	}
}
