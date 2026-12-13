package api_test

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/membership"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/projectteams"
	"aiworkforce/backend/internal/sharedsvc"
)

// structureDeps installs the three structure services the way cmd/server does (the roles read from the auth service).
func structureDeps(ownerP func() auth.Principal, keep ...**offices.Service) func(*api.Deps) {
	return func(d *api.Deps) {
		for _, k := range keep {
			*k = d.Offices
		}
		role := func(ctx context.Context, _, user string) (string, error) {
			p, ok := auth.PrincipalFrom(ctx)
			if !ok {
				p = ownerP()
			}
			ms, err := d.Auth.ListMembers(ctx, p)
			for _, m := range ms {
				if m.UserID == user {
					return string(m.Role), err
				}
			}
			return "", err
		}
		d.Membership = &membership.Service{Store: membership.NewMemStore(), Hooks: membership.Hooks{Role: role,
			OfficeExists: func(ctx context.Context, org, o string) bool {
				m, err := d.Offices.Model(ctx, org)
				_, ok := m.Office(o)
				return err == nil && ok
			},
			AddToOffice:      func(ctx context.Context, org, u, o, r string) error { return d.Offices.Join(ctx, org, "", o, u, r) },
			RemoveFromOffice: d.Offices.Leave, DemoteLeads: d.Offices.DemoteLeads}}
		d.Teams = &projectteams.Service{Store: projectteams.NewMemStore(), Hooks: projectteams.Hooks{
			Kind: d.Membership.KindOf, Changed: d.Offices.Invalidate,
			IsMember: func(ctx context.Context, org, u string) bool { r, _ := role(ctx, org, u); return r != "" },
			IsAdmin: func(ctx context.Context, org, u string) bool {
				r, _ := role(ctx, org, u)
				return r == string(auth.RoleOwner) || r == string(auth.RoleAdmin)
			},
			CanLendAgent: func(ctx context.Context, org, u, agent string) bool {
				m, err := d.Offices.Model(ctx, org)
				if err != nil {
					return false
				}
				r, _ := role(ctx, org, u)
				return m.CanAdministerAgent(offices.Viewer{UserID: u, Admin: r == string(auth.RoleOwner)}, agent)
			}}}
		d.Offices.SetStructure(nil, func(ctx context.Context, org string) ([]offices.TeamUse, error) {
			us, err := d.Teams.TeamUse(ctx, org)
			out := []offices.TeamUse{}
			for _, u := range us {
				out = append(out, offices.TeamUse{AgentID: u.AgentID, UserID: u.UserID, Until: u.Until})
			}
			return out, err
		})
		d.Shared = &sharedsvc.Registry{Store: sharedsvc.NewMemStore()}
	}
}

