package api

import (
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strconv"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
	"aiworkforce/backend/internal/policy"
)

// Purchase to pay and the authority matrix (audit «Compras» and «Aprobaciones y control»).
//
//	GET  /finance/authority                  approvals:read        the matrix in force (rows, rates, window)
//	POST /finance/authority/preview          finance|business      multipart «file» (Excel or CSV): rows read and what is wrong; saves nothing
//	POST /finance/authority/import           finance|business      the same file; saved only when the sheet has no errors
//	PUT  /finance/authority/rates            finance|business      {rates: {USD: 18.5}, window_days: 30}
//	GET  /finance/authority/who              approvals:read        ?type=compra&amount=50000&currency=MXN&department=<id or name>&supplier=
//	GET|PUT /finance/tolerances              finance|business      the tolerances of the three-way match
//	POST /finance/threeway                   finance|business      multipart (po, receipt (several), invoice: CFDI XML, Excel or CSV) or JSON
//	POST /finance/threeway/exception         finance|business      the same body plus approver note: lets a blocked invoice through

const p2pMaxBody = 32 << 20

func (s *server) mountP2P(r chi.Router) {
	if s.SoD == nil {
		return
	}
	read := s.can(auth.PermApprovalsRead)
	fin := []auth.Function{auth.FuncFinance, auth.FuncBusiness}
	r.With(read).Get("/finance/authority", s.authGet)
	r.Post("/finance/authority/preview", s.finWrite(s.authPreview, fin...))
	r.Post("/finance/authority/import", s.finWrite(s.authImport, fin...))
	r.Put("/finance/authority/rates", s.finWrite(s.authRates, fin...))
	r.With(read).Get("/finance/authority/who", s.authWho)
	r.Get("/finance/tolerances", s.finWrite(s.tolGet, fin...))
	r.Put("/finance/tolerances", s.finWrite(s.tolPut, fin...))
	r.Post("/finance/threeway", s.finWrite(s.threeWay, fin...))
	r.Post("/finance/threeway/exception", s.finWrite(s.threeWayException, fin...))
}

// authLookup resolves what a sheet names: departments by name or path, people by e-mail or name.
func (s *server) authLookup(r *http.Request) policy.AuthorityLookup {
	ctx := application.WithOrg(r.Context(), s.org(r))
	lk := policy.AuthorityLookup{}
	if s.OrgChart != nil && s.OrgChart.Store != nil {
		if deps, err := s.OrgChart.Store.ListDepartments(ctx, s.org(r)); err == nil {
			byID := map[string]string{}
			parent := map[string]string{}
			for _, d := range deps {
				byID[d.ID] = d.Name
				parent[d.ID] = d.ParentID
			}
			names := map[string][]string{}
			norm := func(x string) string {
				return strings.ToLower(strings.Join(strings.Fields(policy.NormalizeKey(x)), " "))
			}
			for _, d := range deps {
				names[norm(d.Name)] = append(names[norm(d.Name)], d.ID)
				// «Finanzas > Cuentas por pagar»: the names from the root down
				var parts []string
				for id, n := d.ID, 0; id != "" && n < 20; n++ {
					parts = append([]string{byID[id]}, parts...)
					id = parent[id]
				}
				names[norm(strings.Join(parts, " > "))] = append(names[norm(strings.Join(parts, " > "))], d.ID)
				names[norm(d.ID)] = append(names[norm(d.ID)], d.ID)
			}
			lk.Dept = func(text string) (string, bool) {
				t := strings.NewReplacer("›", ">", "/", ">", "»", ">").Replace(text)
				var segs []string
				for _, p := range strings.Split(t, ">") {
					segs = append(segs, strings.TrimSpace(p))
				}
				ids := names[norm(strings.Join(segs, " > "))]
				if len(ids) == 0 {
					ids = names[norm(t)]
				}
				if len(ids) != 1 {
					return "", false // unknown or ambiguous: the sheet must say which
				}
				return ids[0], true
			}
		}
	}
	var ms []auth.Member
	if s.Auth != nil && s.AuthEnabled {
		if p, ok := auth.PrincipalFrom(r.Context()); ok {
			ms, _ = s.Auth.ListMembers(r.Context(), p)
		}
	}
	lk.Person = func(text string) (policy.Approver, bool) {
		t := strings.ToLower(strings.TrimSpace(text))
		for _, m := range ms {
			if t != "" && (strings.ToLower(m.Email) == t || strings.ToLower(strings.TrimSpace(m.Name)) == t) {
				return policy.Approver{Kind: policy.ApproverPerson, Ref: m.UserID}, true
			}
		}
		// a position of the directory («Gerente de compras»): whoever holds it approves; an ambiguous title is not guessed
		if s.Positions != nil {
			if ps := s.Positions.FindByTitle(ctx, s.org(r), text, policy.NormalizeKey); len(ps) == 1 {
				return policy.Approver{Kind: policy.ApproverPosition, Ref: ps[0].ID}, true
			}
		}
		return policy.Approver{}, false
	}
	return lk
}

