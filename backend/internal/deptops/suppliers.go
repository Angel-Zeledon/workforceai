package deptops

import (
	"context"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/finrules"
)

// The supplier file (P5): who the supplier is, its tax id checked at format level («sin verificar» against the
// authority), and the documents it must keep valid (tax certificate, insurance, REPSE registration in Mexico for
// suppliers that provide services, contract) with their expiry. A supplier whose required document is missing or has
// expired cannot be used in a purchase order (orders.go), and the owner is told before it happens.
//
// What a document is called and when it expires are the company's own data. Nothing here says what the law requires of
// a supplier: «revisa con tu asesor».

// Document types.
const (
	DocTax       = "tax_certificate"
	DocInsurance = "insurance"
	DocREPSE     = "repse"
	DocContract  = "contract"
	DocBank      = "bank_certificate"
	DocOther     = "other"
)

var docTypes = map[string]bool{DocTax: true, DocInsurance: true, DocREPSE: true, DocContract: true, DocBank: true, DocOther: true}

// types that are worthless without a date of expiry
var needsExpiry = map[string]bool{DocInsurance: true, DocREPSE: true}

// Document states (computed, never stored).
const (
	DocValid         = "valid"
	DocExpiring      = "expiring" // expires within ExpiringDays
	DocExpired       = "expired"
	DocNoExpiry      = "no_expiry"      // valid, the type does not need a date
	DocExpiryMissing = "expiry_missing" // the type needs a date and has none: it counts as not valid
)

// ExpiringDays is how many days before its expiry a document is shown as «expiring».
const ExpiringDays = 30

// ReminderDays are the thresholds (days before expiry) at which the owner is told once.
var ReminderDays = []int{30, 15, 7, 0}

// SupplierDoc is one document of the supplier file.
type SupplierDoc struct {
	ID       string `json:"id"`
	Type     string `json:"type"`
	Number   string `json:"number,omitempty"`
	Issued   string `json:"issued,omitempty"`
	Expires  string `json:"expires,omitempty"`
	Ref      string `json:"ref,omitempty"` // where the copy is kept (a path of the drive)
	Reminded []int  `json:"reminded,omitempty"`
	// filled when reading
	Status   string `json:"status,omitempty"`
	DaysLeft int    `json:"days_left,omitempty"`
	// Inherited: the document comes from the company-wide supplier file (read-only in the department).
	Inherited bool `json:"inherited,omitempty"`
}

// Supplier is a supplier file.
type Supplier struct {
	ID       string `json:"id"`
	OfficeID string `json:"office_id"`
	Name     string `json:"name"`
	Country  string `json:"country"` // ISO
	TaxID    string `json:"tax_id"`
	// OrgSupplierID links a department file to the company-wide one (OfficeID ""): its documents count here too and a
	// block there blocks here. The department can still add its own documents.
	OrgSupplierID string `json:"org_supplier_id,omitempty"`
	OwnerID       string `json:"owner_id,omitempty"` // the buyer who answers for the file: the one told when a document is about to expire
	// Services: the supplier provides services or specialised works. In Mexico that is what makes its REPSE registration
	// a document to keep (revisa con tu asesor): the company says it, the file does not decide it.
	Services      bool          `json:"services"`
	NeedInsurance bool          `json:"need_insurance"`
	NeedContract  bool          `json:"need_contract"`
	Blocked       bool          `json:"blocked"`
	BlockedReason string        `json:"blocked_reason,omitempty"`
	Docs          []SupplierDoc `json:"docs"`
	// filled when reading
	TaxIDCheck *finrules.TaxIDResult `json:"tax_id_check,omitempty"`
	Required   []string              `json:"required,omitempty"`
	Missing    []string              `json:"missing,omitempty"`
	Expired    []string              `json:"expired,omitempty"`
	Expiring   []string              `json:"expiring,omitempty"`
	Usable     bool                  `json:"usable"`
}

// SupplierInput creates or updates a supplier (documents are added apart).
type SupplierInput struct {
	OrgSupplierID string `json:"org_supplier_id"` // reuse the company-wide file: name, country and tax id come from it
	OfficeID      string `json:"office_id"`
	Name          string `json:"name"`
	Country       string `json:"country"`
	TaxID         string `json:"tax_id"`
	OwnerID       string `json:"owner_id"`
	Services      bool   `json:"services"`
	NeedInsurance bool   `json:"need_insurance"`
	NeedContract  bool   `json:"need_contract"`
}

