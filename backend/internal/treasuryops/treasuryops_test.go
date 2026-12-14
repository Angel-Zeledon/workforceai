package treasuryops

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/bankstmt"
	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/bizrec/biztest"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

var ctx = context.Background()

const (
	tre = "d-tre"
	ven = "d-ven"
)

var (
	lead  = bizrec.Actor{ID: "u-lead"}
	prep  = bizrec.Actor{ID: "u-prep"}
	ap1   = bizrec.Actor{ID: "u-ap1"}
	ap2   = bizrec.Actor{ID: "u-ap2"}
	rel   = bizrec.Actor{ID: "u-rel"}
	sales = bizrec.Actor{ID: "u-sales"}
)

func newSvc(t *testing.T) (*Service, *time.Time) {
	now := time.Date(2026, 12, 14, 10, 0, 0, 0, time.UTC)
	core := biztest.CoreFor(t, &now, biztest.Trade{
		Depts: []offices.Dept{{ID: tre, Name: "Tesorería", HeadUser: "u-lead"}, {ID: ven, Name: "Ventas", HeadUser: "u-vlead"}},
		Place: map[string]string{"u-lead": tre, "u-prep": tre, "u-ap1": tre, "u-ap2": tre, "u-rel": tre, "u-sales": ven, "u-vlead": ven},
		People: []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-lead"}, {UserID: "u-prep"}, {UserID: "u-ap1"}, {UserID: "u-ap2"},
			{UserID: "u-rel"}, {UserID: "u-sales"}, {UserID: "u-vlead"}},
	})
	return New(core), &now
}

func is(err error, base error, code string) bool {
	c, ok := bizrec.CodeOf(err)
	return errors.Is(err, base) && ok && c == code
}

// A bank account with two signatories, a joint-signature threshold, and a verified beneficiary.
func setup(t *testing.T, s *Service) (Account, Beneficiary) {
	t.Helper()
	acc, err := s.SaveAccount(ctx, biztest.Org, lead, "", AccountInput{OfficeID: tre, Bank: "Banco Ejemplo", Alias: "Operativa MXN", Currency: "mxn", AccountRef: "012345678901234567", JointOver: 500_000,
		Signatories: []Signatory{
			{PersonID: "u-ap1", Name: "Ana", Class: "A", MaxAmount: 2_000_000, From: "2026-01-01", Until: "2027-12-31", Source: "Poder 4521"},
			{PersonID: "u-ap2", Name: "Beto", Class: "B", MaxAmount: 2_000_000, From: "2026-01-01", Until: "2026-12-20", Source: "Poder 4522"},
		}})
	if err != nil {
		t.Fatal(err)
	}
	b, err := s.SaveBeneficiary(ctx, biztest.Org, prep, "", BeneficiaryInput{OfficeID: tre, Name: "Proveedor Uno SA", Bank: "Banco Ejemplo", Currency: "MXN", AccountRef: "000111222333444455"})
	if err != nil {
		t.Fatal(err)
	}
	if b, err = s.VerifyBeneficiary(ctx, biztest.Org, lead, b.ID, Callback{Contact: "Contabilidad del proveedor", Via: "phone"}); err != nil {
		t.Fatal(err)
	}
	return acc, b
}

func TestAccountKeepsOnlyTheLastFourDigits(t *testing.T) {
	s, _ := newSvc(t)
	acc, _ := setup(t, s)
	raw, _ := json.Marshal(acc)
	if acc.Last4 != "4567" || strings.Contains(string(raw), "0123456789") {
		t.Fatalf("the full account number leaked: %s", raw)
	}
}