// Shared services: Legal is marked as a service of the whole company; Ventas asks it for something and sees only the
// status of its own request; Legal's people see what Ventas sent and nothing of Ventas's other files; who is not in the
// service does not read who asks it.
func TestSharedServiceRequestsAndPrivacy(t *testing.T) {
	var ownerP auth.Principal
	w := newXrWorld(t, structureDeps(func() auth.Principal { return ownerP }))
	ownerP = auth.Principal{UserID: w.e.userID(w.owner.AccessToken), OrgID: w.owner.OrgID, Role: auth.RoleOwner}
	e := w.e
	w.types()

	// only the leader (or the direction) marks a department; General never is one
	e.json("PUT", api1+"/shared-services/"+w.legalOff, w.emp, map[string]any{"description": "x"}, 404)
	e.json("PUT", api1+"/shared-services/"+w.legalOff, w.ana, map[string]any{"description": "x"}, 404)
	e.json("PUT", api1+"/shared-services/general", w.owner.AccessToken, map[string]any{}, 400)
	got := e.json("PUT", api1+"/shared-services/"+w.legalOff, w.marta, map[string]any{"description": "Contratos, NDA y consultas legales para toda la empresa"}, 200)
	if got["office_name"] != "Legal" {
		t.Fatalf("enable: %v", got)
	}
	for _, tok := range []string{w.emp, w.luis, w.ana} {
		if l := e.list(api1+"/shared-services", tok); len(l) != 1 || l[0]["office_id"] != w.legalOff || l[0]["enabled_by"] != nil && l[0]["enabled_by"] != "" {
			t.Fatalf("the list shows the service, not who marked it: %v", l)
		}
	}

	// Ventas files, with an attachment of its own, and keeps what it did not send
	w.upload(w.ana, "/Offices/Ventas/contrato.md", "CLAUSULA-UNO penalidad del 10 por ciento")
	w.upload(w.ana, "/Offices/Ventas/planes-2027.md", "PLAN-SECRETO-DE-VENTAS")
	keys := map[string]any{}
	for _, x := range e.list(api1+"/xrequests/types?office_id="+w.legalOff, w.marta) {
		if x["id"] == w.typeContract {
			keys[x["fields"].([]any)[0].(map[string]any)["key"].(string)] = "ACME"
		}
	}
	// the service cannot be handed a file of another department's, nor the requester's other files by name
	w.submit(w.emp, w.typeContract, w.ventasOff, "Contrato", keys, []string{"/Offices/Legal/secreto.md"}, 404)
	sent := w.submit(w.emp, w.typeContract, w.ventasOff, "Contrato ACME", keys, []string{"/Offices/Ventas/contrato.md"}, 201)
	id := sent["id"].(string)
	// the receiving side reads the request and its attachment, nothing else of Ventas
	rec := e.json("GET", api1+"/xrequests/"+id, w.marta, nil, 200)
	if strings.Contains(xrJSON(rec), "PLAN-SECRETO") || strings.Contains(xrJSON(rec), "/Offices/Ventas") {
		t.Fatalf("the service sees only what was sent: %v", rec)
	}
	if c := e.status("GET", api1+"/files/content?path=/Offices/Ventas/planes-2027.md", w.marta, nil); c == 200 {
		t.Fatalf("the service reads the requester's other file: %d", c)
	}
	// the requester sees the status of its own request only
	if ids := w.listIDs(w.emp); !ids[id] || len(ids) != 1 {
		t.Fatalf("requester lists %v", ids)
	}
	if ids := w.listIDs(w.luis); len(ids) != 0 {
		t.Fatalf("somebody with no department: %v", ids)
	}
	w.post(w.marta, "/xrequests/"+id+"/decision", map[string]any{"decision": "approve"}, 200)
	delivered := w.eventuallyStatus(w.emp, id, "delivered")
	if strings.Contains(xrJSON(delivered), "work_request") {
		t.Fatalf("the requester never gets the service's internal request: %v", delivered)
	}

	// who asks the service: only its people; counts, no content, no money
	rq := e.list(api1+"/shared-services/"+w.legalOff+"/requesters", w.marta)
	if len(rq) != 1 || rq[0]["office_id"] != w.ventasOff || rq[0]["total"] != float64(1) || rq[0]["delivered"] != float64(1) {
		t.Fatalf("requesters: %v", rq)
	}
	if strings.Contains(xrJSON(rq), "cost") || strings.Contains(xrJSON(rq), "ACME") {
		t.Fatalf("no money and no content: %v", rq)
	}
	for _, tok := range []string{w.emp, w.ana, w.luis} {
		if c := e.status("GET", api1+"/shared-services/"+w.legalOff+"/requesters", tok, nil); c != 404 {
			t.Fatalf("a requester reads who else asks: %d", c)
		}
	}
	e.json("GET", api1+"/shared-services/"+w.ventasOff+"/requesters", w.ana, nil, 404) // Ventas is not a service
	if c := e.status("DELETE", api1+"/shared-services/"+w.legalOff, w.emp, nil); c != 404 {
		t.Fatalf("a requester unmarks the service: %d", c)
	}
	if c := e.status("DELETE", api1+"/shared-services/"+w.legalOff, w.marta, nil); c != 204 {
		t.Fatalf("unmark: %d", c)
	}
}