func supplierOf(r bizrec.Record) Supplier {
	var s Supplier
	_ = r.Decode(&s)
	s.ID, s.OfficeID = r.ID, r.OfficeID
	return s
}

func (s *Service) putSupplier(ctx context.Context, org string, a bizrec.Actor, sp Supplier) error {
	st := "active"
	if sp.Blocked {
		st = "blocked"
	}
	sp.TaxIDCheck, sp.Required, sp.Missing, sp.Expired, sp.Expiring, sp.Usable = nil, nil, nil, nil, nil, false
	for i := range sp.Docs {
		sp.Docs[i].Status, sp.Docs[i].DaysLeft = "", 0
	}
	return s.putRec(ctx, org, bizrec.Record{ID: sp.ID, Kind: KindSupplier, OfficeID: sp.OfficeID, Status: st, CreatedBy: a.ID, CreatedAt: s.Clock(), UpdatedAt: s.Clock()}, sp)
}

// docState is the state of a document on a given day.
func docState(d SupplierDoc, on time.Time) (string, int) {
	if strings.TrimSpace(d.Expires) == "" {
		if needsExpiry[d.Type] {
			return DocExpiryMissing, 0
		}
		return DocNoExpiry, 0
	}
	e, ok := parseDay(d.Expires)
	if !ok {
		return DocExpiryMissing, 0
	}
	left := int(e.Sub(on).Hours() / 24)
	switch {
	case left < 0:
		return DocExpired, left
	case left <= ExpiringDays:
		return DocExpiring, left
	}
	return DocValid, left
}

func docUsable(state string) bool {
	return state == DocValid || state == DocExpiring || state == DocNoExpiry
}

// Evaluate fills the computed parts of a supplier file for a day: the state of each document, what is required, what is
// missing or expired, and whether the supplier may be used in an order on that day.
func (s *Service) Evaluate(ctx context.Context, sp Supplier, on time.Time) Supplier {
	req := []string{DocTax}
	if strings.EqualFold(sp.Country, "MX") && sp.Services {
		req = append(req, DocREPSE)
	}
	if sp.NeedInsurance {
		req = append(req, DocInsurance)
	}
	if sp.NeedContract {
		req = append(req, DocContract)
	}
	sp.Required = req
	best := map[string]bool{} // a type is covered when at least one document of it is usable on that day
	seen := map[string]bool{}
	for i := range sp.Docs {
		d := &sp.Docs[i]
		d.Status, d.DaysLeft = docState(*d, on)
		seen[d.Type] = true
		if docUsable(d.Status) {
			best[d.Type] = true
		}
		if d.Status == DocExpiring {
			sp.Expiring = append(sp.Expiring, d.Type)
		}
	}
	for _, t := range req {
		switch {
		case best[t]:
		case seen[t]:
			sp.Expired = append(sp.Expired, t)
		default:
			sp.Missing = append(sp.Missing, t)
		}
	}
	sp.Usable = !sp.Blocked && len(sp.Missing) == 0 && len(sp.Expired) == 0
	if chk := finrules.CheckTaxID(ctx, nil, sp.Country, sp.TaxID); sp.TaxID != "" {
		sp.TaxIDCheck = &chk
	}
	return sp
}

// evaluate is Evaluate over the file as the department sees it: the documents of the company-wide file it links to are
// added (never stored here), a block there blocks here, and what the company-wide file requires is required here.
func (s *Service) evaluate(ctx context.Context, org string, sp Supplier, on time.Time) Supplier {
	if sp.OrgSupplierID != "" {
		if r, err := s.Store.Get(ctx, org, sp.OrgSupplierID); err == nil && r.Kind == KindSupplier && r.OfficeID == "" {
			o := supplierOf(r)
			docs := append([]SupplierDoc(nil), sp.Docs...)
			for _, d := range o.Docs {
				d.Inherited = true
				docs = append(docs, d)
			}
			sp.Docs = docs
			sp.Services, sp.NeedInsurance, sp.NeedContract = sp.Services || o.Services, sp.NeedInsurance || o.NeedInsurance, sp.NeedContract || o.NeedContract
			if o.Blocked {
				sp.Blocked = true
				if sp.BlockedReason == "" {
					sp.BlockedReason = o.BlockedReason
				}
			}
		}
	}
	return s.Evaluate(ctx, sp, on)
}

