package intake

import (
	"context"
	"testing"
)

// The reader of the ficha category used by the orchestrator: true only when the stored ficha declares it.
func TestDecidesAboutPeopleReadsTheFicha(t *testing.T) {
	ctx := context.Background()
	var acts []string
	s := newSvc(&acts)
	if s.DecidesAboutPeople(ctx, "o", "nobody") {
		t.Fatal("an agent without ficha does not declare the category")
	}
	if err := s.Open(ctx, "o", "hr", "ana", "", nil, false); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Save(ctx, "o", "hr", "ana", purpose, []string{DataPersonalEmployees}); err != nil {
		t.Fatal(err)
	}
	if s.DecidesAboutPeople(ctx, "o", "hr") {
		t.Fatal("personal data alone is not a decision about people")
	}
	if _, err := s.Save(ctx, "o", "hr", "ana", purpose, []string{DataPersonalEmployees, DataPeopleDecisions}); err != nil {
		t.Fatal(err)
	}
	if !s.DecidesAboutPeople(ctx, "o", "hr") {
		t.Fatal("the ficha declares it")
	}
	var nilSvc *Service
	if nilSvc.DecidesAboutPeople(ctx, "o", "hr") {
		t.Fatal("no service, no category")
	}
}