type authView struct {
	Rows     []policy.AuthorityRow   `json:"rows"`
	Issues   []policy.AuthorityIssue `json:"issues"`
	CanSave  bool                    `json:"can_import"`
	Errors   int                     `json:"errors"`
	Warnings int                     `json:"warnings"`
	Rates    map[string]float64      `json:"rates,omitempty"`
	Window   int                     `json:"window_days"`
	By       string                  `json:"imported_by,omitempty"`
	At       string                  `json:"imported_at,omitempty"`
}

func (s *server) authGet(w http.ResponseWriter, r *http.Request) {
	m := s.SoD.Authority(application.WithOrg(r.Context(), s.org(r)))
	if m == nil {
		writeJSON(w, 200, authView{Rows: []policy.AuthorityRow{}, Issues: []policy.AuthorityIssue{}, Window: 30})
		return
	}
	writeJSON(w, 200, authView{Rows: list(m.Rows), Issues: []policy.AuthorityIssue{}, Rates: m.Rates, Window: m.Window(), By: m.ImportedBy, At: m.ImportedAt})
}

// readFile returns the first uploaded file of the field (name and bytes).
func (s *server) readFile(w http.ResponseWriter, r *http.Request, field string) (string, []byte, bool) {
	r.Body = http.MaxBytesReader(w, r.Body, p2pMaxBody)
	if err := r.ParseMultipartForm(8 << 20); err != nil {
		s.fail(w, domain.ErrInvalid)
		return "", nil, false
	}
	fhs := r.MultipartForm.File[field]
	if len(fhs) == 0 {
		s.fail(w, domain.ErrInvalid)
		return "", nil, false
	}
	f, err := fhs[0].Open()
	if err != nil {
		s.fail(w, domain.ErrInvalid)
		return "", nil, false
	}
	defer f.Close()
	b, err := io.ReadAll(io.LimitReader(f, finrules.MaxMatchFile+1))
	if err != nil || len(b) > finrules.MaxMatchFile {
		s.fail(w, domain.ErrInvalid)
		return "", nil, false
	}
	return fhs[0].Filename, b, true
}

func (s *server) parseAuthority(w http.ResponseWriter, r *http.Request) (policy.AuthorityMatrix, []policy.AuthorityIssue, bool) {
	name, data, ok := s.readFile(w, r, "file")
	if !ok {
		return policy.AuthorityMatrix{}, nil, false
	}
	rows, err := finrules.ReadTable(name, data)
	if err != nil {
		s.fail(w, errInvalidWith(err))
		return policy.AuthorityMatrix{}, nil, false
	}
	cur := "USD"
	if m := s.SoD.Authority(application.WithOrg(r.Context(), s.org(r))); m != nil && len(m.Rows) > 0 {
		cur = m.Rows[0].Currency
	}
	if g := s.SoD.OrgCurrency(application.WithOrg(r.Context(), s.org(r))); g != "" {
		cur = g
	}
	m, issues := policy.ParseAuthorityTable(rows, cur, s.authLookup(r))
	return m, issues, true
}

func authViewOf(m policy.AuthorityMatrix, is []policy.AuthorityIssue) authView {
	v := authView{Rows: list(m.Rows), Issues: list(is), CanSave: !policy.HasErrors(is) && len(m.Rows) > 0, Window: m.Window()}
	for _, i := range is {
		if i.Severity == policy.IssueError {
			v.Errors++
		} else {
			v.Warnings++
		}
	}
	return v
}