// orgFileOK: who keeps the company-wide supplier file (the hook of the wiring, else the administrators).
func (s *Service) orgFileOK(ctx context.Context, org string, a bizrec.Actor) bool {
	if s.OrgFile != nil {
		return s.OrgFile(ctx, org, a) || a.Admin
	}
	return s.View(ctx, org).Lead(a, "")
}

// canEdit: members of the department, or the keepers of the company-wide file for a company-wide supplier.
func (s *Service) canEdit(ctx context.Context, org string, a bizrec.Actor, office string, lead bool) error {
	if office == "" {
		if !s.orgFileOK(ctx, org, a) {
			return forbidden("org_file_only")
		}
		return nil
	}
	if lead {
		_, err := s.leadOf(ctx, org, a, office)
		return err
	}
	_, err := s.memberOf(ctx, org, a, office)
	return err
}

// SaveSupplier creates or updates a supplier file. Members of the department. A tax id with a wrong shape is kept but
// the file shows it; it never silently passes as checked.
func (s *Service) SaveSupplier(ctx context.Context, org string, a bizrec.Actor, id string, in SupplierInput) (Supplier, error) {
	if err := s.canEdit(ctx, org, a, in.OfficeID, false); err != nil {
		return Supplier{}, err
	}
	if in.OrgSupplierID != "" {
		if in.OfficeID == "" {
			return Supplier{}, invalid("office_required")
		}
		r, err := s.Store.Get(ctx, org, in.OrgSupplierID)
		if err != nil || r.Kind != KindSupplier || r.OfficeID != "" {
			return Supplier{}, notFound("supplier_not_found")
		}
		o := supplierOf(r)
		in.Name, in.Country, in.TaxID = o.Name, o.Country, o.TaxID
		if id == "" {
			existing, _ := s.Store.List(ctx, org, KindSupplier)
			for _, x := range existing {
				if e := supplierOf(x); e.OfficeID == in.OfficeID && e.OrgSupplierID == in.OrgSupplierID {
					return Supplier{}, conflict("supplier_linked")
				}
			}
		}
	}
	name, err := s.Clean("name", in.Name, 160, true)
	if err != nil {
		return Supplier{}, invalid("name_required")
	}
	cc := strings.ToUpper(strings.TrimSpace(in.Country))
	if len(cc) != 2 {
		return Supplier{}, invalid("country_invalid")
	}
	sp := Supplier{ID: bizrec.NewID(), OfficeID: in.OfficeID, Docs: []SupplierDoc{}}
	if id != "" {
		old, err := s.supplierFor(ctx, org, a, id)
		if err != nil {
			return Supplier{}, err
		}
		if old.OfficeID != in.OfficeID {
			return Supplier{}, invalid("office_immutable")
		}
		sp = old
	}
	sp.Name, sp.Country, sp.TaxID = name, cc, finrules.NormalizeTaxID(in.TaxID)
	if id == "" {
		sp.OrgSupplierID = in.OrgSupplierID
	}
	sp.OwnerID, sp.Services, sp.NeedInsurance, sp.NeedContract = strings.TrimSpace(in.OwnerID), in.Services, in.NeedInsurance, in.NeedContract
	if err := s.putSupplier(ctx, org, a, sp); err != nil {
		return Supplier{}, err
	}
	s.Log(ctx, org, a, "deptops.supplier.save", sp.ID, map[string]any{"country": cc})
	return s.evaluate(ctx, org, sp, today(s.Core)), nil
}

func (s *Service) supplierFor(ctx context.Context, org string, a bizrec.Actor, id string) (Supplier, error) {
	r, _, err := s.Load(ctx, org, a, KindSupplier, id)
	if err != nil {
		return Supplier{}, notFound("supplier_not_found")
	}
	return supplierOf(r), nil
}

// DocInput adds a document to the file.
type DocInput struct {
	Type    string `json:"type"`
	Number  string `json:"number"`
	Issued  string `json:"issued"`
	Expires string `json:"expires"`
	Ref     string `json:"ref"`
}