// People: kind, sponsor and end date are required for a contractor, an external and an auditor; only who manages members
// sets them; the sponsor extends; a guest is never put as a leader; an administrator cannot be a guest.
func TestMemberKindsAPI(t *testing.T) {
	var ownerP auth.Principal
	w := newXrWorld(t, structureDeps(func() auth.Principal { return ownerP }))
	ownerP = auth.Principal{UserID: w.e.userID(w.owner.AccessToken), OrgID: w.owner.OrgID, Role: auth.RoleOwner}
	e, owner := w.e, w.owner.AccessToken
	luisID := e.userID(w.luis)
	cris := e.member(w.owner, "cris-xr@example.com", auth.RoleMember)
	crisID := e.userID(cris)
	in20 := time.Now().AddDate(0, 0, 20).Format("2006-01-02")

	body := func(m map[string]any) map[string]any { return m }
	e.json("PUT", api1+"/members/"+crisID+"/profile", w.emp, body(map[string]any{"kind": "contractor", "sponsor_id": w.anaID, "ends_at": in20}), 403) // not members:manage
	if got := e.json("PUT", api1+"/members/"+crisID+"/profile", owner, body(map[string]any{"kind": "contractor", "ends_at": in20}), 400); got["code"] != "sponsor_required" {
		t.Fatalf("no sponsor: %v", got)
	}
	if got := e.json("PUT", api1+"/members/"+crisID+"/profile", owner, body(map[string]any{"kind": "contractor", "sponsor_id": w.anaID}), 400); got["code"] != "end_required" {
		t.Fatalf("no end: %v", got)
	}
	e.json("PUT", api1+"/members/"+crisID+"/profile", owner, body(map[string]any{"kind": "contractor", "sponsor_id": w.anaID, "ends_at": "mañana"}), 400)
	if got := e.json("PUT", api1+"/members/"+luisID+"/profile", owner, body(map[string]any{"kind": "external", "sponsor_id": w.empID, "ends_at": in20}), 200); got["kind"] != "external" {
		t.Fatalf("set: %v", got)
	}
	if got := e.json("PUT", api1+"/members/"+crisID+"/profile", owner, body(map[string]any{"kind": "external", "sponsor_id": luisID, "ends_at": in20}), 400); got["code"] != "sponsor_internal" {
		t.Fatalf("an external cannot sponsor: %v", got)
	}
	got := e.json("PUT", api1+"/members/"+crisID+"/profile", owner, body(map[string]any{"kind": "contractor", "sponsor_id": w.empID, "company": "Consultores del Sur", "ends_at": in20}), 200)
	if got["kind"] != "contractor" || got["days_left"].(float64) < 19 || got["ended"] != false {
		t.Fatalf("contractor: %v", got)
	}
	if got := e.json("PUT", api1+"/members/"+e.userID(owner)+"/profile", owner, body(map[string]any{"kind": "external", "sponsor_id": w.empID, "ends_at": in20}), 403); got["code"] != "admin_not_guest" {
		t.Fatalf("the owner is not a guest: %v", got)
	}
	if n := len(e.list(api1+"/members/profiles", owner)); n != 2 {
		t.Fatalf("profiles: %d", n)
	}
	if c := e.status("GET", api1+"/members/profiles", w.emp, nil); c != 403 {
		t.Fatalf("profiles for a member: %d", c)
	}
	// the sponsor sees who they answer for, and extends; a stranger cannot
	if l := e.list(api1+"/members/sponsored", w.emp); len(l) != 2 {
		t.Fatalf("sponsored: %v", l)
	}
	in90 := time.Now().AddDate(0, 0, 90).Format("2006-01-02")
	if c := e.status("POST", api1+"/members/"+crisID+"/extend", w.marta, map[string]any{"ends_at": in90}); c != 404 {
		t.Fatalf("a stranger extends: %d", c)
	}
	if got := e.json("POST", api1+"/members/"+crisID+"/extend", w.emp, map[string]any{"ends_at": in90}, 200); got["days_left"].(float64) < 89 {
		t.Fatalf("extend: %v", got)
	}
	// secondary department: the leader of THAT department gives it; the primary is not touched
	if c := e.status("PUT", api1+"/members/"+e.userID(w.marta)+"/secondary/"+w.ventasOff, w.marta, map[string]any{"role": "member"}); c != 404 {
		t.Fatalf("a leader of another department gives a secondary of Ventas: %d", c)
	}
	e.json("PUT", api1+"/members/"+e.userID(w.marta)+"/secondary/"+w.ventasOff, w.ana, map[string]any{"role": "member", "title": "Enlace legal de ventas"}, 200)
	if l := e.list(api1+"/members/"+e.userID(w.marta)+"/affiliations", w.marta); len(l) != 1 || l[0]["title"] != "Enlace legal de ventas" {
		t.Fatalf("affiliations: %v", l)
	}
	if c := e.status("GET", api1+"/members/"+e.userID(w.marta)+"/affiliations", w.emp, nil); c != 404 {
		t.Fatalf("somebody else's affiliations: %d", c)
	}
	// a guest never leads, not even as a secondary
	if got := e.json("PUT", api1+"/members/"+luisID+"/secondary/"+w.ventasOff, owner, map[string]any{"role": "lead"}, 403); got["code"] != "guest_cannot_lead" {
		t.Fatalf("guest lead: %v", got)
	}
	if c := e.status("DELETE", api1+"/members/"+e.userID(w.marta)+"/secondary/"+w.ventasOff, w.ana, nil); c != 204 {
		t.Fatalf("end the secondary: %d", c)
	}
}

