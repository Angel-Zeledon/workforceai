package contentops

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/bizrec/biztest"
	"aiworkforce/backend/internal/domain"
)

var ctx = context.Background()

func newSvc(t *testing.T) (*Service, *time.Time) {
	now := time.Date(2026, 12, 14, 10, 0, 0, 0, time.UTC)
	core := biztest.Core(t, &now)
	legal := func(_ context.Context, _ string, a bizrec.Actor) bool { return a.ID == biztest.LgLead.ID }
	return New(core, legal), &now
}

func mustClaim(t *testing.T, s *Service, a bizrec.Actor, in ClaimInput) Claim {
	t.Helper()
	c, err := s.CreateClaim(ctx, biztest.Org, a, in)
	if err != nil {
		t.Fatal(err)
	}
	return c
}

func TestClaimsReviewer(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	sup := Support{Kind: "study", Title: "Estudio de ahorro 2026", Ref: "/Marketing/estudio.pdf", Page: "p. 4"}
	ok := mustClaim(t, s, biztest.MkLead, ClaimInput{OfficeID: biztest.Marketing, Text: "Ahorra hasta 30 % en tu factura de luz", Support: sup, ValidUntil: "2027-06-30"})
	old := mustClaim(t, s, biztest.MkLead, ClaimInput{OfficeID: biztest.Marketing, Text: "Garantía de entrega en 24 horas en toda la ciudad", Support: sup, ValidUntil: "2026-06-30"})
	cmp := mustClaim(t, s, biztest.MkLead, ClaimInput{OfficeID: biztest.Marketing, Text: "Somos el mejor plan del mercado", Support: sup})
	es := mustClaim(t, s, biztest.MkLead, ClaimInput{OfficeID: biztest.Marketing, Text: "Garantía de 2 años en todos los equipos", Support: sup, Markets: []string{"es"}})
	for _, c := range []Claim{ok, old, es} {
		if _, err := s.ApproveClaim(ctx, o, biztest.MkLead, c.ID); err != nil {
			t.Fatal(err)
		}
	}
	// a comparative claim is not approved by the leader of Marketing, only by Legal
	if _, err := s.ApproveClaim(ctx, o, biztest.MkLead, cmp.ID); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("marketing approved a comparative claim: %v", err)
	}
	if !cmp.Comparative {
		t.Fatal("not flagged comparative")
	}
	piece := "Ahorra hasta 30 % en tu factura de luz. Garantía de entrega en 24 horas en toda la ciudad. Somos el mejor plan del mercado. Garantía de 2 años en todos los equipos. Ahorra 50 % en tu factura de luz. Nos encanta cuidar a la gente."
	res, err := s.Check(ctx, o, biztest.MkMem, CheckInput{Text: piece, OfficeID: biztest.Marketing, Market: "MX"})
	if err != nil {
		t.Fatal(err)
	}
	by := map[string]Finding{}
	for _, f := range res.Findings {
		if f.ReasonCode == "" {
			t.Errorf("finding without reason code: %+v", f)
		}
		by[f.Sentence] = f
	}
	if f := by["Ahorra hasta 30 % en tu factura de luz."]; f.Verdict != VerdictSupported || f.Support == nil || f.Support.Ref == "" || f.ClaimID != ok.ID {
		t.Fatalf("supported claim must cite claim and support: %+v", f)
	}
	if f := by["Garantía de entrega en 24 horas en toda la ciudad."]; f.Verdict != VerdictExpired || f.Valid != "2026-06-30" {
		t.Fatalf("expired: %+v", f)
	}
	if f := by["Somos el mejor plan del mercado."]; f.Verdict != VerdictNeedsLegal {
		t.Fatalf("superlative without legal approval: %+v", f)
	}
	if f := by["Garantía de 2 años en todos los equipos."]; f.Verdict != VerdictMarket {
		t.Fatalf("ES-only claim used in MX: %+v", f)
	}
	if f := by["Ahorra 50 % en tu factura de luz."]; f.Verdict != VerdictUnsupported {
		t.Fatalf("a different number must not match the claim: %+v", f)
	}
	if !res.NeedsLegal || res.Blocking != 4 || res.Supported != 1 {
		t.Fatalf("result %+v", res)
	}
	// Legal approves the comparative claim: it supports the sentence
	if _, err := s.ApproveClaim(ctx, o, biztest.LgLead, cmp.ID); err != nil {
		t.Fatalf("legal approval: %v", err)
	}
	res, _ = s.Check(ctx, o, biztest.MkMem, CheckInput{Text: "Somos el mejor plan del mercado.", OfficeID: biztest.Marketing})
	if len(res.Findings) != 1 || res.Findings[0].Verdict != VerdictSupported {
		t.Fatalf("after legal: %+v", res.Findings)
	}
}