func (s *server) authPreview(w http.ResponseWriter, r *http.Request) {
	m, is, ok := s.parseAuthority(w, r)
	if !ok {
		return
	}
	writeJSON(w, 200, authViewOf(m, is))
}

func (s *server) authImport(w http.ResponseWriter, r *http.Request) {
	m, is, ok := s.parseAuthority(w, r)
	if !ok {
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	if err := s.SoD.SaveAuthority(ctx, application.ActorFrom(r.Context(), "user"), m, is); err != nil {
		if policy.HasErrors(is) { // the preview tells what to fix
			writeJSON(w, 422, authViewOf(m, is))
			return
		}
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, authViewOf(m, is))
}

func (s *server) authRates(w http.ResponseWriter, r *http.Request) {
	var b struct {
		Rates      map[string]float64 `json:"rates"`
		WindowDays int                `json:"window_days"`
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	if err := s.SoD.SetAuthorityRates(ctx, application.ActorFrom(r.Context(), "user"), b.Rates, b.WindowDays); err != nil {
		s.fail(w, err)
		return
	}
	s.authGet(w, r)
}

func (s *server) authWho(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	amount, err := strconv.ParseFloat(strings.ReplaceAll(strings.TrimSpace(q.Get("amount")), ",", ""), 64)
	if err != nil {
		s.fail(w, domain.ErrInvalid)
		return
	}
	var path []string
	if d := strings.TrimSpace(q.Get("department")); d != "" {
		id := d
		if lk := s.authLookup(r); lk.Dept != nil {
			if got, ok := lk.Dept(d); ok {
				id = got
			}
		}
		path = s.deptPathOf(r, id)
	}
	if s.SoD.Policy == nil {
		s.fail(w, domain.ErrInvalid)
		return
	}
	ch, err := s.SoD.Policy.WhoApproves(application.WithOrg(r.Context(), s.org(r)), s.org(r), q.Get("type"), amount, q.Get("currency"), q.Get("supplier"), path)
	if err != nil {
		s.fail(w, errInvalidWith(err))
		return
	}
	writeJSON(w, 200, ch)
}

// deptPathOf is the path root..id of a department ([id] when the chart cannot say).
func (s *server) deptPathOf(r *http.Request, id string) []string {
	if s.OrgChart == nil || s.OrgChart.Store == nil {
		return []string{id}
	}
	deps, err := s.OrgChart.Store.ListDepartments(application.WithOrg(r.Context(), s.org(r)), s.org(r))
	if err != nil {
		return []string{id}
	}
	parent := map[string]string{}
	for _, d := range deps {
		parent[d.ID] = d.ParentID
	}
	var rev []string
	for cur, n := id, 0; cur != "" && n < 20; n++ {
		rev = append(rev, cur)
		cur = parent[cur]
	}
	out := make([]string, 0, len(rev))
	for i := len(rev) - 1; i >= 0; i-- {
		out = append(out, rev[i])
	}
	return out
}

func (s *server) tolGet(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, 200, s.SoD.Tolerances(application.WithOrg(r.Context(), s.org(r))))
}

func (s *server) tolPut(w http.ResponseWriter, r *http.Request) {
	var t finrules.Tolerances
	if err := s.decode(w, r, &t); err != nil {
		s.fail(w, err)
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	if err := s.SoD.SetTolerances(ctx, application.ActorFrom(r.Context(), "user"), t); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, s.SoD.Tolerances(ctx))
}

type threeWayBody struct {
	PO         finrules.MatchDoc   `json:"po"`
	Receipts   []finrules.MatchDoc `json:"receipts"`
	Invoice    finrules.MatchDoc   `json:"invoice"`
	Rate       float64             `json:"rate"`
	Department string              `json:"department"`
	Register   bool                `json:"register"`
	Note       string              `json:"note"`
}

// readMatch reads the three documents, from files (multipart) or from JSON.
func (s *server) readMatch(w http.ResponseWriter, r *http.Request) (threeWayBody, bool) {
	var b threeWayBody
	if strings.HasPrefix(r.Header.Get("Content-Type"), "multipart/") {
		r.Body = http.MaxBytesReader(w, r.Body, p2pMaxBody)
		if err := r.ParseMultipartForm(8 << 20); err != nil {
			s.fail(w, domain.ErrInvalid)
			return b, false
		}
		load := func(field string) ([]finrules.MatchDoc, error) {
			var out []finrules.MatchDoc
			for _, fh := range r.MultipartForm.File[field] {
				f, err := fh.Open()
				if err != nil {
					return nil, domain.ErrInvalid
				}
				data, err := io.ReadAll(io.LimitReader(f, finrules.MaxMatchFile+1))
				f.Close()
				if err != nil {
					return nil, domain.ErrInvalid
				}
				d, err := finrules.LoadDoc(fh.Filename, data)
				if err != nil {
					return nil, errInvalidWith(err)
				}
				out = append(out, d)
			}
			return out, nil
		}
		var err error
		var pos, invs []finrules.MatchDoc
		if pos, err = load("po"); err == nil {
			b.Receipts, err = load("receipt")
		}
		if err == nil {
			invs, err = load("invoice")
		}
		if err != nil || len(pos) != 1 || len(invs) != 1 {
			if err == nil {
				err = errInvalidWith(errText("Sube un archivo de pedido (po) y uno de factura (invoice); las recepciones (receipt) pueden ser varias."))
			}
			s.fail(w, err)
			return b, false
		}
		b.PO, b.Invoice = pos[0], invs[0]
		if v := r.FormValue("po_ref"); v != "" {
			b.PO.Ref = v
		}
		b.Rate, _ = strconv.ParseFloat(r.FormValue("rate"), 64)
		b.Department, b.Note = r.FormValue("department"), r.FormValue("note")
		b.Register = r.FormValue("register") == "true"
		return b, true
	}
	r.Body = http.MaxBytesReader(w, r.Body, p2pMaxBody)
	if err := json.NewDecoder(r.Body).Decode(&b); err != nil {
		s.fail(w, domain.ErrInvalid)
		return b, false
	}
	return b, true
}

func (s *server) matchRequest(r *http.Request, b threeWayBody) application.MatchRequest {
	var path []string
	if d := strings.TrimSpace(b.Department); d != "" {
		id := d
		if lk := s.authLookup(r); lk.Dept != nil {
			if got, ok := lk.Dept(d); ok {
				id = got
			}
		}
		path = s.deptPathOf(r, id)
	}
	return application.MatchRequest{PO: b.PO, Receipts: b.Receipts, Invoice: b.Invoice, Rate: b.Rate, DeptPath: path, Register: b.Register, By: application.ActorFrom(r.Context(), "user")}
}

func (s *server) threeWay(w http.ResponseWriter, r *http.Request) {
	b, ok := s.readMatch(w, r)
	if !ok {
		return
	}
	out, err := s.SoD.ThreeWay(application.WithOrg(r.Context(), s.org(r)), s.matchRequest(r, b))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func (s *server) threeWayException(w http.ResponseWriter, r *http.Request) {
	b, ok := s.readMatch(w, r)
	if !ok {
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	mr := s.matchRequest(r, b)
	// who may decide: a person the matrix names, or the direction when the chain ends in it
	probe, err := s.SoD.ThreeWay(ctx, application.MatchRequest{PO: mr.PO, Receipts: mr.Receipts, Invoice: mr.Invoice, Rate: mr.Rate, DeptPath: mr.DeptPath, By: mr.By})
	if err != nil {
		s.fail(w, err)
		return
	}
	if s.AuthEnabled && probe.Approver != nil {
		p, _ := auth.PrincipalFrom(r.Context())
		named := application.ChainNamesPerson(probe.Approver, p.UserID)
		direction := p.HasFunction(auth.FuncBusiness)
		if !named && !(direction && chainHasDirection(probe)) {
			s.fail(w, domain.ErrForbidden)
			return
		}
	}
	out, err := s.SoD.ApproveException(ctx, mr, mr.By, b.Note)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, out)
}

func chainHasDirection(o application.MatchOutcome) bool {
	for _, st := range o.Approver.Steps {
		if st.Approver.Kind == policy.ApproverDirection {
			return true
		}
	}
	return false
}

// plainError carries a sentence for the person with the kind of failure it is (400, 403...).
type plainError struct {
	msg  string
	kind error
}

func (e *plainError) Error() string { return e.msg }
func (e *plainError) Unwrap() error { return e.kind }

func errInvalidWith(err error) error { return &plainError{msg: err.Error(), kind: domain.ErrInvalid} }
func errText(s string) error         { return errors.New(s) }
