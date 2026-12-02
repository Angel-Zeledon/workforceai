package api_test

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/domain"
)

func TestCancelRequestAPIFollowsWorkScopeAndStopsTheRun(t *testing.T) {
	se := newStallEnv(t)
	org := se.owner.OrgID
	legal := se.stuck("stuck legal")["tarea legal"] // a task of private Legal that hangs
	reqs, err := se.e.store.ListRequests(context.Background(), org)
	if err != nil || len(reqs) == 0 {
		t.Fatalf("requests: %v %v", reqs, err)
	}
	reqID := reqs[len(reqs)-1].ID
	for _, r := range reqs {
		if tk, _ := se.e.store.GetTask(context.Background(), org, legal); tk.RequestID == r.ID {
			reqID = r.ID
		}
	}

	// beto does not see Legal's work: the request is hidden like a missing one, and nothing stops
	se.body("POST", "/requests/"+reqID+"/cancel", se.beto, 404)
	if st := requestStatus(t, se, reqID); st == domain.RequestCancelled {
		t.Fatal("a hidden request must not be cancelled")
	}

	res := se.e.json("POST", api1+"/requests/"+reqID+"/cancel", se.ana, map[string]any{"reason": "ya no hace falta"}, 200)
	if res["status"] != "cancelled" || res["stopped_tasks"].(float64) != 1 || res["running_tasks"].(float64) != 1 {
		t.Fatalf("cancel = %v", res)
	}
	waitStatus(t, se.e, org, legal, domain.TaskBlocked)
	if st := requestStatus(t, se, reqID); st != domain.RequestCancelled {
		t.Fatalf("request = %s", st)
	}
	again := se.e.json("POST", api1+"/requests/"+reqID+"/cancel", se.ana, nil, 200)
	if again["already"] != true {
		t.Fatalf("second cancel = %v", again)
	}
	se.body("POST", "/requests/no-existe/cancel", se.ana, 404)
}

func requestStatus(t *testing.T, se *stallEnv, id string) domain.RequestStatus {
	t.Helper()
	r, err := se.e.store.GetRequest(context.Background(), se.owner.OrgID, id)
	if err != nil {
		t.Fatal(err)
	}
	return r.Status
}