// AddDoc adds a document to a supplier file. A type that needs an expiry date is refused without it.
func (s *Service) AddDoc(ctx context.Context, org string, a bizrec.Actor, supplierID string, in DocInput) (Supplier, error) {
	sp, err := s.supplierFor(ctx, org, a, supplierID)
	if err != nil {
		return Supplier{}, err
	}
	if err := s.canEdit(ctx, org, a, sp.OfficeID, false); err != nil {
		return Supplier{}, err
	}
	if !docTypes[in.Type] {
		return Supplier{}, invalid("doc_type_invalid")
	}
	d := SupplierDoc{ID: bizrec.NewID(), Type: in.Type}
	if d.Number, err = s.Clean("number", in.Number, 80, false); err != nil {
		return Supplier{}, invalid("doc_invalid")
	}
	if d.Ref, err = s.Clean("ref", in.Ref, 300, false); err != nil {
		return Supplier{}, invalid("doc_invalid")
	}
	for _, p := range []struct {
		src string
		dst *string
	}{{in.Issued, &d.Issued}, {in.Expires, &d.Expires}} {
		if strings.TrimSpace(p.src) == "" {
			continue
		}
		t, ok := parseDay(p.src)
		if !ok {
			return Supplier{}, invalid("date_invalid")
		}
		*p.dst = fmtDay(t)
	}
	if needsExpiry[d.Type] && d.Expires == "" {
		return Supplier{}, invalid("expiry_required", "type", d.Type)
	}
	if d.Issued != "" && d.Expires != "" && d.Expires < d.Issued {
		return Supplier{}, invalid("date_invalid")
	}
	if len(sp.Docs) >= 60 {
		return Supplier{}, invalid("too_many_docs")
	}
	sp.Docs = append(sp.Docs, d)
	if err := s.putSupplier(ctx, org, a, sp); err != nil {
		return Supplier{}, err
	}
	s.Log(ctx, org, a, "deptops.supplier.doc", sp.ID, map[string]any{"type": d.Type})
	return s.evaluate(ctx, org, sp, today(s.Core)), nil
}

// RemoveDoc takes a document out of the file.
func (s *Service) RemoveDoc(ctx context.Context, org string, a bizrec.Actor, supplierID, docID string) (Supplier, error) {
	sp, err := s.supplierFor(ctx, org, a, supplierID)
	if err != nil {
		return Supplier{}, err
	}
	if err := s.canEdit(ctx, org, a, sp.OfficeID, false); err != nil {
		return Supplier{}, err
	}
	kept := sp.Docs[:0]
	for _, d := range sp.Docs {
		if d.ID != docID {
			kept = append(kept, d)
		}
	}
	sp.Docs = kept
	if err := s.putSupplier(ctx, org, a, sp); err != nil {
		return Supplier{}, err
	}
	s.Log(ctx, org, a, "deptops.supplier.doc_remove", sp.ID, nil)
	return s.evaluate(ctx, org, sp, today(s.Core)), nil
}

// SetBlocked blocks or unblocks a supplier. Leaders only; blocking needs the reason (a code or a short text).
func (s *Service) SetBlocked(ctx context.Context, org string, a bizrec.Actor, supplierID string, blocked bool, reason string) (Supplier, error) {
	sp, err := s.supplierFor(ctx, org, a, supplierID)
	if err != nil {
		return Supplier{}, err
	}
	if err := s.canEdit(ctx, org, a, sp.OfficeID, true); err != nil {
		return Supplier{}, err
	}
	r, err := s.Clean("reason", reason, 300, blocked)
	if err != nil {
		return Supplier{}, invalid("reason_required")
	}
	sp.Blocked, sp.BlockedReason = blocked, r
	if !blocked {
		sp.BlockedReason = ""
	}
	if err := s.putSupplier(ctx, org, a, sp); err != nil {
		return Supplier{}, err
	}
	s.Log(ctx, org, a, "deptops.supplier.block", sp.ID, map[string]any{"blocked": blocked})
	return s.evaluate(ctx, org, sp, today(s.Core)), nil
}

