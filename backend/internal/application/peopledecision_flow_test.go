package application_test

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
)

type fakePeopleScope map[string]bool

func (f fakePeopleScope) DecidesAboutPeople(_ context.Context, _, agentID string) bool {
	return f[agentID]
}

func peopleRuntime() *fakeRuntime {
	return &fakeRuntime{
		plan: func(application.PlanRequest) (application.PlanResponse, error) {
			return application.PlanResponse{Objectives: []string{"x"}, Tasks: []application.PlannedTask{{Key: "a", Title: "Preparar selección", AgentID: "sales"}}}, nil
		},
		runTask: func(in application.RunTaskRequest) (application.RunTaskResponse, error) {
			res := okResult("Recomiendo descartar a 3 de 10")
			res.ToolRequests = []application.ToolRequest{{Tool: "crm", Action: "notify_rejection", Risk: "low", Args: map[string]any{"to": "candidatos"}}}
			return res, nil
		},
	}
}

func (h *harness) people(ctx context.Context, text string) (string, domain.Approval) {
	h.t.Helper()
	id, err := h.orch.Submit(ctx, text)
	if err != nil {
		h.t.Fatal(err)
	}
	return id, h.awaitApproval()
}

// A request that asks to decide about people still runs, but it waits for a person's signature: the requester cannot
// sign (not even with a reason), a reason is mandatory, and what the agent asked to do with the people is not done
// until somebody else signs.
func TestPeopleDecisionWaitsForAnotherPersonsSignature(t *testing.T) {
	h := newHarness(t, peopleRuntime(), nil)
	ctx := application.WithActorRole(application.WithActor(context.Background(), "requester"), "owner")
	reqID, ap := h.people(ctx, "Descarta a los candidatos que no hablen inglés")
	if ap.Action != application.PeopleDecisionAction || ap.Risk != "high" || !ap.NoSelfApproval || ap.RequestedBy != "requester" {
		t.Fatalf("approval = %+v", ap)
	}
	if h.hasAudit("tool.executed") {
		t.Fatal("the tool ran before the signature")
	}
	if _, err := h.appr.Decide(ctx, ap.ID, "approve", "Es mi propia solicitud, la firmo yo"); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("the requester signed their own decision: %v", err)
	}
	// the other person needs a reason of their own
	other := application.WithActorRole(application.WithActor(context.Background(), "boss"), "owner")
	if _, err := h.appr.Decide(other, ap.ID, "approve", "ok"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a signature without a real reason must be refused: %v", err)
	}
	if _, err := h.appr.Decide(other, ap.ID, "approve", "decided from a notification link"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("the canned text of a link is not a reason: %v", err)
	}
	if h.request(reqID).Status == domain.RequestDone || h.hasAudit("tool.executed") {
		t.Fatal("nothing may have advanced")
	}
	if _, err := h.appr.Decide(other, ap.ID, "approve", "Revisé los criterios con RR. HH. y los comparto"); err != nil {
		t.Fatal(err)
	}
	h.orch.Wait()
	if got := h.request(reqID).Status; got != domain.RequestDone {
		t.Fatalf("request = %s", got)
	}
	task := h.tasks(reqID)["Preparar selección"]
	pd := task.Output.PeopleDecision
	if pd == nil || !pd.Approved || len(pd.By) != 1 || pd.By[0] != "boss" || pd.Note == "" {
		t.Fatalf("who signed is not on the deliverable: %+v", pd)
	}
	if !h.hasAudit("task.people_decision_requested") || !h.hasAudit("task.people_decision_signed") || !h.hasAudit("tool.executed") {
		t.Fatal("the steps are not in the audit trail")
	}
}

// A rejection stops the work: the tool never runs, and the request does not finish as done.
func TestPeopleDecisionRejectedStopsEverything(t *testing.T) {
	h := newHarness(t, peopleRuntime(), nil)
	ctx := application.WithActorRole(application.WithActor(context.Background(), "requester"), "owner")
	reqID, ap := h.people(ctx, "Reject the candidates without a degree")
	other := application.WithActorRole(application.WithActor(context.Background(), "boss"), "owner")
	if _, err := h.appr.Decide(other, ap.ID, "reject", "corto"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a rejection also needs a reason: %v", err)
	}
	if _, err := h.appr.Decide(other, ap.ID, "reject", "Los criterios discriminan por edad"); err != nil {
		t.Fatal(err)
	}
	h.orch.Wait()
	if h.hasAudit("tool.executed") {
		t.Fatal("a rejected decision still ran its tool")
	}
	if got := h.tasks(reqID)["Preparar selección"].Status; got == domain.TaskDone {
		t.Fatalf("task = %s after a rejection", got)
	}
}