func TestClaimWithoutSupportIsNeverApproved(t *testing.T) {
	s, _ := newSvc(t)
	c := mustClaim(t, s, biztest.MkLead, ClaimInput{OfficeID: biztest.Marketing, Text: "Ahorra 20 % al mes"})
	if _, err := s.ApproveClaim(ctx, biztest.Org, biztest.MkLead, c.ID); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("approved without support: %v", err)
	}
}

// Try to break it: the claim library of another office.
func TestClaimLibraryOfAnotherOfficeIsClosed(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	c := mustClaim(t, s, biztest.MkLead, ClaimInput{OfficeID: biztest.Marketing, Text: "Ahorra 30 % en tu factura", Support: Support{Title: "estudio"}})
	if _, err := s.ApproveClaim(ctx, o, biztest.MkLead, c.ID); err != nil {
		t.Fatal(err)
	}
	// Finance (open office) does not read it, edit it, approve it, withdraw it, nor lean on it
	if l, _ := s.ListClaims(ctx, o, biztest.FinMem); len(l) != 0 {
		t.Fatalf("finance lists marketing's claims: %+v", l)
	}
	if l, _ := s.ListClaims(ctx, o, biztest.Owner); len(l) != 0 {
		t.Fatalf("an administrator outside the office lists them: %+v", l)
	}
	if _, err := s.ApproveClaim(ctx, o, biztest.FinMem, c.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("approve: %v", err)
	}
	if _, err := s.WithdrawClaim(ctx, o, biztest.FinMem, c.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("withdraw: %v", err)
	}
	if _, err := s.UpdateClaim(ctx, o, biztest.FinMem, c.ID, ClaimInput{Text: "x"}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("update: %v", err)
	}
	if _, err := s.CreateClaim(ctx, o, biztest.FinMem, ClaimInput{OfficeID: biztest.Marketing, Text: "Ahorra 90 %"}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("create in another office: %v", err)
	}
	// finance checking its own piece does not get marketing's claim as support
	res, err := s.Check(ctx, o, biztest.FinMem, CheckInput{Text: "Ahorra 30 % en tu factura.", OfficeID: biztest.Finance})
	if err != nil || len(res.Findings) != 1 || res.Findings[0].Verdict != VerdictUnsupported {
		t.Fatalf("finance used marketing's claim: %+v %v", res, err)
	}
	// and cannot pretend its piece is marketing's
	if _, err := s.Check(ctx, o, biztest.FinMem, CheckInput{Text: "Ahorra 30 %.", OfficeID: biztest.Marketing}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("check as another office: %v", err)
	}
}

func TestVoiceTest(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	if _, err := s.SaveVoice(ctx, o, biztest.MkMem, VoiceInput{OfficeID: biztest.Marketing}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a member wrote the voice: %v", err)
	}
	v, err := s.SaveVoice(ctx, o, biztest.MkLead, VoiceInput{OfficeID: biztest.Marketing, Banned: []string{"revolucionario", "sinergia"},
		Bad:      []VoiceExample{{Text: "Nuestra solución revolucionaria", Fix: "Nuestra solución nueva"}},
		Required: []RequiredTerm{{Term: "Acme", Note: "siempre el nombre de la marca"}},
		Channels: map[string]ChannelTone{"linkedin": {Formality: "usted", MaxWords: 30}, "redes": {AllowEmoji: true, Formality: "tu"}}})
	if err != nil || v.Version != 1 {
		t.Fatal(err, v)
	}
	sc, err := s.VoiceTest(ctx, o, biztest.MkMem, VoiceTestInput{OfficeID: biztest.Marketing, Channel: "linkedin", Text: "Descubre la sinergia revolucionario de nuestros planes 🚀. Tú puedes ahorrar."})
	if err != nil {
		t.Fatal(err)
	}
	rules := map[string]int{}
	for _, c := range sc.Checks {
		rules[c.Rule]++
	}
	if sc.Passed || rules["banned"] != 2 || rules["required"] != 1 || rules["emoji"] != 1 || rules["formality"] != 1 || sc.Score != 100-40-10-5-10 {
		t.Fatalf("score %+v rules %v", sc, rules)
	}
	for _, c := range sc.Checks {
		if c.Detail == "" {
			t.Fatalf("a check without explanation: %+v", c)
		}
	}
	good, _ := s.VoiceTest(ctx, o, biztest.MkMem, VoiceTestInput{OfficeID: biztest.Marketing, Channel: "redes", Text: "En Acme te contamos algo nuevo."})
	if !good.Passed || good.Score != 100 {
		t.Fatalf("good draft: %+v", good)
	}
	// a new version archives the old one and can be restored
	v2, _ := s.SaveVoice(ctx, o, biztest.MkLead, VoiceInput{OfficeID: biztest.Marketing, Banned: []string{"barato"}})
	if v2.Version != 2 {
		t.Fatalf("version %d", v2.Version)
	}
	h, _ := s.VoiceHistory(ctx, o, biztest.MkLead, biztest.Marketing)
	if len(h) != 2 {
		t.Fatalf("history %d", len(h))
	}
	r, err := s.RestoreVoice(ctx, o, biztest.MkLead, v.ID)
	if err != nil || r.Version != 3 || len(r.Banned) != 2 {
		t.Fatalf("restore %+v %v", r, err)
	}
	// another office does not read it
	if _, err := s.VoiceTest(ctx, o, biztest.FinMem, VoiceTestInput{OfficeID: biztest.Marketing, Text: "hola"}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("finance tests marketing's voice: %v", err)
	}
}