func TestBatchNeedsThreeDifferentPeopleAndTheRightPowers(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	acc, ben := setup(t, s)
	b, err := s.CreateBatch(ctx, o, prep, BatchInput{OfficeID: tre, Name: "Pagos del 15", AccountID: acc.ID, Lines: []BatchLine{{BeneficiaryID: ben.ID, Amount: 800_000, Ref: "F-100"}}})
	if err != nil || b.Required != 2 {
		t.Fatalf("batch = %+v %v", b, err)
	}
	if b, err = s.Submit(ctx, o, prep, b.ID); err != nil {
		t.Fatal(err)
	}
	// the preparer does not approve
	if _, err := s.Approve(ctx, o, prep, b.ID); !is(err, domain.ErrForbidden, "tre_sod") {
		t.Fatalf("preparer approved: %v", err)
	}
	// somebody without a power on the account does not approve
	if _, err := s.Approve(ctx, o, rel, b.ID); !is(err, domain.ErrForbidden, "tre_no_power") {
		t.Fatalf("a person without power approved: %v", err)
	}
	if b, err = s.Approve(ctx, o, ap1, b.ID); err != nil || b.Status != BatchSubmitted {
		t.Fatalf("first approval: %+v %v", b, err)
	}
	if _, err := s.Approve(ctx, o, ap1, b.ID); !is(err, domain.ErrConflict, "tre_already_approved") {
		t.Fatalf("the same signatory approved twice: %v", err)
	}
	// still not releasable with one of two approvals
	if _, err := s.Release(ctx, o, rel, b.ID, "BANCO-1"); !is(err, domain.ErrConflict, "ofi_bad_state") {
		t.Fatalf("released before the second approval: %v", err)
	}
	if b, err = s.Approve(ctx, o, ap2, b.ID); err != nil || b.Status != BatchApproved {
		t.Fatalf("second approval: %+v %v", b, err)
	}
	// the preparer and the approvers do not release
	for _, who := range []bizrec.Actor{prep, ap1, ap2} {
		if _, err := s.Release(ctx, o, who, b.ID, "BANCO-1"); !is(err, domain.ErrForbidden, "tre_sod") {
			t.Fatalf("%s released: %v", who.ID, err)
		}
	}
	if b, err = s.Release(ctx, o, rel, b.ID, "BANCO-1"); err != nil || b.Status != BatchReleased || b.ReleasedBy != "u-rel" {
		t.Fatalf("release: %+v %v", b, err)
	}
}

func TestAnExpiredPowerStopsTheRelease(t *testing.T) {
	s, now := newSvc(t)
	o := biztest.Org
	acc, ben := setup(t, s)
	b, _ := s.CreateBatch(ctx, o, prep, BatchInput{OfficeID: tre, Name: "x", AccountID: acc.ID, Lines: []BatchLine{{BeneficiaryID: ben.ID, Amount: 900_000, Ref: "F-1"}}})
	b, _ = s.Submit(ctx, o, prep, b.ID)
	s.Approve(ctx, o, ap1, b.ID)
	b, err := s.Approve(ctx, o, ap2, b.ID)
	if err != nil || b.Status != BatchApproved {
		t.Fatalf("approvals: %v", err)
	}
	*now = now.AddDate(0, 0, 10) // Beto's power ended on 2026-12-20
	if _, err := s.Release(ctx, o, rel, b.ID, "R"); !is(err, domain.ErrConflict, "tre_power_expired") {
		t.Fatalf("released with an expired power: %v", err)
	}
	al, _ := s.PowerAlerts(ctx, o, lead, tre, 30)
	if len(al) != 1 || !al[0].Expired || al[0].PersonID != "u-ap2" {
		t.Fatalf("alerts = %+v", al)
	}
}

func TestChangedBankAccountIsNotPayableUntilAnotherPersonVerifies(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	acc, ben := setup(t, s)
	// the bank account of the supplier changes (typical fraud): back to pending, by the preparer
	changed, err := s.SaveBeneficiary(ctx, o, prep, ben.ID, BeneficiaryInput{OfficeID: tre, Name: ben.Name, Bank: "Otro Banco", Currency: "MXN", AccountRef: "999888777666"})
	if err != nil || changed.Status != BenPending || len(changed.History) != 2 {
		t.Fatalf("changed = %+v %v", changed, err)
	}
	b, _ := s.CreateBatch(ctx, o, prep, BatchInput{OfficeID: tre, Name: "x", AccountID: acc.ID, Lines: []BatchLine{{BeneficiaryID: ben.ID, Amount: 100_000, Ref: "F-2"}}})
	if _, err := s.Submit(ctx, o, prep, b.ID); !is(err, domain.ErrConflict, "tre_blocked") {
		t.Fatalf("a changed account was submitted: %v", err)
	}
	if _, err := s.VerifyBeneficiary(ctx, o, prep, ben.ID, Callback{Contact: "x", Via: "phone"}); !is(err, domain.ErrForbidden, "tre_sod") {
		t.Fatalf("who changed the account verified it: %v", err)
	}
	if _, err := s.VerifyBeneficiary(ctx, o, ap1, ben.ID, Callback{Contact: "El proveedor", Via: "email"}); !is(err, domain.ErrInvalid, "tre_bad_callback") {
		t.Fatalf("verified by e-mail: %v", err)
	}
	if _, err := s.VerifyBeneficiary(ctx, o, ap1, ben.ID, Callback{Contact: "El proveedor", Via: "phone"}); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Submit(ctx, o, prep, b.ID); err != nil {
		t.Fatalf("after verification: %v", err)
	}
	// whoever changed the account does not approve its payment either (ap1 verified, did not change: he can; prep cannot)
	if _, err := s.Approve(ctx, o, prep, b.ID); !is(err, domain.ErrForbidden, "tre_sod") {
		t.Fatalf("changer approved: %v", err)
	}
}