// Project teams over HTTP: explicit membership, an end date, the agent lent by its own department, and the access gone
// when the team ends or the person leaves.
func TestProjectTeamsAPI(t *testing.T) {
	var ownerP auth.Principal
	var off *offices.Service
	w := newXrWorld(t, structureDeps(func() auth.Principal { return ownerP }, &off))
	ownerP = auth.Principal{UserID: w.e.userID(w.owner.AccessToken), OrgID: w.owner.OrgID, Role: auth.RoleOwner}
	e := w.e
	empID, luisID := w.empID, e.userID(w.luis)
	end := time.Now().AddDate(0, 0, 30).Format("2006-01-02")

	e.json("POST", api1+"/project-teams", w.emp, map[string]any{"name": "Lanzamiento", "ends_at": "no es fecha"}, 400)
	if got := e.json("POST", api1+"/project-teams", w.emp, map[string]any{"name": "Lanzamiento"}, 400); got["code"] != "invalid_date" {
		t.Fatalf("an end date is required: %v", got)
	}
	team := e.json("POST", api1+"/project-teams", w.emp, map[string]any{"name": "Lanzamiento 2027", "description": "Producto nuevo", "ends_at": end}, 201)
	id := team["id"].(string)
	// nobody else knows it exists
	for _, tok := range []string{w.luis, w.ana, w.marta} {
		if c := e.status("GET", api1+"/project-teams/"+id, tok, nil); c != 404 {
			t.Fatalf("a stranger reads the team: %d", c)
		}
		if c := e.status("GET", api1+"/project-teams/"+id+"/notes", tok, nil); c != 404 {
			t.Fatalf("a stranger reads its memory: %d", c)
		}
		if n := len(e.list(api1+"/project-teams", tok)); n != 0 {
			t.Fatalf("a stranger lists: %d", n)
		}
	}
	// Legal's leader lends Legal's agent; the team's leader cannot lend what is not theirs
	if c := e.status("POST", api1+"/project-teams/"+id+"/agents/legal", w.emp, nil); c != 403 {
		t.Fatalf("the team lends nothing by itself: %d", c)
	}
	e.json("POST", api1+"/project-teams/"+id+"/members", w.emp, map[string]any{"user_id": luisID}, 201)
	e.json("POST", api1+"/project-teams/"+id+"/members", w.luis, map[string]any{"user_id": e.userID(w.marta)}, 404) // a member does not add
	e.json("POST", api1+"/project-teams/"+id+"/agents/legal", w.marta, nil, 201)
	e.json("POST", api1+"/project-teams/"+id+"/notes", w.luis, map[string]any{"text": "Se lanza en marzo"}, 201)
	if n := len(e.list(api1+"/project-teams/"+id+"/notes", w.emp)); n != 1 {
		t.Fatalf("notes: %d", n)
	}
	// luis may now use Legal's agent without being in Legal
	m, _ := off.Model(context.Background(), w.owner.OrgID)
	if !m.Rights(offices.Viewer{UserID: luisID}, "legal").Use {
		t.Fatal("the team lends Legal's agent to its members")
	}
	if m.Rights(offices.Viewer{UserID: e.userID(w.luis) + "x"}, "legal").Use {
		t.Fatal("only members")
	}
	// leaving ends it at once
	if c := e.status("DELETE", api1+"/project-teams/"+id+"/members/"+luisID, w.luis, nil); c != 204 {
		t.Fatalf("leave: %d", c)
	}
	m, _ = off.Model(context.Background(), w.owner.OrgID)
	if m.Rights(offices.Viewer{UserID: luisID}, "legal").Use {
		t.Fatal("luis left: the agent is no longer his")
	}
	if c := e.status("GET", api1+"/project-teams/"+id+"/notes", w.luis, nil); c != 404 {
		t.Fatalf("the memory after leaving: %d", c)
	}
	// closing ends it for everybody; extending brings it back
	e.json("POST", api1+"/project-teams/"+id+"/close", w.emp, nil, 200)
	if c := e.status("GET", api1+"/project-teams/"+id+"/notes", w.emp, nil); c != 404 {
		t.Fatalf("the memory of a closed team: %d", c)
	}
	e.json("POST", api1+"/project-teams/"+id+"/extend", w.emp, map[string]any{"ends_at": time.Now().AddDate(0, 0, 40).Format("2006-01-02")}, 200)
	_ = empID
}
