package crmsync

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/sdoc"
)

type fakeCRM struct {
	applied []Change
	fail    bool
}

func (f *fakeCRM) Apply(_ context.Context, _ string, c Change) error {
	if f.fail {
		return errors.New("crm 503")
	}
	f.applied = append(f.applied, c)
	return nil
}

func newSvc(x Executor) *Service {
	now := time.Date(2026, 12, 14, 9, 0, 0, 0, time.UTC)
	s := &Service{Store: sdoc.NewMemStore(), Exec: x, Now: func() time.Time { return now }}
	_, _ = s.SetSettings(context.Background(), "o", "root", Settings{OfficeID: "ventas", Profile: "salesforce"})
	return s
}

func prop(s *Service, owner, field string) (Change, error) {
	return s.Propose(context.Background(), "o", "ventas", ProposeInput{Object: "opportunity", RecordID: "006A", RecordName: "Acme", OwnerID: owner,
		Field: field, OldValue: "Propuesta", NewValue: "Negociación", Reason: "correo del cliente", Source: "agent:ventas1"})
}

func TestCRMWriteNeedsTheRecordOwner(t *testing.T) {
	ctx := context.Background()
	crm := &fakeCRM{}
	s := newSvc(crm)
	c, err := prop(s, "ana", "stage")
	if err != nil {
		t.Fatal(err)
	}
	if len(crm.applied) != 0 {
		t.Fatal("a proposal must never write to the CRM")
	}
	// somebody else, even a leader, cannot approve a record with an owner
	if _, err := s.Decide(ctx, "o", "ventas", c.ID, "beto", true, true); err == nil {
		t.Fatal("only the owner approves")
	}
	if _, err := s.Decide(ctx, "o", "ventas", c.ID, "agent:ventas1", true, false); err == nil {
		t.Fatal("the proposer never approves")
	}
	if len(crm.applied) != 0 {
		t.Fatal("nothing may be written before the owner approves")
	}
	got, err := s.Decide(ctx, "o", "ventas", c.ID, "ana", true, false)
	if err != nil || got.Status != Applied || len(crm.applied) != 1 || crm.applied[0].OldValue != "Propuesta" {
		t.Fatalf("owner approval: %+v %v", got, err)
	}
	if _, err := s.Decide(ctx, "o", "ventas", c.ID, "ana", true, false); err == nil {
		t.Fatal("a decided change cannot be decided twice")
	}
}

func TestFieldsOutsideTheAllowedListAreRefused(t *testing.T) {
	s := newSvc(nil)
	for _, f := range []string{"amount", "owner", "opportunity_owner", "discount"} {
		if _, err := prop(s, "ana", f); err == nil {
			t.Fatalf("%s must not be proposable by default", f)
		}
	}
	if _, err := s.SetSettings(context.Background(), "o", "root", Settings{OfficeID: "ventas", Profile: "hubspot", Allowed: []string{"owner"}}); err == nil {
		t.Fatal("the owner can never be made changeable")
	}
}

func TestCRMFailureLeavesNothingApplied(t *testing.T) {
	s := newSvc(&fakeCRM{fail: true})
	c, _ := prop(s, "ana", "stage")
	got, _ := s.Decide(context.Background(), "o", "ventas", c.ID, "ana", true, false)
	if got.Status != Failed || got.AppliedAt != nil {
		t.Fatalf("%+v", got)
	}
}

func TestBatchOnlyApprovesWhatTheActorOwns(t *testing.T) {
	ctx := context.Background()
	crm := &fakeCRM{}
	s := newSvc(crm)
	a, _ := prop(s, "ana", "stage")
	b, _ := prop(s, "beto", "stage")
	res := s.DecideBatch(ctx, "o", "ventas", "ana", []string{a.ID, b.ID}, true, false)
	if res[0].Status != Applied || res[1].Status != "skipped" || len(crm.applied) != 1 {
		t.Fatalf("%+v", res)
	}
}

func TestAnotherOfficeCannotSeeOrDecide(t *testing.T) {
	s := newSvc(nil)
	c, _ := prop(s, "ana", "stage")
	if _, err := s.Decide(context.Background(), "o", "servicio", c.ID, "ana", true, false); err == nil {
		t.Fatal("a change of another department must not be reachable")
	}
	l, _ := s.List(context.Background(), "o", "servicio", "")
	if len(l) != 0 {
		t.Fatal("listed across offices")
	}
}

func TestWeeklyReviewFindsStaleDealsAndProposesInBatch(t *testing.T) {
	csv := "Oportunidad,Cuenta,Propietario,Etapa,Monto,Fecha de cierre,Siguiente paso,Última actividad\n" +
		"Acme renovación,Acme,ana,Propuesta,100000,2026-11-01,,2026-10-01\n" +
		"Beta,Beta,beto,Negociación,50000,2027-01-15,Llamar el lunes,2026-12-10\n" +
		"Gamma,Gamma,ana,Cerrada ganada,1,2026-01-01,,2026-01-01\n" +
		"Beta,Beta,beto,Negociación,50000,2027-01-15,Llamar,2026-12-11\n"
	recs, err := ParseRecords("p.csv", []byte(csv))
	if err != nil || len(recs) != 4 {
		t.Fatalf("%v %d", err, len(recs))
	}
	s := newSvc(nil)
	rv, err := s.Review(context.Background(), "o", "ventas", "sys", recs, Rules{StaleStage: "Fría", MaxAmount: 90000})
	if err != nil {
		t.Fatal(err)
	}
	kinds := map[string]int{}
	for _, f := range rv.Findings {
		kinds[f.Kind]++
		if f.Name == "Gamma" {
			t.Fatal("closed deals are not reviewed")
		}
	}
	for _, k := range []string{NoNextStep, OverdueClose, Stale, AmountRange, Duplicate} {
		if kinds[k] == 0 {
			t.Errorf("missing finding %s: %v", k, kinds)
		}
	}
	if len(rv.Changes) != 2 || rv.Changes[0].Status != Proposed {
		t.Fatalf("changes: %+v", rv.Changes)
	}
	// every finding and every system-made reason carries what the screens need to word it in the person's language
	for _, f := range rv.Findings {
		if (f.Kind == Stale || f.Kind == OverdueClose || f.Kind == AmountRange || f.Kind == Duplicate || f.Kind == MissingField) && len(f.Args) == 0 {
			t.Errorf("finding %s has no args", f.Kind)
		}
	}
	for _, c := range rv.Changes {
		if c.ReasonCode == "" {
			t.Errorf("change of %s has no reason code", c.Field)
		}
	}
	x, err := rv.XLSX()
	if err != nil || len(x) < 1000 {
		t.Fatalf("xlsx %v %d", err, len(x))
	}
}