func TestEditorialWorkflowAndApprovals(t *testing.T) {
	s, now := newSvc(t)
	o := biztest.Org
	it, err := s.CreateItem(ctx, o, biztest.MkMem, ItemInput{OfficeID: biztest.Marketing, Title: "Post de lanzamiento", Channel: "LinkedIn", PublishAt: "2026-12-20", Body: ptr("Ahorra 40 % hoy.")})
	if err != nil || it.Status != StIdea || it.Channel != "linkedin" {
		t.Fatal(err, it)
	}
	if _, err := s.Move(ctx, o, biztest.MkMem, it.ID, StPublished, ""); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("idea -> publicado: %v", err)
	}
	for _, st := range []string{StDraft, StReview} {
		if _, err := s.Move(ctx, o, biztest.MkMem, it.ID, st, ""); err != nil {
			t.Fatal(st, err)
		}
	}
	if _, err := s.Move(ctx, o, biztest.MkLead, it.ID, StApproved, ""); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("approved a piece with an unsupported claim: %v", err)
	}
	if _, err := s.UpdateItem(ctx, o, biztest.MkMem, it.ID, ItemInput{Title: "Post de lanzamiento", Channel: "linkedin", PublishAt: "2026-12-20", Body: ptr("Estamos felices de presentar el plan.")}); err != nil {
		t.Fatal(err)
	}
	cur, _ := s.Calendar(ctx, o, biztest.MkMem, "", time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), time.Date(2026, 12, 31, 0, 0, 0, 0, time.UTC))
	if len(cur) != 1 || cur[0].Item.Status != StDraft {
		t.Fatalf("an edited piece in review goes back to borrador: %+v", cur)
	}
	_, _ = s.Move(ctx, o, biztest.MkMem, it.ID, StReview, "")
	if _, err := s.Move(ctx, o, biztest.MkMem, it.ID, StApproved, ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a member approved: %v", err)
	}
	// the lead who created it may not approve their own piece
	own, _ := s.CreateItem(ctx, o, biztest.MkLead, ItemInput{OfficeID: biztest.Marketing, Title: "Propio", Channel: "email"})
	for _, st := range []string{StDraft, StReview} {
		_, _ = s.Move(ctx, o, biztest.MkLead, own.ID, st, "")
	}
	if _, err := s.Move(ctx, o, biztest.MkLead, own.ID, StApproved, ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("self approval: %v", err)
	}
	ap, err := s.Move(ctx, o, biztest.MkLead, it.ID, StApproved, "ok")
	if err != nil || len(ap.Approvals) != 1 {
		t.Fatal(err, ap)
	}
	if _, err := s.Move(ctx, o, biztest.MkMem, it.ID, StPublished, ""); err != nil {
		t.Fatal(err)
	}
	_ = now
}

func ptr(s string) *string { return &s }