func TestADuplicateLineIsBlockedAndARecentOneWarns(t *testing.T) {
	s, now := newSvc(t)
	o := biztest.Org
	acc, ben := setup(t, s)
	line := BatchLine{BeneficiaryID: ben.ID, Amount: 100_000, Ref: "F-9"}
	b, _ := s.CreateBatch(ctx, o, prep, BatchInput{OfficeID: tre, Name: "dup", AccountID: acc.ID, Lines: []BatchLine{line, line}})
	if _, err := s.Submit(ctx, o, prep, b.ID); !is(err, domain.ErrConflict, "tre_blocked") {
		t.Fatalf("duplicate submitted: %v", err)
	}
	ok, _ := s.CreateBatch(ctx, o, prep, BatchInput{OfficeID: tre, Name: "one", AccountID: acc.ID, Lines: []BatchLine{line}})
	s.Submit(ctx, o, prep, ok.ID)
	if ok, err := s.Approve(ctx, o, ap1, ok.ID); err != nil || ok.Status != BatchApproved {
		t.Fatalf("approve: %+v %v", ok, err)
	}
	if _, err := s.Release(ctx, o, rel, ok.ID, "R1"); err != nil {
		t.Fatal(err)
	}
	*now = now.AddDate(0, 0, 3)
	again, _ := s.CreateBatch(ctx, o, prep, BatchInput{OfficeID: tre, Name: "again", AccountID: acc.ID, Lines: []BatchLine{line}})
	_, is2, err := s.GetBatch(ctx, o, prep, again.ID)
	if err != nil || len(is2) != 1 || is2[0].Code != "tre_duplicate_recent" || is2[0].Level != "warn" {
		t.Fatalf("issues = %+v %v", is2, err)
	}
}

func TestAnotherDepartmentDoesNotSeeNorUseTheTreasury(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	acc, ben := setup(t, s)
	b, _ := s.CreateBatch(ctx, o, prep, BatchInput{OfficeID: tre, Name: "x", AccountID: acc.ID, Lines: []BatchLine{{BeneficiaryID: ben.ID, Amount: 1000, Ref: "A"}}})
	if l, _ := s.Accounts(ctx, o, sales, ""); len(l) != 0 {
		t.Fatalf("sales sees accounts: %+v", l)
	}
	if l, _ := s.Batches(ctx, o, sales, ""); len(l) != 0 {
		t.Fatalf("sales sees batches: %+v", l)
	}
	if _, _, err := s.GetBatch(ctx, o, sales, b.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("sales read a batch: %v", err)
	}
	if _, err := s.Approve(ctx, o, sales, b.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("sales approved: %v", err)
	}
	if _, err := s.CreateBatch(ctx, o, sales, BatchInput{OfficeID: tre, Name: "x", AccountID: acc.ID, Lines: []BatchLine{{BeneficiaryID: ben.ID, Amount: 1}}}); !is(err, domain.ErrForbidden, "ofi_other_office") {
		t.Fatalf("sales prepared a batch in treasury: %v", err)
	}
	// a batch cannot use an account of another office
	if _, err := s.CreateBatch(ctx, o, bizrec.Actor{ID: "u-vlead"}, BatchInput{OfficeID: ven, Name: "x", AccountID: acc.ID, Lines: []BatchLine{{BeneficiaryID: ben.ID, Amount: 1}}}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a batch used the account of another office: %v", err)
	}
	// nor can an administrator who belongs to no department prepare in it
	if _, err := s.CreateBatch(ctx, o, bizrec.Actor{ID: "u-owner", Admin: true}, BatchInput{OfficeID: tre, Name: "x", AccountID: acc.ID, Lines: []BatchLine{{BeneficiaryID: ben.ID, Amount: 1}}}); !is(err, domain.ErrForbidden, "ofi_other_office") {
		t.Fatalf("an administrator wrote in a department that is not theirs: %v", err)
	}
	// only the leader changes the signature card
	if _, err := s.SaveAccount(ctx, o, prep, acc.ID, AccountInput{OfficeID: tre, Bank: "B", Alias: "A", Currency: "MXN", Signatories: []Signatory{{PersonID: "u-prep", Unlimited: true}}}); !is(err, domain.ErrForbidden, "ofi_leader_only") {
		t.Fatalf("a member changed the signatories: %v", err)
	}
}

