package application

import (
	"errors"
	"testing"
)

var entryTeam = []EntryAgent{
	{ID: "ana", Name: "Ana", Role: "accounting", Title: "Contadora", Department: "Contabilidad"},
	{ID: "leo", Name: "Leo", Role: "legal", Title: "Abogado", Department: "Legal"},
	{ID: "eva", Name: "Eva", Role: "hr", Title: "Reclutadora", Department: "Recursos Humanos"},
}

func route(t *testing.T, in EntryInput) EntryDecision {
	t.Helper()
	d, err := RouteEntry(in)
	if err != nil {
		t.Fatal(err)
	}
	return d
}

func TestEntryPicksTheAgentThatFits(t *testing.T) {
	d := route(t, EntryInput{Text: "Necesito revisar la factura y el presupuesto del trimestre", Agents: entryTeam})
	if d.Action != EntrySend || d.Agent != "ana" || d.Reason != EntryBest {
		t.Fatalf("decision = %+v", d)
	}
	d = route(t, EntryInput{Text: "Revisa esta cláusula del contrato", Agents: entryTeam})
	if d.Action != EntrySend || d.Agent != "leo" {
		t.Fatalf("decision = %+v", d)
	}
}

// Routing only chooses among the agents it is given (the ones the person may use): a topic whose agent is not in the
// list is «none», never answered by someone else, and a choice outside the list is refused.
func TestEntryRespectsRights(t *testing.T) {
	onlyAna := []EntryAgent{entryTeam[0], {ID: "bea", Name: "Bea", Role: "sales", Title: "Ventas", Department: "Ventas"}}
	d := route(t, EntryInput{Text: "Revisa esta cláusula del contrato", Agents: onlyAna})
	if d.Action != EntryNone {
		t.Fatalf("a legal request without a legal agent = %+v", d)
	}
	if _, err := RouteEntry(EntryInput{Text: "hola", Agents: onlyAna, Choice: "leo"}); !errors.Is(err, ErrEntryChoice) {
		t.Fatalf("choice outside the person's agents = %v", err)
	}
	// a pin on an agent the person cannot use is ignored
	d = route(t, EntryInput{Text: "la factura del mes", Agents: onlyAna, Pinned: "leo"})
	if d.Agent != "ana" || d.Reason == EntryPinned {
		t.Fatalf("pin outside the list = %+v", d)
	}
	if d := route(t, EntryInput{Text: "hola", Agents: nil}); d.Action != EntryNone {
		t.Fatalf("no agents = %+v", d)
	}
}

func TestEntryLowConfidenceAsks(t *testing.T) {
	// the text fits two agents equally (a contract about an invoice)
	d := route(t, EntryInput{Text: "Necesito revisar el contrato y la factura", Agents: entryTeam})
	if d.Action != EntryAsk || len(d.Options) != 2 || d.Options[0] != "ana" || d.Options[1] != "leo" {
		t.Fatalf("decision = %+v", d)
	}
	// nothing recognised and no conversation yet: ask, up to three buttons
	d = route(t, EntryInput{Text: "Quiero saber cómo sigue lo de ayer", Agents: entryTeam})
	if d.Action != EntryAsk || len(d.Options) != 3 {
		t.Fatalf("decision = %+v", d)
	}
	// the answer to the question goes where the person pointed
	d = route(t, EntryInput{Text: "Quiero saber cómo sigue lo de ayer", Agents: entryTeam, Choice: "eva"})
	if d.Action != EntrySend || d.Agent != "eva" || d.Reason != EntryChosen {
		t.Fatalf("choice = %+v", d)
	}
}

func TestEntryPinAndUnpin(t *testing.T) {
	in := EntryInput{Text: "Revisa esta cláusula del contrato", Agents: entryTeam, Pinned: "ana"}
	if d := route(t, in); d.Agent != "ana" || d.Reason != EntryPinned {
		t.Fatalf("pinned = %+v", d)
	}
	in.Pinned = ""
	if d := route(t, in); d.Agent != "leo" || d.Reason == EntryPinned {
		t.Fatalf("unpinned = %+v", d)
	}
}

func TestEntryFollowUpStaysUntilTopicChanges(t *testing.T) {
	// a follow-up without topic words stays with the agent of the conversation
	d := route(t, EntryInput{Text: "y por qué subió tanto?", Agents: entryTeam, Current: "ana"})
	if d.Agent != "ana" || d.Reason != EntryFollowUp {
		t.Fatalf("follow-up = %+v", d)
	}
	// a message about the same topic stays too
	d = route(t, EntryInput{Text: "revisa también el presupuesto", Agents: entryTeam, Current: "ana"})
	if d.Agent != "ana" {
		t.Fatalf("same topic = %+v", d)
	}
	// a clear change of topic moves to the agent of the new topic
	d = route(t, EntryInput{Text: "ahora redacta la cláusula de confidencialidad del contrato, revisa la ley", Agents: entryTeam, Current: "ana"})
	if d.Agent != "leo" || d.Reason != EntryBest {
		t.Fatalf("topic change = %+v", d)
	}
}

func TestEntrySingleAgentNeverAsks(t *testing.T) {
	one := entryTeam[:1]
	for _, text := range []string{"hola", "revisa este contrato", "algo raro"} {
		if d := route(t, EntryInput{Text: text, Agents: one}); d.Action != EntrySend || d.Agent != "ana" || d.Reason != EntryOnly {
			t.Fatalf("%q -> %+v", text, d)
		}
	}
}

func TestEntryNoAgentFitsIsNone(t *testing.T) {
	d := route(t, EntryInput{Text: "Quiero contratar a un vendedor y revisar su salario", Agents: entryTeam[:2]})
	if d.Action != EntryNone {
		t.Fatalf("hr topic without an hr agent = %+v", d)
	}
	// a greeting is not «none»: it goes to the person's first agent
	if d := route(t, EntryInput{Text: "hola", Agents: entryTeam}); d.Action != EntrySend || d.Agent != "ana" || d.Reason != EntryDefault {
		t.Fatalf("greeting = %+v", d)
	}
}

func TestEntryTitleWordsMatchCustomPositions(t *testing.T) {
	team := []EntryAgent{
		{ID: "p1", Name: "Pia", Role: "custom", Title: "Proveedores nacionales", Department: "Compras"},
		{ID: "p2", Name: "Raul", Role: "custom", Title: "Almacén central", Department: "Logística"},
	}
	d := route(t, EntryInput{Text: "El pago a un proveedor nacional está atrasado", Agents: team})
	if d.Action != EntrySend || d.Agent != "p1" {
		t.Fatalf("custom position = %+v", d)
	}
}