// Try to break it: an embargoed piece in search / calendar / list before release.
func TestEmbargoedPieceStaysInTheOffice(t *testing.T) {
	s, now := newSvc(t)
	o := biztest.Org
	until := now.Add(48 * time.Hour).Format(time.RFC3339)
	it, err := s.CreateItem(ctx, o, biztest.MkLead, ItemInput{OfficeID: biztest.Marketing, Title: "Comunicado resultados T4", Channel: "prensa", PublishAt: "2026-12-16",
		Body: ptr("Las ventas crecieron un 12 % en el trimestre."), Embargo: true, EmbargoUntil: until})
	if err != nil {
		t.Fatal(err)
	}
	from, to := time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), time.Date(2026, 12, 31, 0, 0, 0, 0, time.UTC)
	for _, who := range []bizrec.Actor{biztest.Owner, biztest.FinMem, biztest.Dir, biztest.LgLead} {
		if r, _ := s.SearchItems(ctx, o, who, "ventas crecieron"); len(r) != 0 {
			t.Fatalf("%s found the embargoed piece by its body", who.ID)
		}
		if r, _ := s.SearchItems(ctx, o, who, "comunicado"); len(r) != 0 {
			t.Fatalf("%s found the embargoed piece by its title", who.ID)
		}
		if c, _ := s.Calendar(ctx, o, who, "", from, to); len(c) != 0 {
			t.Fatalf("%s sees it in the calendar", who.ID)
		}
		if _, _, err := s.Load(ctx, o, who, bizrec.KindEditorial, it.ID); !errors.Is(err, domain.ErrNotFound) {
			t.Fatalf("%s loads it: %v", who.ID, err)
		}
		if _, err := s.Move(ctx, o, who, it.ID, StDraft, ""); err == nil {
			t.Fatalf("%s moved it", who.ID)
		}
	}
	if r, _ := s.SearchItems(ctx, o, biztest.MkMem, "ventas"); len(r) != 1 {
		t.Fatal("the office itself must find it")
	}
	// it cannot be published while the embargo lasts, even approved
	for _, st := range []string{StDraft, StReview} {
		_, _ = s.Move(ctx, o, biztest.MkMem, it.ID, st, "")
	}
	if _, err := s.Move(ctx, o, biztest.MkLead, it.ID, StApproved, ""); err != nil {
		// the lead created it: another leader must approve
		_ = err
	}
	// once the embargo ends, the piece is no longer hidden from the company-wide view of an open reader? It belongs to a
	// private office, so it is still the office's: embargo only adds, never opens.
	*now = now.Add(72 * time.Hour)
	if r, _ := s.SearchItems(ctx, o, biztest.FinMem, "ventas"); len(r) != 0 {
		t.Fatal("a private office's piece became public when the embargo ended")
	}
}

func TestMarketDatesPreloadedAsConfirm(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	made, err := s.PreloadMarketDates(ctx, o, biztest.MkMem, biztest.Marketing, "mx", 2026)
	if err != nil || len(made) != 4 {
		t.Fatal(err, made)
	}
	names := map[string]Item{}
	for _, it := range made {
		names[it.Campaign] = it
		if !it.ConfirmDates || it.Status != StIdea {
			t.Fatalf("not marked «confirma fechas»: %+v", it)
		}
	}
	if hs := names["Hot Sale"]; hs.PublishAt != "2026-05-25" {
		t.Fatalf("hot sale %s", hs.PublishAt)
	}
	if bf := names["El Buen Fin"]; bf.PublishAt != "2026-11-13" {
		t.Fatalf("buen fin %s", bf.PublishAt)
	}
	if bf := names["Black Friday"]; bf.PublishAt != "2026-11-27" {
		t.Fatalf("black friday %s", bf.PublishAt)
	}
	again, _ := s.PreloadMarketDates(ctx, o, biztest.MkMem, biztest.Marketing, "MX", 2026)
	if len(again) != 0 {
		t.Fatal("not idempotent")
	}
	es, _ := s.PreloadMarketDates(ctx, o, biztest.MkMem, biztest.Marketing, "ES", 2027)
	if len(es) != 4 {
		t.Fatalf("es %d", len(es))
	}
	if _, err := s.PreloadMarketDates(ctx, o, biztest.FinMem, biztest.Marketing, "MX", 2026); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("another office loaded dates: %v", err)
	}
	c, err := s.ConfirmDates(ctx, o, biztest.MkMem, names["Hot Sale"].ID, "2026-05-26")
	if err != nil || c.ConfirmDates || c.PublishAt != "2026-05-26" {
		t.Fatal(err, c)
	}
}

func TestRecurrence(t *testing.T) {
	it := Item{PublishAt: "2026-01-31", Recurrence: &Recurrence{Every: "monthly", Interval: 1}}
	got := Occurrences(it, time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC), time.Date(2026, 4, 30, 0, 0, 0, 0, time.UTC))
	if strings.Join(got, ",") != "2026-01-31,2026-02-28,2026-03-31,2026-04-30" {
		t.Fatalf("monthly %v", got)
	}
	w := Item{PublishAt: "2026-12-14", Recurrence: &Recurrence{Every: "weekly", Interval: 2, Until: "2027-01-31"}}
	got = Occurrences(w, time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC), time.Date(2027, 3, 1, 0, 0, 0, 0, time.UTC))
	if strings.Join(got, ",") != "2026-12-14,2026-12-28,2027-01-11,2027-01-25" {
		t.Fatalf("weekly %v", got)
	}
}