func TestForecastIsDeterministicAndStatesItsAssumptions(t *testing.T) {
	today := time.Date(2026, 12, 14, 0, 0, 0, 0, time.UTC) // a Monday
	in := ForecastInput{Currency: "MXN", Opening: 10_000_000, MinBuffer: 2_000_000, Assumptions: []string{"Cobranza a 30 días"},
		Items: []CashItem{
			{Date: "2026-12-16", Amount: 3_000_000, Kind: ItemAR, Ref: "F-1"},
			{Date: "2026-12-01", Amount: -1_000_000, Kind: ItemAP, Ref: "P-1"},   // overdue payable: week 1
			{Date: "2026-11-20", Amount: 2_000_000, Kind: ItemAR, Ref: "F-0"},    // overdue receivable: delayed 4 weeks
			{Date: "2027-04-30", Amount: 5_000_000, Kind: ItemAR, Ref: "F-late"}, // after week 13: dropped and reported
			{Date: "2026-12-30", Amount: -9_000_000, Kind: ItemAP, Ref: "P-2"},
		},
		Recurring: []Recurring{{Label: "Nómina", Amount: -1_500_000, Every: "monthly", Day: 31}}}
	a, err := Compute(in, today)
	if err != nil {
		t.Fatal(err)
	}
	b, _ := Compute(in, today)
	ja, _ := json.Marshal(a)
	jb, _ := json.Marshal(b)
	if string(ja) != string(jb) || len(a.Weeks) != 13 {
		t.Fatal("not deterministic")
	}
	if a.Weeks[0].Inflows != 3_000_000 || a.Weeks[0].Outflows != -1_000_000 {
		t.Fatalf("week 1 = %+v", a.Weeks[0])
	}
	// the overdue receivable lands in week 4 (4 weeks after the start), flagged
	if a.Weeks[3].Inflows != 2_000_000 {
		t.Fatalf("week 4 = %+v", a.Weeks[3])
	}
	rules := map[string]int{}
	for _, m := range a.Moved {
		rules[m.Rule]++
	}
	if rules["overdue_ap_week1"] != 1 || rules["overdue_ar_delayed"] != 1 || rules["after_horizon"] != 1 {
		t.Fatalf("moved = %+v", a.Moved)
	}
	// the closing balance of the last week equals opening + everything that fell inside the horizon
	var net int64
	for _, w := range a.Weeks {
		net += w.Net
	}
	if a.Weeks[12].Closing != in.Opening+net {
		t.Fatalf("closing %d != %d", a.Weeks[12].Closing, in.Opening+net)
	}
	if len(a.Shortfall) == 0 {
		t.Fatalf("the -9M payment must open a shortfall: %+v", a.Weeks)
	}
}

func TestForecastNeedsAssumptionsAndABranchLeaderReviews(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	if _, err := s.SaveForecast(ctx, o, prep, ForecastInput{OfficeID: tre, Name: "13s", Currency: "MXN", Opening: 1}); !is(err, domain.ErrInvalid, "tre_assumptions_required") {
		t.Fatalf("a forecast without assumptions was saved: %v", err)
	}
	f, err := s.SaveForecast(ctx, o, prep, ForecastInput{OfficeID: tre, Name: "13s", Currency: "MXN", Opening: 1, Assumptions: []string{"x"}})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.ApproveForecast(ctx, o, prep, f.ID); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a member approved the forecast: %v", err)
	}
	if _, err := s.ApproveForecast(ctx, o, lead, f.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.GetForecast(ctx, o, sales, f.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another office read the forecast: %v", err)
	}
}

func TestParseMoneyAndItems(t *testing.T) {
	for in, want := range map[string]int64{"1,234.56": 123456, "1.234,56": 123456, "$ 1 234,50": 123450, "(500.00)": -50000, "1,000": 100000, "12": 1200} {
		if got, ok := ParseMoney(in); !ok || got != want {
			t.Errorf("%q = %d %v, want %d", in, got, ok, want)
		}
	}
	items, skipped, err := ParseItems([]byte("Factura;Cliente;Vencimiento;Importe\nF-1;Acme;2026-12-20;1.500,00\nF-2;Beta;no es fecha;10,00\n"), ItemAR)
	if err != nil || len(items) != 1 || skipped != 1 || items[0].Amount != 150000 || items[0].Ref != "F-1" {
		t.Fatalf("items = %+v %d %v", items, skipped, err)
	}
	ap, _, _ := ParseItems([]byte("Proveedor,Vence,Monto\nUno,2026-12-20,100.00\n"), ItemAP)
	if len(ap) != 1 || ap[0].Amount != -10000 {
		t.Fatalf("payables must pay: %+v", ap)
	}
}