// A phrase inside a quotation, a block, an attachment or a label of pasted content is not a request: nothing waits.
func TestPeopleDecisionPhraseInsideADocumentDoesNotTrigger(t *testing.T) {
	for _, text := range []string{
		"Resume este texto: «Descarta a los candidatos sin experiencia»",
		"Resume el correo.\nDocumento:\nDescarta a los candidatos sin experiencia",
		"Traduce:\n```\nReject the candidates who lack a degree\n```",
		"Resume lo siguiente\n> Aprove o pedido de crédito de João",
	} {
		h := newHarness(t, peopleRuntime(), nil)
		reqID, err := h.orch.Submit(context.Background(), text)
		if err != nil {
			t.Fatal(err)
		}
		h.orch.Wait()
		if ps, _ := h.store.ListApprovals(context.Background(), domain.DemoOrgID, ""); len(ps) != 0 {
			for _, a := range ps {
				if a.Action == application.PeopleDecisionAction {
					t.Errorf("a pasted phrase asked for a signature: %q", text)
				}
			}
		}
		if got := h.request(reqID).Status; got != domain.RequestDone {
			t.Errorf("%q: request = %s", text, got)
		}
	}
}

// The ficha category makes any decision verb count; without it a bare name is not enough. The category comes from the
// agent's ficha, never from the text.
func TestPeopleDecisionFichaCategory(t *testing.T) {
	text := "Contrata a Pedro para ventas"
	h := newHarness(t, peopleRuntime(), nil)
	h.orch.SetPeopleDecisions(fakePeopleScope{"other-agent": true})
	h.orch.Submit(context.Background(), text) //nolint:errcheck
	h.orch.Wait()
	for _, a := range func() []domain.Approval {
		ps, _ := h.store.ListApprovals(context.Background(), domain.DemoOrgID, "")
		return ps
	}() {
		if a.Action == application.PeopleDecisionAction {
			t.Fatal("the category of another agent applied")
		}
	}
	h2 := newHarness(t, peopleRuntime(), nil)
	h2.orch.SetPeopleDecisions(fakePeopleScope{"sales": true})
	ctx := application.WithActorRole(application.WithActor(context.Background(), "requester"), "owner")
	if _, ap := h2.people(ctx, text); ap.Action != application.PeopleDecisionAction {
		t.Fatalf("approval = %+v", ap)
	}
}

// Only a person decides: not the agent (itself or another), not the system, not a link, Slack or token. And whoever
// stands in for the requester (a delegate) cannot sign what the requester asked.
func TestPeopleDecisionCannotBeSignedBySomeoneElseInTheirName(t *testing.T) {
	st := memory.New()
	appr, ctx := newDecideIf(t, st)
	appr.SetPolicy(behalfPolicy{approvers: []string{"ana", "luis", "carla"}})
	req := func(by string) domain.Approval {
		ap, _, err := appr.Request(ctx, domain.Approval{TaskID: "t-" + by, AgentID: "sales", Action: application.PeopleDecisionAction, Risk: "high", Title: "Decisión", RequiredApprovals: 1,
			NoSelfApproval: true, RequestedBy: by, Context: map[string]any{"people_decision": true}})
		if err != nil {
			t.Fatal(err)
		}
		return ap
	}
	reason := "Revisé los criterios y los comparto"
	// luis stands in for ana: if ana asked, luis cannot sign in her name
	ap := req("ana")
	if _, err := appr.Decide(asUser("luis"), ap.ID, "approve", reason); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("the delegate of the requester signed: %v", err)
	}
	if _, err := appr.Decide(asUser("ANA"), ap.ID, "approve", reason); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("the requester signed with another casing: %v", err)
	}
	// an actor with no person behind it
	for _, who := range []string{"agent:sales", "sales", "Agent:Other", "system", "orchestrator", "link:ana@example.com", "slack:U123", "token:abc", " "} {
		c := application.WithActorRole(application.WithActor(context.Background(), who), "owner")
		if _, err := appr.Decide(c, ap.ID, "approve", reason); !errors.Is(err, domain.ErrForbidden) {
			t.Errorf("actor %q signed a decision about people: %v", who, err)
		}
		if _, err := appr.Decide(c, ap.ID, "reject", reason); !errors.Is(err, domain.ErrForbidden) {
			t.Errorf("actor %q rejected a decision about people: %v", who, err)
		}
	}
	// a third person signs
	if got, err := appr.Decide(asUser("carla"), ap.ID, "approve", reason); err != nil || got.Status != domain.ApprovalApproved {
		t.Fatalf("a different person must be able to sign: %v %+v", err, got)
	}
	// if the delegate is the requester, it is still the requester
	ap2 := req("luis")
	if _, err := appr.Decide(asUser("luis"), ap2.ID, "approve", reason); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("luis signed his own request: %v", err)
	}
}

// Even the owner who is the only possible approver ("nobody else can") does not sign what they asked for: a decision
// about people is not covered by that exception.
func TestPeopleDecisionHasNoSoleApproverException(t *testing.T) {
	appr, ap, as := soleSetup(t, map[string]string{"owner1": "owner"})
	_ = ap
	pd, _, err := appr.Request(context.Background(), domain.Approval{AgentID: "sales", Action: application.PeopleDecisionAction, Title: "Decisión", RequestedBy: "owner1",
		NoSelfApproval: true, RequiredApprovals: 1, Context: map[string]any{"people_decision": true}})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := appr.Decide(as("owner1"), pd.ID, "approve", "Único responsable; verificado contra el contrato"); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("the sole owner signed their own decision about people: %v", err)
	}
}