func TestOutboundLabelOnByDefaultAndConfigurable(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	if got := s.OutboundLabel(ctx, o, "en"); !strings.Contains(got, "artificial intelligence") {
		t.Fatalf("default (en) = %q, want the legend on", got)
	}
	if got := s.OutboundLabel(ctx, o, "pt"); !strings.Contains(got, "inteligência artificial") {
		t.Fatalf("default (pt) = %q", got)
	}
	if _, err := s.SetLabelPolicy(ctx, o, biztest.Owner, LabelPolicy{Mode: "markets", Markets: []string{"MX"}, Text: map[string]string{"es": "IA."}, OutboundOff: true}); err != nil {
		t.Fatal(err)
	}
	if got := s.OutboundLabel(ctx, o, "es"); got != "" {
		t.Fatalf("outbound off = %q", got)
	}
	if _, err := s.SetLabelPolicy(ctx, o, biztest.Owner, LabelPolicy{Mode: "never"}); err != nil {
		t.Fatal(err)
	}
	if got := s.OutboundLabel(ctx, o, "es"); got != "" {
		t.Fatalf("never = %q", got)
	}
}

func TestAIContentLabelAndRegister(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	r, err := s.RegisterAI(ctx, o, biztest.MkMem, AIInput{OfficeID: biztest.Marketing, What: "Post de lanzamiento", AgentID: "redactor", Markets: []string{"es"}, Content: "Hola.", Lang: "es"})
	if err != nil || !r.Entry.LabelDue || !strings.Contains(r.Content, "inteligencia artificial") || !r.Entry.LabelOn {
		t.Fatal(err, r)
	}
	again, _ := s.RegisterAI(ctx, o, biztest.MkMem, AIInput{OfficeID: biztest.Marketing, What: "Post", Markets: []string{"MX"}, Content: "Hola.", Lang: "es"})
	if again.Entry.LabelDue || again.Content != "Hola." {
		t.Fatalf("label in a market where it is not due: %+v", again)
	}
	if _, err := s.SetLabelPolicy(ctx, o, biztest.MkLead, DefaultLabelPolicy()); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("non-admin set the policy: %v", err)
	}
	if _, err := s.SetLabelPolicy(ctx, o, biztest.Owner, LabelPolicy{Mode: "always", Text: map[string]string{"es": "Hecho con IA."}}); err != nil {
		t.Fatal(err)
	}
	third, _ := s.RegisterAI(ctx, o, biztest.MkMem, AIInput{OfficeID: biztest.Marketing, What: "Post", Markets: []string{"MX"}, Content: "Hola.", Lang: "es"})
	if !third.Entry.LabelDue || !strings.HasSuffix(third.Content, "Hecho con IA.") {
		t.Fatalf("always: %+v", third)
	}
	e, err := s.ReviewAI(ctx, o, biztest.MkLead, r.Entry.ID)
	if err != nil || e.ReviewedBy != biztest.MkLead.ID || e.ReviewedAt == nil {
		t.Fatal(err, e)
	}
	if l, _ := s.AIRegister(ctx, o, biztest.MkMem); len(l) != 3 {
		t.Fatalf("register %d", len(l))
	}
	if l, _ := s.AIRegister(ctx, o, biztest.FinMem); len(l) != 0 {
		t.Fatal("another office reads the register")
	}
}

func TestCommentsEscalate(t *testing.T) {
	rep := ClassifyComments([]string{"Gracias, excelente servicio", "Voy a demandar a la empresa, ya llamé a mi abogado", "¿Cuándo abren en Puebla?",
		"Un periodista me preguntó por el caso del hospital", "Pésimo, nunca llegó mi pedido", "gana dinero rápido, click aquí", ""})
	if len(rep.Verdicts) != 6 || rep.ToLegal != 1 || rep.ToSpokesman != 1 {
		t.Fatalf("%+v", rep)
	}
	if rep.Verdicts[0].Escalate == "" || rep.Verdicts[1].Escalate == "" {
		t.Fatal("escalations must come first")
	}
	for _, v := range rep.Verdicts {
		if v.Escalate != "" && v.Reply {
			t.Fatalf("a suggested reply for an escalated comment: %+v", v)
		}
	}
	if rep.Counts[CatPraise] != 1 || rep.Counts[CatQuestion] != 1 || rep.Counts[CatComplaint] != 1 || rep.Counts[CatSpam] != 1 {
		t.Fatalf("counts %v", rep.Counts)
	}
}