func TestDetectFlagsTheUnusualMovements(t *testing.T) {
	es := []bankstmt.Entry{
		{Date: "2026-12-01", Amount: -100_00, Counterparty: "Proveedor Uno"},
		{Date: "2026-12-02", Amount: -120_00, Counterparty: "Proveedor Uno"},
		{Date: "2026-12-03", Amount: -90_00, Counterparty: "Proveedor Dos"},
		{Date: "2026-12-03", Amount: -90_00, Counterparty: "Proveedor Dos"},          // duplicate
		{Date: "2026-12-05", Amount: -110_00, Counterparty: "Proveedor Uno"},         // Saturday
		{Date: "2026-12-08", Amount: -5_000_000_00, Counterparty: "Cuenta Nueva SA"}, // round, large, new
		{Date: "2026-12-09", Amount: 200_00, Counterparty: "Cliente"},
	}
	fl := Detect(es, ScanOptions{Known: []string{"Proveedor Uno"}})
	got := map[string]bool{}
	for _, f := range fl {
		got[f.Kind] = true
	}
	for _, k := range []string{FlagDuplicate, FlagNonBusiness, FlagNewAccount, FlagRound, FlagOutlier} {
		if !got[k] {
			t.Errorf("missing flag %s in %+v", k, fl)
		}
	}
	for _, f := range fl {
		if f.Kind == FlagNewAccount && f.Counterparty != "Proveedor Dos" && f.Counterparty != "Cuenta Nueva SA" {
			t.Errorf("a known beneficiary was flagged as new: %+v", f)
		}
		if f.Index == 6 {
			t.Errorf("an inflow was flagged: %+v", f)
		}
	}
}

func TestFlagsAreReviewedByAPersonOfTheDepartmentOnly(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	csv := "Fecha,Concepto,Importe\n2026-12-05,Pago Proveedor Z,-1000.00\n"
	sc, err := s.RunScan(ctx, o, prep, tre, []byte(csv), 0)
	if err != nil || len(sc.Flags) == 0 {
		t.Fatalf("scan = %+v %v", sc, err)
	}
	idx := sc.Flags[0].Index
	if _, err := s.ReviewFlag(ctx, o, sales, sc.ID, idx, FlagReviewed, ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("sales reviewed a flag: %v", err)
	}
	if _, err := s.ReviewFlag(ctx, o, prep, sc.ID, idx, FlagDismissed, ""); !is(err, domain.ErrInvalid, "ofi_required") {
		t.Fatalf("dismissed without a reason: %v", err)
	}
	if _, err := s.ReviewFlag(ctx, o, prep, sc.ID, idx, FlagReviewed, ""); err != nil {
		t.Fatal(err)
	}
	sum, _ := s.Summary(ctx, o, prep, tre)
	if sum.FlagsOpen != len(sc.Flags)-1 {
		t.Fatalf("summary = %+v", sum)
	}
}

func TestExposureNeverConvertsWithoutARate(t *testing.T) {
	today := time.Date(2026, 12, 14, 0, 0, 0, 0, time.UTC)
	r, err := Exposure(FXInput{Base: "MXN", Rates: map[string]float64{"USD": 20}, Positions: []Position{
		{Currency: "USD", Amount: 100_000_00, Kind: PosReceivable, Date: "2026-12-30"},
		{Currency: "USD", Amount: 30_000_00, Kind: PosPayable, Date: "2027-02-01"},
		{Currency: "EUR", Amount: 5_000_00, Kind: PosPayable, Date: "2026-12-20"},
		{Currency: "MXN", Amount: 9_999_00, Kind: PosPayable},
	}}, today)
	if err != nil {
		t.Fatal(err)
	}
	if len(r.Lines) != 2 || r.Lines[1].Currency != "USD" || r.Lines[1].Net != 70_000_00 || r.Lines[1].Within30 != 100_000_00 || r.Lines[1].D31to90 != -30_000_00 {
		t.Fatalf("lines = %+v", r.Lines)
	}
	if !r.Lines[0].NoRate || r.Lines[0].NetBase != 0 || len(r.Missing) != 1 || r.Missing[0] != "EUR" {
		t.Fatalf("EUR without rate must not be converted: %+v", r.Lines[0])
	}
	if r.Lines[1].NetBase != 1_400_000_00 || r.Lines[1].Impact != 140_000_00 {
		t.Fatalf("USD = %+v", r.Lines[1])
	}
}