// Suppliers lists the supplier files of a department, those that need attention first.
func (s *Service) Suppliers(ctx context.Context, org string, a bizrec.Actor, office string) ([]Supplier, error) {
	if _, err := s.memberOf(ctx, org, a, office); err != nil {
		return nil, err
	}
	all, _, err := s.ListVisible(ctx, org, a, KindSupplier)
	if err != nil {
		return nil, err
	}
	out := []Supplier{}
	for _, r := range all {
		if sp := supplierOf(r); sp.OfficeID == office {
			out = append(out, s.evaluate(ctx, org, sp, today(s.Core)))
		}
	}
	sortBy(out, func(x, y Supplier) bool {
		if x.Usable != y.Usable {
			return !x.Usable
		}
		return bizrec.Fold(x.Name) < bizrec.Fold(y.Name)
	})
	return out, nil
}

// OrgSuppliers lists the company-wide supplier files the departments can reuse. Everybody in the company may read them
// (names, tax ids and the validity of the documents); only the keepers of the file change them.
func (s *Service) OrgSuppliers(ctx context.Context, org string, a bizrec.Actor) ([]Supplier, error) {
	all, err := s.Store.List(ctx, org, KindSupplier)
	if err != nil {
		return nil, err
	}
	out := []Supplier{}
	for _, r := range all {
		if sp := supplierOf(r); sp.OfficeID == "" {
			out = append(out, s.Evaluate(ctx, sp, today(s.Core)))
		}
	}
	sortBy(out, func(x, y Supplier) bool { return bizrec.Fold(x.Name) < bizrec.Fold(y.Name) })
	return out, nil
}

// Supplier returns one file.
func (s *Service) Supplier(ctx context.Context, org string, a bizrec.Actor, id string) (Supplier, error) {
	sp, err := s.supplierFor(ctx, org, a, id)
	if err != nil {
		return Supplier{}, err
	}
	return s.evaluate(ctx, org, sp, today(s.Core)), nil
}

// ScanSuppliers tells the owner of a supplier file (and the leaders of the department, through Leads) once per
// threshold when a required document is about to expire or has expired, so an expiry is never discovered at the moment
// of the order. It returns how many reminders went out.
func (s *Service) ScanSuppliers(ctx context.Context, org string, leads func(office string) []string) (int, error) {
	all, err := s.Store.List(ctx, org, KindSupplier)
	if err != nil {
		return 0, err
	}
	td := today(s.Core)
	sent := 0
	for _, r := range all {
		sp := supplierOf(r)
		changed := false
		for i := range sp.Docs {
			d := &sp.Docs[i]
			if d.Expires == "" {
				continue
			}
			_, left := docState(*d, td)
			e, _ := parseDay(d.Expires)
			left = int(e.Sub(td).Hours() / 24)
			due := -1
			for _, th := range ReminderDays {
				if left <= th && !containsInt(d.Reminded, th) {
					due = th
				}
			}
			if due < 0 {
				continue
			}
			for _, th := range ReminderDays {
				if left <= th && !containsInt(d.Reminded, th) {
					d.Reminded = append(d.Reminded, th)
				}
			}
			to := []string{sp.OwnerID}
			if leads != nil {
				to = append(to, leads(sp.OfficeID)...)
			}
			title := "supplier_doc_expiring"
			if left < 0 {
				title = "supplier_doc_expired"
			}
			s.notify(ctx, org, Notice{To: uniq(to), Title: title, Body: sp.Name + "|" + d.Type + "|" + d.Expires, URL: "/departamento/" + sp.OfficeID + "?tab=work"})
			sent++
			changed = true
		}
		if changed {
			if err := s.putSupplier(ctx, org, bizrec.Actor{ID: "system"}, sp); err != nil {
				return sent, err
			}
		}
	}
	return sent, nil
}

func containsInt(l []int, v int) bool {
	for _, x := range l {
		if x == v {
			return true
		}
	}
	return false
}

// ScanAll runs every scan of the package for the organizations of Orgs.
func (s *Service) ScanAll(ctx context.Context, leads func(org, office string) []string) (int, error) {
	if s.Orgs == nil {
		return 0, nil
	}
	total := 0
	for _, org := range s.Orgs(ctx) {
		var l func(string) []string
		if leads != nil {
			o := org
			l = func(office string) []string { return leads(o, office) }
		}
		n1, err := s.ScanSuppliers(ctx, org, l)
		if err != nil {
			return total, err
		}
		n2, err := s.ScanClose(ctx, org)
		if err != nil {
			return total, err
		}
		total += n1 + n2
	}
	return total, nil
}
