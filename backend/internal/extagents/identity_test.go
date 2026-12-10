package extagents

import (
	"context"
	"errors"
	"testing"
)

// The calling agent's identity travels with the call to the external platform; an agent that cannot get one (paused,
// retired, revoked) never reaches it; and pausing or killing the external agent tells the identity service.
func TestCallCarriesTheCallersIdentityAndStopsWithoutOne(t *testing.T) {
	svc, tr, _, _ := setup(t)
	ctx := context.Background()
	a, _ := svc.Register(ctx, "org1", "ana", in(nil))

	var stopped []string
	deny := false
	svc.BindIdentity(func(_ context.Context, org string, ext Agent, c Call) (string, error) {
		if deny {
			return "", errors.New("agent paused")
		}
		return "tok-" + c.Caller + "-" + ext.ID, nil
	}, func(_ context.Context, org string, ext Agent, why string) { stopped = append(stopped, why+":"+ext.ID) })

	// an agent calls: its credential goes along
	r, err := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "cotiza", Caller: "ag-ventas", CallerKind: "agent", CallerOffice: "ventas", OnBehalfOf: "luis"})
	if err != nil || r.Status != CallOK || len(tr.calls) != 1 || tr.calls[0].Identity != "tok-ag-ventas-"+a.ID {
		t.Fatalf("identity not sent: %+v %v %+v", r, err, tr.calls)
	}
	// a person calls directly: no agent, no credential
	if _, err := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "cotiza", Caller: "luis", CallerKind: "person"}); err != nil || tr.calls[1].Identity != "tok-luis-"+a.ID && tr.calls[1].Identity != "" {
		t.Fatalf("person call: %+v %v", tr.calls, err)
	}
	// an agent without a valid identity is stopped before the call
	deny = true
	n := len(tr.calls)
	r, _ = svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "cotiza", Caller: "ag-ventas", CallerKind: "agent", CallerOffice: "ventas"})
	if r.Status == CallOK || len(r.Reasons) == 0 || r.Reasons[0] != ReasonIdentity || len(tr.calls) != n {
		t.Fatalf("an agent without identity reached the platform: %+v", r)
	}
	// pause and kill tell the identity service
	if _, err := svc.SetPaused(ctx, "org1", a.ID, "ana", true); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Kill(ctx, "org1", a.ID, "carla"); err != nil {
		t.Fatal(err)
	}
	if len(stopped) != 2 || stopped[0] != "paused:"+a.ID || stopped[1] != "killed:"+a.ID {
		t.Fatalf("stopped = %v", stopped)
	}
}
