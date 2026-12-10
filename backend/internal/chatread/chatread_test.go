package chatread

import (
	"context"
	"testing"
	"time"
)

func newSvc() *Service {
	now := time.Date(2026, 12, 8, 9, 0, 0, 0, time.UTC)
	return &Service{Store: &MemStore{}, Now: func() time.Time { return now }}
}

// By default nobody's personal chat is readable, wherever the person is.
func TestNothingIsReadableByDefault(t *testing.T) {
	ctx := context.Background()
	s := newSvc()
	got, err := s.Allow(ctx, "o", "legal", []string{"ana", "luis"})
	if err != nil || len(got) != 0 {
		t.Fatalf("by default nothing may be read: %v %v", got, err)
	}
	n, err := s.NoticeFor(ctx, "o", "ana")
	if err != nil || n.Readable || n.LeaderReads || len(n.Readers) != 0 || n.ReadsShown {
		t.Fatalf("notice by default: %+v %v", n, err)
	}
}

func TestRuleNeedsALegalBasis(t *testing.T) {
	ctx := context.Background()
	s := newSvc()
	if _, err := s.Put(ctx, "o", Rule{Country: "MX", Mode: ModeLegalBasis}, "cumpl"); err == nil {
		t.Fatal("a rule that allows reading without a legal basis was accepted")
	}
	if _, err := s.Put(ctx, "o", Rule{Country: "MX", Mode: ModeLegalBasis, LegalBasis: "corto"}, "cumpl"); err == nil {
		t.Fatal("a one-word legal basis was accepted")
	}
	if _, err := s.Put(ctx, "o", Rule{Country: "Mexico", Mode: ModeNone}, "cumpl"); err == nil {
		t.Fatal("a country that is not a two-letter code was accepted")
	}
	if _, err := s.Put(ctx, "o", Rule{Country: "MX", Mode: "todo"}, "cumpl"); err == nil {
		t.Fatal("an unknown mode was accepted")
	}
}

// The rule of the country of each person decides; the people without a country follow the default rule; "none" in a
// country closes what the default opens (Germany with a works council that did not agree).
func TestRulesPerCountry(t *testing.T) {
	ctx := context.Background()
	s := newSvc()
	if _, err := s.Put(ctx, "o", Rule{Country: "*", Mode: ModeLegalBasis, LegalBasis: "política aceptada al ingresar, art. 7", NotifyEmployee: true}, "cumpl"); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Put(ctx, "o", Rule{Country: "de", Mode: ModeNone}, "cumpl"); err != nil {
		t.Fatal(err)
	}
	for u, c := range map[string]string{"hans": "DE", "ana": "MX"} {
		if err := s.SetCountry(ctx, "o", u, c, "ti"); err != nil {
			t.Fatal(err)
		}
	}
	got, _ := s.Allow(ctx, "o", "legal", []string{"hans", "ana", "nuevo"})
	if len(got) != 2 || got[0] != "ana" || got[1] != "nuevo" {
		t.Fatalf("hans (DE: none) must be closed, ana (MX: default) and a person without country open: %v", got)
	}
	n, _ := s.NoticeFor(ctx, "o", "hans")
	if n.Readable || n.Country != "DE" {
		t.Fatalf("hans' notice: %+v", n)
	}
	n, _ = s.NoticeFor(ctx, "o", "ana")
	if !n.Readable || n.LeaderReads || len(n.Readers) != 1 || n.Readers[0] != "compliance" || n.LegalBasis == "" || !n.ReadsShown {
		t.Fatalf("ana's notice: %+v", n)
	}
	// removing the rule of a country sends its people back to the default
	if err := s.Delete(ctx, "o", "DE"); err != nil {
		t.Fatal(err)
	}
	if got, _ = s.Allow(ctx, "o", "legal", []string{"hans"}); len(got) != 1 {
		t.Fatalf("hans follows the default after the rule of DE was removed: %v", got)
	}
	// another organization is not affected
	if got, _ = s.Allow(ctx, "other", "legal", []string{"ana"}); len(got) != 0 {
		t.Fatalf("the rules crossed organizations: %v", got)
	}
}

// Every read is logged with the basis of that moment; the employee sees it (never who) when the rule shows reads, and
// does not when it does not.
func TestReadsAreLoggedAndShown(t *testing.T) {
	ctx := context.Background()
	s := newSvc()
	var seen []Read
	s.OnRead = func(_ context.Context, _ string, rs []Read) { seen = append(seen, rs...) }
	_, _ = s.Put(ctx, "o", Rule{Country: "ES", Mode: ModeLegalBasis, LegalBasis: "convenio colectivo art. 12", NotifyEmployee: true}, "c")
	_, _ = s.Put(ctx, "o", Rule{Country: "MX", Mode: ModeLegalBasis, LegalBasis: "aviso de privacidad laboral", NotifyEmployee: false}, "c")
	_ = s.SetCountry(ctx, "o", "eva", "ES", "ti")
	_ = s.SetCountry(ctx, "o", "ana", "MX", "ti")
	if err := s.Read(ctx, "o", "legal", "compliance.search", []string{"eva", "ana"}); err != nil {
		t.Fatal(err)
	}
	if len(seen) != 2 {
		t.Fatalf("the hook saw %d reads, want 2", len(seen))
	}
	n, _ := s.NoticeFor(ctx, "o", "eva")
	if len(n.Reads) != 1 || n.Reads[0].Basis != "convenio colectivo art. 12" || n.Reads[0].ReaderID != "" || n.Reads[0].Via != "compliance.search" {
		t.Fatalf("eva sees her read without the name of the reader: %+v", n.Reads)
	}
	n, _ = s.NoticeFor(ctx, "o", "ana")
	if len(n.Reads) != 0 {
		t.Fatalf("a rule that does not show reads must not list them: %+v", n.Reads)
	}
	// the rule changes afterwards: what already happened to eva stays visible to her
	_, _ = s.Put(ctx, "o", Rule{Country: "ES", Mode: ModeNone}, "c")
	n, _ = s.NoticeFor(ctx, "o", "eva")
	if n.Readable || len(n.Reads) != 1 || !n.ReadsShown {
		t.Fatalf("a read that happened stays visible even if the rule closed: %+v", n)
	}
}
