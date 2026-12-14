// Package contentops is the work of Marketing and Comunicación (docs/auditoria-negocio/departamentos/marketing-y-direccion.md
// C2, C4, C5, C8, C18, C20): the library of approved claims and the reviewer that checks a piece against it, the
// structured brand voice and the voice test, the editorial calendar with its approvals and market dates, the register
// of content made with AI, and the classifier of comments that escalates to Legal or the spokesperson.
//
// Everything here is a help for the human reviewer: it never says a piece "complies" with a law, it says which
// sentence has no support and where the support is. Nothing is published from here.
package contentops

import (
	"context"
	"regexp"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Claim statuses.
const (
	ClaimProposed  = "proposed"
	ClaimApproved  = "approved"
	ClaimWithdrawn = "withdrawn"
)

// Claim types.
const (
	TypePrice         = "price"
	TypeComparison    = "comparison"
	TypeSuperlative   = "superlative"
	TypeHealth        = "health"
	TypeEnvironmental = "environmental"
	TypeWarranty      = "warranty"
	TypeStatistic     = "statistic"
	TypeDeadline      = "deadline"
	TypeGeneral       = "general"
)

// Verdicts of a finding.
const (
	VerdictSupported   = "supported"
	VerdictUnsupported = "unsupported"
	VerdictExpired     = "expired"
	VerdictNeedsLegal  = "needs_legal"
	VerdictPending     = "pending_approval"
	VerdictMarket      = "market_not_covered"
)

// Support is where the proof of a claim lives.
type Support struct {
	Kind  string `json:"kind"`            // study | document | contract | other
	Title string `json:"title,omitempty"` // «Estudio de ahorro, Instituto X, 2026»
	Ref   string `json:"ref,omitempty"`   // the file of the drive (path) or a link
	Page  string `json:"page,omitempty"`  // page or cell inside the file
}

func (s Support) empty() bool {
	return strings.TrimSpace(s.Title) == "" && strings.TrimSpace(s.Ref) == ""
}

// Claim is one approved statement the company may make, with its support.
type Claim struct {
	ID              string     `json:"id"`
	OfficeID        string     `json:"office_id,omitempty"`
	OfficeName      string     `json:"office_name,omitempty"`
	Text            string     `json:"text"`
	Type            string     `json:"type"`
	Product         string     `json:"product,omitempty"`
	Markets         []string   `json:"markets,omitempty"` // ISO country codes; empty = every market
	Support         Support    `json:"support"`
	ValidFrom       string     `json:"valid_from,omitempty"`  // YYYY-MM-DD
	ValidUntil      string     `json:"valid_until,omitempty"` // YYYY-MM-DD
	Status          string     `json:"status"`
	Comparative     bool       `json:"comparative"` // comparison or superlative: needs Legal
	ApprovedBy      string     `json:"approved_by,omitempty"`
	LegalApprovedBy string     `json:"legal_approved_by,omitempty"`
	LegalApprovedAt *time.Time `json:"legal_approved_at,omitempty"`
	CreatedBy       string     `json:"created_by"`
	CreatedAt       time.Time  `json:"created_at"`
	UpdatedAt       time.Time  `json:"updated_at"`
}

// Finding is the verdict on one sentence of a piece.
type Finding struct {
	Sentence string   `json:"sentence"`
	Type     string   `json:"type"`
	Verdict  string   `json:"verdict"`
	Blocking bool     `json:"blocking"`
	ClaimID  string   `json:"claim_id,omitempty"`
	Claim    string   `json:"claim,omitempty"`
	Support  *Support `json:"support,omitempty"`
	Valid    string   `json:"valid_until,omitempty"`
	Reason   string   `json:"reason"` // Spanish, for the agents and the audit
	// ReasonCode and ReasonArgs say why in a form the screens word in the person's language.
	ReasonCode string   `json:"reason_code,omitempty"`
	ReasonArgs []string `json:"reason_args,omitempty"`
}

// CheckResult is the answer of the reviewer.
type CheckResult struct {
	Findings   []Finding `json:"findings"`
	Checked    int       `json:"checked"`   // claim-like sentences found
	Supported  int       `json:"supported"` // with a valid claim behind
	Blocking   int       `json:"blocking"`
	NeedsLegal bool      `json:"needs_legal"`
}

var (
	reSentence = regexp.MustCompile(`[^.!?\n]+[.!?]?`)
	reDecimal  = regexp.MustCompile(`(\d)[.,](\d)`)
	reNumber   = regexp.MustCompile(`\d+(?:[.,]\d+)?`)
	reToken    = regexp.MustCompile(`[\p{L}\p{N}]+`)

	comparePhrases = []string{"mejor que", "mejores que", "mas barato", "mas barata", "mas rapido", "mas rapida", "mas eficaz", "mas eficiente", "mas barato que",
		"mas que cualquier", "menos que", "superior a", "better than", "cheaper than", "faster than", "outperform", "mais barato", "melhor que", "vs ", "frente a la competencia",
		"a diferencia de la competencia", "que la competencia", "que otras marcas", "than other"}
	superlativePhrases = []string{"el mejor", "la mejor", "los mejores", "las mejores", "numero 1", "numero uno", "#1", "no. 1", "lider ", "lider.", "lider,", "el unico", "la unica", "unico en", "sin igual",
		"incomparable", "sin competencia", "el mas ", "la mas ", "los mas ", "las mas ", "el primero", "la primera", "the best", "number one", "number 1", "the only", "world's best", "market leader",
		"leading brand", "o melhor", "a melhor", "o unico", "mejor del mercado", "mejor precio", "menor precio", "al mejor precio", "el menor"}
	healthWords        = []string{"cura ", "curar", "previene", "previene ", "clinicamente", "dermatologicamente", "comprobado", "cientificamente", "elimina ", "reduce el riesgo", "mejora tu salud", "salud", "sin efectos secundarios", "100% natural", "clinically", "scientifically", "proven", "cures", "prevents"}
	environmentalWords = []string{"ecologico", "ecologica", "sostenible", "sustentable", "carbono neutral", "neutro en carbono", "biodegradable", "reciclable", "amigable con el medio", "eco-friendly", "eco friendly", "sustainable", "carbon neutral", "libre de plastico", "cero emisiones", "net zero"}
	warrantyWords      = []string{"garantia", "garantizado", "garantizamos", "devolucion", "sin costo", "gratis", "gratuito", "sin cargo", "free ", "guarantee", "money-back", "money back", "satisfaccion total", "sin compromiso", "para siempre", "de por vida"}
	priceWords         = []string{"precio", "oferta", "descuento", "rebaja", "promocion", "ahorra", "ahorro", "mxn", "usd", "eur", "price", "discount", "sale ", "save ", "off ", "% de descuento", "meses sin intereses", "msi", "cuotas", "cashback"}
	deadlineWords      = []string{"hasta el", "solo hasta", "ultimos dias", "por tiempo limitado", "termina el", "valido hasta", "until", "limited time", "ends ", "stock limitado", "hasta agotar", "only today", "solo hoy"}
)

var stopWords = map[string]bool{"el": true, "la": true, "los": true, "las": true, "de": true, "del": true, "en": true, "y": true, "a": true, "con": true, "para": true, "por": true, "un": true, "una": true, "que": true, "al": true, "es": true, "su": true, "se": true, "lo": true,
	"the": true, "of": true, "and": true, "to": true, "in": true, "for": true, "with": true, "is": true, "our": true, "your": true, "tu": true, "tus": true, "nuestro": true, "nuestra": true, "nuestros": true, "o": true, "como": true, "mas": true, "mejor": false}

func containsAny(f string, words []string) bool {
	for _, w := range words {
		if strings.Contains(f, w) {
			return true
		}
	}
	return false
}

var reMoreThan = regexp.MustCompile(`\bmas\s+[a-z]+\s+(?:que|de lo que)\b|\bmenos\s+[a-z]+\s+que\b|\b[a-z]+er than\b|\bmore\s+[a-z]+\s+than\b`)

// IsComparative reports whether a text compares the company with others or claims to be the best, the first or the
// only one: these claims need Legal.
func IsComparative(text string) bool {
	f := " " + bizrec.Fold(text) + " "
	return containsAny(f, comparePhrases) || containsAny(f, superlativePhrases) || reMoreThan.MatchString(f)
}

// ClassifySentence returns the type of claim a sentence makes ("" = it makes no claim that needs support).
func ClassifySentence(s string) string {
	f := " " + bizrec.Fold(s) + " "
	switch {
	case containsAny(f, superlativePhrases):
		return TypeSuperlative
	case containsAny(f, comparePhrases) || reMoreThan.MatchString(f):
		return TypeComparison
	case containsAny(f, healthWords):
		return TypeHealth
	case containsAny(f, environmentalWords):
		return TypeEnvironmental
	case containsAny(f, warrantyWords):
		return TypeWarranty
	case containsAny(f, priceWords) || strings.ContainsAny(s, "$€"):
		return TypePrice
	case strings.Contains(s, "%") || strings.Contains(f, " de cada ") || strings.Contains(f, " out of "):
		return TypeStatistic
	case containsAny(f, deadlineWords):
		return TypeDeadline
	}
	return ""
}

// Sentences cuts a piece into sentences (bounded).
func Sentences(text string) []string {
	var out []string
	text = reDecimal.ReplaceAllString(text, "$1\x00$2") // «30.5 %» is one number, not two sentences
	for _, m := range reSentence.FindAllString(text, -1) {
		m = strings.TrimSpace(strings.ReplaceAll(m, "\x00", "."))
		if len([]rune(m)) < 4 {
			continue
		}
		out = append(out, m)
		if len(out) >= 400 {
			break
		}
	}
	return out
}

func tokens(s string) map[string]bool {
	out := map[string]bool{}
	for _, t := range reToken.FindAllString(bizrec.Fold(s), -1) {
		if stopWords[t] || len(t) < 2 {
			continue
		}
		out[t] = true
	}
	return out
}

func numbers(s string) []string {
	var out []string
	for _, n := range reNumber.FindAllString(s, -1) {
		out = append(out, strings.ReplaceAll(n, ",", "."))
	}
	return out
}

// similarity is how much of the sentence the claim covers (share of the sentence's words found in the claim) once
// every number of the sentence is in the claim: "ahorra 50 %" never matches the claim "ahorra 30 %".
func similarity(sentence, claim string) float64 {
	cn := map[string]bool{}
	for _, n := range numbers(claim) {
		cn[n] = true
	}
	for _, n := range numbers(sentence) {
		if !cn[n] {
			return 0
		}
	}
	st, ct := tokens(sentence), tokens(claim)
	if len(st) == 0 || len(ct) == 0 {
		return 0
	}
	common := 0
	for t := range st {
		if ct[t] {
			common++
		}
	}
	cover := float64(common) / float64(len(st))
	back := float64(common) / float64(len(ct))
	if back < cover {
		cover = (cover + back) / 2
	}
	return cover
}

// MatchThreshold is the similarity from which a sentence counts as the claim.
const MatchThreshold = 0.6

func inMarkets(markets []string, market string) bool {
	if len(markets) == 0 || market == "" {
		return true
	}
	for _, m := range markets {
		if strings.EqualFold(m, market) {
			return true
		}
	}
	return false
}

func validOn(c Claim, day string) (ok bool, until string) {
	if c.ValidFrom != "" && day < c.ValidFrom {
		return false, c.ValidUntil
	}
	if c.ValidUntil != "" && day > c.ValidUntil {
		return false, c.ValidUntil
	}
	return true, c.ValidUntil
}

// Check runs the reviewer: each sentence that makes a claim is looked for in the library. claims are the ones the
// caller already filtered (the ones the office may use). Pure and deterministic.
func Check(text, market string, claims []Claim, now time.Time) CheckResult {
	day := now.UTC().Format("2006-01-02")
	res := CheckResult{Findings: []Finding{}}
	for _, s := range Sentences(text) {
		typ := ClassifySentence(s)
		if typ == "" {
			continue
		}
		res.Checked++
		comparative := typ == TypeComparison || typ == TypeSuperlative || IsComparative(s)
		var best *Claim
		bestSim := 0.0
		for i := range claims {
			c := &claims[i]
			if c.Status == ClaimWithdrawn {
				continue
			}
			if sim := similarity(s, c.Text); sim >= MatchThreshold && sim > bestSim {
				best, bestSim = c, sim
			}
		}
		f := Finding{Sentence: s, Type: typ}
		switch {
		case best == nil:
			f.Verdict, f.Blocking = VerdictUnsupported, true
			f.Reason, f.ReasonCode = "No hay una afirmación aprobada que respalde esta frase. Pide el soporte o quítala.", "no_claim"
			if comparative {
				f.Verdict = VerdictNeedsLegal
				f.Reason, f.ReasonCode = "Compara o dice «el mejor / el único»: necesita aprobación de Legal con su soporte antes de usarse.", "no_claim_comparative"
				res.NeedsLegal = true
			}
		default:
			f.ClaimID, f.Claim = best.ID, best.Text
			sup := best.Support
			f.Support, f.Valid = &sup, best.ValidUntil
			ok, _ := validOn(*best, day)
			switch {
			case (best.Comparative || comparative) && best.LegalApprovedBy == "":
				f.Verdict, f.Blocking = VerdictNeedsLegal, true
				f.Reason, f.ReasonCode = "Es una afirmación comparativa o superlativa y Legal no la ha aprobado.", "legal_not_approved"
				res.NeedsLegal = true
			case best.Status != ClaimApproved:
				f.Verdict, f.Blocking = VerdictPending, true
				f.Reason, f.ReasonCode = "La afirmación existe pero aún no está aprobada.", "not_approved"
			case !ok:
				f.Verdict, f.Blocking = VerdictExpired, true
				f.Reason, f.ReasonCode = "La afirmación venció"+untilNote(best.ValidUntil)+": hay que renovar su soporte.", "expired"
				if best.ValidUntil != "" {
					f.ReasonCode, f.ReasonArgs = "expired_on", []string{best.ValidUntil}
				}
			case !inMarkets(best.Markets, market):
				f.Verdict, f.Blocking = VerdictMarket, true
				f.Reason, f.ReasonCode = "La afirmación está aprobada para otros mercados ("+strings.Join(best.Markets, ", ")+"), no para "+market+".", "other_market"
				f.ReasonArgs = []string{strings.Join(best.Markets, ", "), market}
			case best.Support.empty():
				f.Verdict, f.Blocking = VerdictUnsupported, true
				f.Reason, f.ReasonCode = "La afirmación no tiene soporte registrado.", "no_support"
			default:
				f.Verdict = VerdictSupported
				f.Reason, f.ReasonCode = "Respaldada por la afirmación aprobada"+supportNote(best.Support)+".", "supported"
				res.Supported++
			}
		}
		if f.Blocking {
			res.Blocking++
		}
		res.Findings = append(res.Findings, f)
	}
	sort.SliceStable(res.Findings, func(i, j int) bool { return res.Findings[i].Blocking && !res.Findings[j].Blocking })
	return res
}

func untilNote(u string) string {
	if u == "" {
		return ""
	}
	return " el " + u
}

func supportNote(s Support) string {
	switch {
	case s.Title != "" && s.Ref != "":
		return " (" + s.Title + ", " + s.Ref + pageNote(s.Page) + ")"
	case s.Title != "":
		return " (" + s.Title + ")"
	case s.Ref != "":
		return " (" + s.Ref + pageNote(s.Page) + ")"
	}
	return ""
}

func pageNote(p string) string {
	if p == "" {
		return ""
	}
	return ", " + p
}

// ---- service ----

// Service holds the rules of the claim library and of the brand voice, the editorial calendar, the AI register and
// the comments (see the other files of the package).
type Service struct {
	bizrec.Core
	// Legal says whether the person is part of Legal (may approve comparative claims). nil = the administrators.
	Legal func(ctx context.Context, org string, a bizrec.Actor) bool
}

// New builds the service.
func New(core bizrec.Core, legal func(ctx context.Context, org string, a bizrec.Actor) bool) *Service {
	return &Service{Core: core, Legal: legal}
}

func (s *Service) isLegal(ctx context.Context, org string, a bizrec.Actor) bool {
	if s.Legal != nil {
		return s.Legal(ctx, org, a)
	}
	return a.Admin
}

// ClaimInput creates or edits a claim.
type ClaimInput struct {
	OfficeID   string   `json:"office_id"`
	Text       string   `json:"text"`
	Type       string   `json:"type"`
	Product    string   `json:"product"`
	Markets    []string `json:"markets"`
	Support    Support  `json:"support"`
	ValidFrom  string   `json:"valid_from"`
	ValidUntil string   `json:"valid_until"`
}

func claimOf(r bizrec.Record) Claim {
	var c Claim
	_ = r.Decode(&c)
	c.ID, c.OfficeID, c.Status, c.CreatedBy, c.CreatedAt, c.UpdatedAt = r.ID, r.OfficeID, r.Status, r.CreatedBy, r.CreatedAt, r.UpdatedAt
	return c
}

func (s *Service) putClaim(ctx context.Context, org string, c Claim, created bool) (Claim, error) {
	r := bizrec.Record{ID: c.ID, Kind: bizrec.KindClaim, OfficeID: c.OfficeID, Status: c.Status, CreatedBy: c.CreatedBy, CreatedAt: c.CreatedAt, UpdatedAt: c.UpdatedAt}
	if err := r.Encode(c); err != nil {
		return Claim{}, err
	}
	if err := s.Store.Put(ctx, org, r); err != nil {
		return Claim{}, err
	}
	return c, nil
}

func validDay(d string) bool {
	if d == "" {
		return true
	}
	_, err := time.Parse("2006-01-02", d)
	return err == nil
}

func (s *Service) normClaim(in ClaimInput) (Claim, error) {
	text, err := s.Clean("text", in.Text, 600, true)
	if err != nil {
		return Claim{}, err
	}
	if !validDay(in.ValidFrom) || !validDay(in.ValidUntil) {
		return Claim{}, bizrec.Invalid("dates are YYYY-MM-DD")
	}
	if in.ValidFrom != "" && in.ValidUntil != "" && in.ValidUntil < in.ValidFrom {
		return Claim{}, bizrec.Invalid("the claim ends before it starts")
	}
	typ := in.Type
	if typ == "" {
		if typ = ClassifySentence(text); typ == "" {
			typ = TypeGeneral
		}
	}
	var mk []string
	for _, m := range in.Markets {
		if m = strings.ToUpper(strings.TrimSpace(m)); m != "" && len(m) <= 3 {
			mk = append(mk, m)
		}
	}
	sup := in.Support
	sup.Title, sup.Ref, sup.Page = strings.TrimSpace(sup.Title), strings.TrimSpace(sup.Ref), strings.TrimSpace(sup.Page)
	if sup.Kind == "" {
		sup.Kind = "document"
	}
	prod, err := s.Clean("product", in.Product, 120, false)
	if err != nil {
		return Claim{}, err
	}
	return Claim{Text: text, Type: typ, Product: prod, Markets: mk, Support: sup, ValidFrom: in.ValidFrom, ValidUntil: in.ValidUntil,
		Comparative: typ == TypeComparison || typ == TypeSuperlative || IsComparative(text)}, nil
}

// CreateClaim adds a claim to the library of an office. A member proposes it; a leader of the office approves it
// (a comparative one only after Legal approves it).
func (s *Service) CreateClaim(ctx context.Context, org string, a bizrec.Actor, in ClaimInput) (Claim, error) {
	v := s.View(ctx, org)
	if !v.Member(a, in.OfficeID) {
		return Claim{}, bizrec.Forbidden("claims are written by the members of the office that owns them")
	}
	if in.OfficeID == "" && !v.Lead(a, "") {
		return Claim{}, bizrec.Forbidden("a company-wide claim is written by the administrators")
	}
	c, err := s.normClaim(in)
	if err != nil {
		return Claim{}, err
	}
	now := s.Clock()
	c.ID, c.OfficeID, c.Status, c.CreatedBy, c.CreatedAt, c.UpdatedAt = bizrec.NewID(), in.OfficeID, ClaimProposed, a.ID, now, now
	if _, err := s.putClaim(ctx, org, c, true); err != nil {
		return Claim{}, err
	}
	s.Log(ctx, org, a, "claim.created", c.ID, map[string]any{"type": c.Type, "office_id": c.OfficeID})
	return s.nameOf(v, c), nil
}

// ApproveClaim approves a claim: the leader of its office; a comparative or superlative one needs Legal. A claim
// without support is never approved.
func (s *Service) ApproveClaim(ctx context.Context, org string, a bizrec.Actor, id string) (Claim, error) {
	r, v, err := s.loadClaim(ctx, org, a, id)
	if err != nil {
		return Claim{}, err
	}
	c := claimOf(r)
	legal := s.isLegal(ctx, org, a)
	if !v.Lead(a, c.OfficeID) && !legal {
		return Claim{}, bizrec.Forbidden("a claim is approved by the leader of the office that owns it")
	}
	if c.Support.empty() {
		return Claim{}, bizrec.Invalid("a claim without support is not approved: add the study or the file that proves it")
	}
	if c.Comparative {
		if !legal {
			return Claim{}, bizrec.Forbidden("a comparative or superlative claim is approved by Legal")
		}
		now := s.Clock()
		c.LegalApprovedBy, c.LegalApprovedAt = a.ID, &now
	}
	c.Status, c.ApprovedBy, c.UpdatedAt = ClaimApproved, a.ID, s.Clock()
	if _, err := s.putClaim(ctx, org, c, false); err != nil {
		return Claim{}, err
	}
	s.Log(ctx, org, a, "claim.approved", c.ID, map[string]any{"legal": c.LegalApprovedBy != ""})
	return s.nameOf(v, c), nil
}

// UpdateClaim edits a claim; editing an approved one sends it back to proposed (the approval was of other words).
func (s *Service) UpdateClaim(ctx context.Context, org string, a bizrec.Actor, id string, in ClaimInput) (Claim, error) {
	r, v, err := s.Load(ctx, org, a, bizrec.KindClaim, id)
	if err != nil {
		return Claim{}, err
	}
	old := claimOf(r)
	if !v.Member(a, old.OfficeID) || old.OfficeID == "" && !v.Lead(a, "") {
		return Claim{}, bizrec.Forbidden("you cannot edit this claim")
	}
	c, err := s.normClaim(in)
	if err != nil {
		return Claim{}, err
	}
	c.ID, c.OfficeID, c.CreatedBy, c.CreatedAt, c.UpdatedAt = old.ID, old.OfficeID, old.CreatedBy, old.CreatedAt, s.Clock()
	c.Status = ClaimProposed
	if c.Text == old.Text && c.Support == old.Support && old.Status == ClaimApproved {
		// only the validity or the markets changed: the approval stands only if the support did not change
		c.Status, c.ApprovedBy, c.LegalApprovedBy, c.LegalApprovedAt = old.Status, old.ApprovedBy, old.LegalApprovedBy, old.LegalApprovedAt
	}
	if _, err := s.putClaim(ctx, org, c, false); err != nil {
		return Claim{}, err
	}
	s.Log(ctx, org, a, "claim.updated", c.ID, nil)
	return s.nameOf(v, c), nil
}

// WithdrawClaim retires a claim so it supports nothing any more.
func (s *Service) WithdrawClaim(ctx context.Context, org string, a bizrec.Actor, id string) (Claim, error) {
	r, v, err := s.loadClaim(ctx, org, a, id)
	if err != nil {
		return Claim{}, err
	}
	c := claimOf(r)
	if !v.Lead(a, c.OfficeID) && !s.isLegal(ctx, org, a) {
		return Claim{}, bizrec.Forbidden("a claim is withdrawn by the leader of its office or by Legal")
	}
	c.Status, c.UpdatedAt = ClaimWithdrawn, s.Clock()
	if _, err := s.putClaim(ctx, org, c, false); err != nil {
		return Claim{}, err
	}
	s.Log(ctx, org, a, "claim.withdrawn", c.ID, nil)
	return s.nameOf(v, c), nil
}

// loadClaim is Load, plus: Legal reads (and may approve or withdraw) the comparative and superlative claims of every
// office, because those are the ones that need its approval.
func (s *Service) loadClaim(ctx context.Context, org string, a bizrec.Actor, id string) (bizrec.Record, bizrec.View, error) {
	r, v, err := s.Load(ctx, org, a, bizrec.KindClaim, id)
	if err == nil {
		return r, v, nil
	}
	raw, gerr := s.Store.Get(ctx, org, id)
	if gerr == nil && raw.Kind == bizrec.KindClaim && claimOf(raw).Comparative && s.isLegal(ctx, org, a) {
		return raw, s.View(ctx, org), nil
	}
	return bizrec.Record{}, v, err
}

func (s *Service) nameOf(v bizrec.View, c Claim) Claim {
	if m := v.Model(); m != nil && c.OfficeID != "" {
		if o, ok := m.Office(c.OfficeID); ok {
			c.OfficeName = o.Name
		}
	}
	return c
}

// ListClaims returns the claims of the offices the actor belongs to (and the company's), oldest-to-newest by creation.
func (s *Service) ListClaims(ctx context.Context, org string, a bizrec.Actor) ([]Claim, error) {
	rs, v, err := s.ListVisible(ctx, org, a, bizrec.KindClaim)
	if err != nil {
		return nil, err
	}
	out := make([]Claim, 0, len(rs))
	seen := map[string]bool{}
	for _, r := range rs {
		seen[r.ID] = true
		out = append(out, s.nameOf(v, claimOf(r)))
	}
	if s.isLegal(ctx, org, a) { // Legal also sees the comparative claims waiting for it
		if all, err := s.Store.List(ctx, org, bizrec.KindClaim); err == nil {
			for _, r := range all {
				if c := claimOf(r); !seen[r.ID] && c.Comparative {
					out = append(out, s.nameOf(v, c))
				}
			}
		}
	}
	return out, nil
}

// CheckInput is a piece to review. OfficeID is the department the piece is written for: only the claims that
// department may use (its own, the ones of the offices above it and the company's) are looked at.
type CheckInput struct {
	Text     string `json:"text"`
	OfficeID string `json:"office_id"`
	Market   string `json:"market"`
}

// Check reviews a piece against the library of the office it is written for.
func (s *Service) Check(ctx context.Context, org string, a bizrec.Actor, in CheckInput) (CheckResult, error) {
	if strings.TrimSpace(in.Text) == "" {
		return CheckResult{}, bizrec.Invalid("text is required")
	}
	if len([]rune(in.Text)) > 60000 {
		return CheckResult{}, bizrec.Invalid("the piece is too long to review at once")
	}
	v := s.View(ctx, org)
	if !v.Member(a, in.OfficeID) {
		return CheckResult{}, bizrec.Forbidden("you review pieces of your own office")
	}
	all, err := s.Store.List(ctx, org, bizrec.KindClaim)
	if err != nil {
		return CheckResult{}, err
	}
	var usable []Claim
	for _, r := range all {
		if v.CanRead(a, r) && v.Applies(r.OfficeID, in.OfficeID) {
			usable = append(usable, claimOf(r))
		}
	}
	res := Check(in.Text, strings.ToUpper(strings.TrimSpace(in.Market)), usable, s.Clock())
	s.Log(ctx, org, a, "claims.checked", "", map[string]any{"office_id": in.OfficeID, "checked": res.Checked, "blocking": res.Blocking})
	return res, nil
}
