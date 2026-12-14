package hrlegal

import (
	"context"
	"fmt"
	"slices"
	"strings"
	"time"
)

// Powers and signatories matrix (C-08) and hand-off to e-signature (C-07). We never sign for anybody: the platform prepares
// the envelope, checks that the company's signatories have the power for this type and amount of document, asks a person
// other than the creator to approve the sending, hands it to the provider (DocuSign, Adobe Sign or a generic webhook) and,
// when it is signed, archives the PDF with its certificate. Legal rules by country: «revisa con tu asesor».

// Power is what one signatory may sign for the company.
type Power struct {
	ID        string   `json:"id"`
	Holder    string   `json:"holder"` // user id, or the name when the apoderado is not a user
	Name      string   `json:"name"`
	DocTypes  []string `json:"doc_types"` // contract, nda, offer_letter, employment_contract, payment, power_of_attorney... or "*"
	MaxAmount float64  `json:"max_amount"`
	Unlimited bool     `json:"unlimited"`
	Currency  string   `json:"currency"`
	From      string   `json:"valid_from"`
	To        string   `json:"valid_to"` // "" = no end date
	Deed      string   `json:"deed"`     // escritura or instrument that grants it
	Joint     bool     `json:"joint"`    // must sign together with another apoderado
	Entity    string   `json:"entity"`   // legal entity
}

// Signer is a person in an envelope.
type Signer struct {
	Name    string `json:"name"`
	Email   string `json:"email"`
	Holder  string `json:"holder"`  // the id used in the powers matrix, for the company's signatories
	Company bool   `json:"company"` // signs for the company (its power is checked)
	Order   int    `json:"order"`
}

// SavePower creates or replaces a power. Legal, compliance and direction keep the matrix.
func (s *Service) SavePower(ctx context.Context, org string, a Actor, p Power) (Power, error) {
	st, _ := s.Settings(ctx, org)
	if !s.isLegal(a, st) {
		return p, forbidden("La matriz de poderes la mantiene Legal.")
	}
	p.Holder, p.Name = strings.TrimSpace(p.Holder), strings.TrimSpace(p.Name)
	if p.Holder == "" || len(p.DocTypes) == 0 {
		return p, invalid("indica quién firma y qué tipos de documento puede firmar")
	}
	if !p.Unlimited && p.MaxAmount <= 0 {
		return p, invalid("indica el límite de importe, o márcalo sin límite")
	}
	if !p.Unlimited && p.Currency == "" {
		return p, invalid("indica la moneda del límite")
	}
	for _, d := range []string{p.From, p.To} {
		if d != "" && !validDate(d) {
			return p, invalid("las fechas se escriben año-mes-día")
		}
	}
	if p.ID == "" {
		p.ID = newID("pwr")
	}
	p.Currency = strings.ToUpper(p.Currency)
	if err := s.put(ctx, org, KindPower, p.ID, "", "", a.ID, p); err != nil {
		return p, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.power.save", "power", p.ID, nil)
	return p, nil
}

// Powers lists the matrix to Legal and direction.
func (s *Service) Powers(ctx context.Context, org string, a Actor) ([]Power, error) {
	st, _ := s.Settings(ctx, org)
	if !s.isLegal(a, st) {
		return nil, forbidden("La matriz de poderes la ve Legal.")
	}
	return loadAll[Power](ctx, s, org, KindPower)
}

func (p Power) covers(docType string, amount float64, currency string, on time.Time) (bool, string) {
	if p.From != "" {
		if f, err := time.Parse("2006-01-02", p.From); err == nil && on.Before(f) {
			return false, "el poder todavía no está vigente"
		}
	}
	if p.To != "" {
		if t, err := time.Parse("2006-01-02", p.To); err == nil && on.After(t.AddDate(0, 0, 1)) {
			return false, "el poder está vencido"
		}
	}
	if !slices.Contains(p.DocTypes, "*") && !slices.Contains(p.DocTypes, docType) {
		return false, "el poder no incluye este tipo de documento"
	}
	if amount > 0 && !p.Unlimited {
		if !strings.EqualFold(currency, p.Currency) {
			return false, "el importe está en otra moneda que el límite del poder: que Legal lo revise a mano"
		}
		if amount > p.MaxAmount {
			return false, fmt.Sprintf("el importe pasa el límite del poder (%.2f %s)", p.MaxAmount, p.Currency)
		}
	}
	return true, ""
}

// CheckSigners verifies that every company signatory has a power for this document, and that a joint power has its pair.
// It returns the sentence that says why not.
func (s *Service) CheckSigners(ctx context.Context, org, docType string, amount float64, currency string, signers []Signer, on time.Time) error {
	powers, err := loadAll[Power](ctx, s, org, KindPower)
	if err != nil {
		return err
	}
	company := []Signer{}
	for _, sg := range signers {
		if sg.Company {
			company = append(company, sg)
		}
	}
	if len(company) == 0 {
		return invalid("falta quien firma por la empresa")
	}
	ok := map[string]bool{}
	joint := false
	for _, sg := range company {
		key := strings.ToLower(firstNonEmpty(sg.Holder, sg.Name))
		why := "no tiene un poder registrado en la matriz"
		for _, p := range powers {
			if !strings.EqualFold(p.Holder, firstNonEmpty(sg.Holder, sg.Name)) && !strings.EqualFold(p.Name, sg.Name) {
				continue
			}
			if good, reason := p.covers(docType, amount, currency, on); good {
				ok[key] = true
				joint = joint || p.Joint
				why = ""
				break
			} else {
				why = reason
			}
		}
		if !ok[key] {
			return forbidden("%s no puede firmar este documento por la empresa: %s.", sg.Name, why)
		}
	}
	if joint && len(ok) < 2 {
		return forbidden("el poder exige firma mancomunada: añade a otro apoderado que firme con la persona.")
	}
	return nil
}

// ---- envelope ----

// Envelope statuses.
const (
	EnvDraft    = "draft"    // prepared, waiting for approval to send
	EnvSent     = "sent"     // handed to the provider
	EnvSigned   = "signed"   // everybody signed; archived
	EnvDeclined = "declined" // somebody declined
	EnvExpired  = "expired"
	EnvFailed   = "failed" // the provider refused the hand-off
)

// Envelope is the hand-off.
type Envelope struct {
	ID         string    `json:"id"`
	Dept       string    `json:"dept_id"`
	Title      string    `json:"title"`
	DocType    string    `json:"doc_type"`
	Amount     float64   `json:"amount"`
	Currency   string    `json:"currency"`
	Signers    []Signer  `json:"signers"`
	Deadline   string    `json:"deadline"`
	Provider   string    `json:"provider"`
	File       string    `json:"file"`           // drive path of the final document
	ArchiveTo  string    `json:"archive_folder"` // drive folder of the signed copy
	NOM151     bool      `json:"nom151"`         // the company asks for a NOM-151 constancia (Mexico)
	CreatedBy  string    `json:"created_by"`
	ApprovedBy string    `json:"approved_by,omitempty"`
	Status     string    `json:"status"`
	ProviderID string    `json:"provider_id,omitempty"`
	Error      string    `json:"error,omitempty"`
	SignedPath string    `json:"signed_path,omitempty"`
	CertPath   string    `json:"certificate_path,omitempty"`
	ContractID string    `json:"contract_id,omitempty"`
	Events     []string  `json:"events"`
	Created    time.Time `json:"created_at"`
	Updated    time.Time `json:"updated_at"`
}

// Sender hands an envelope to a provider.
type Sender interface {
	// Send creates the envelope at the provider and returns its id.
	Send(ctx context.Context, p Provider, secret string, env Envelope, doc []byte, docName string) (string, error)
	// Status asks the provider where the envelope is; when it is signed it returns the signed PDF and the certificate.
	Status(ctx context.Context, p Provider, secret string, env Envelope) (status string, signed, cert []byte, err error)
}

// DocIO is the access to the drive that the hand-off needs.
type DocIO interface {
	Read(ctx context.Context, org, path string) (data []byte, name string, err error)
	Text(ctx context.Context, org, path string) (string, error)
	Save(ctx context.Context, org, folder, name string, data []byte, by string) (path string, err error)
}

// Sealer keeps the secrets of the providers under the organization's key (vault.Vault).
type Sealer interface {
	Enabled() bool
	Seal(ctx context.Context, org, purpose string, plain []byte) ([]byte, error)
	Unseal(ctx context.Context, org, purpose string, sealed []byte) ([]byte, error)
}

// EnvelopeInput prepares an envelope.
type EnvelopeInput struct {
	Dept      string   `json:"dept_id"`
	Title     string   `json:"title"`
	DocType   string   `json:"doc_type"`
	Amount    float64  `json:"amount"`
	Currency  string   `json:"currency"`
	Signers   []Signer `json:"signers"`
	Deadline  string   `json:"deadline"`
	Provider  string   `json:"provider"`
	File      string   `json:"file"`
	ArchiveTo string   `json:"archive_folder"`
	NOM151    bool     `json:"nom151"`
}

func (s *Service) canEnvelope(a Actor, st Settings, dept string) bool {
	return s.isLegal(a, st) || a.leads(dept) || slices.Contains(st.Signatories, a.ID)
}

// PrepareEnvelope checks the powers and stores the envelope as a draft. It sends nothing.
func (s *Service) PrepareEnvelope(ctx context.Context, org string, a Actor, in EnvelopeInput) (Envelope, error) {
	st, _ := s.Settings(ctx, org)
	if !s.canEnvelope(a, st, in.Dept) {
		return Envelope{}, forbidden("Preparar una firma lo hacen Legal, el líder del departamento o las personas que la empresa nombró.")
	}
	if strings.TrimSpace(in.Title) == "" || in.File == "" || len(in.Signers) == 0 {
		return Envelope{}, invalid("la firma necesita título, el documento final y quién firma")
	}
	if _, ok := st.Providers[in.Provider]; !ok {
		return Envelope{}, invalid("el proveedor de firma no está configurado: pide a la dirección que lo conecte en las opciones")
	}
	if in.Deadline != "" && !validDate(in.Deadline) {
		return Envelope{}, invalid("la fecha límite se escribe año-mes-día")
	}
	for i, sg := range in.Signers {
		if strings.TrimSpace(sg.Name) == "" || !strings.Contains(sg.Email, "@") {
			return Envelope{}, invalid("cada firmante necesita nombre y correo")
		}
		in.Signers[i].Order = max(sg.Order, i+1)
	}
	if err := s.CheckSigners(ctx, org, in.DocType, in.Amount, strings.ToUpper(in.Currency), in.Signers, s.now()); err != nil {
		s.audit(ctx, org, a.ID, "hrlegal.envelope.refused_powers", "envelope", "", map[string]any{"doc_type": in.DocType})
		return Envelope{}, err
	}
	now := s.now()
	e := Envelope{ID: newID("env"), Dept: in.Dept, Title: strings.TrimSpace(in.Title), DocType: in.DocType, Amount: in.Amount, Currency: strings.ToUpper(in.Currency),
		Signers: in.Signers, Deadline: in.Deadline, Provider: in.Provider, File: in.File, ArchiveTo: in.ArchiveTo, NOM151: in.NOM151, CreatedBy: a.ID,
		Status: EnvDraft, Events: []string{now.Format(time.RFC3339) + " preparada por " + a.ID}, Created: now, Updated: now}
	if e.ArchiveTo == "" {
		e.ArchiveTo = st.DefaultArchivePath
	}
	if err := s.put(ctx, org, KindEnvelope, e.ID, e.Dept, "", a.ID, e); err != nil {
		return e, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.envelope.prepare", "envelope", e.ID, map[string]any{"provider": e.Provider, "doc_type": e.DocType})
	return e, nil
}

func (s *Service) envelope(ctx context.Context, org string, a Actor, id string) (Envelope, Settings, error) {
	st, _ := s.Settings(ctx, org)
	e, ok, err := load[Envelope](ctx, s, org, KindEnvelope, id)
	if err != nil {
		return e, st, err
	}
	if !ok || !(s.canEnvelope(a, st, e.Dept) || e.CreatedBy == a.ID) {
		return e, st, notFound()
	}
	return e, st, nil
}

func (s *Service) saveEnv(ctx context.Context, org, by string, e Envelope, event string) error {
	e.Updated = s.now()
	if event != "" {
		e.Events = append(e.Events, e.Updated.Format(time.RFC3339)+" "+event)
	}
	return s.put(ctx, org, KindEnvelope, e.ID, e.Dept, "", by, e)
}

func (s *Service) secretOf(ctx context.Context, org string, p Provider) (string, error) {
	if len(p.Secret) == 0 {
		return "", nil
	}
	if s.Seal == nil {
		return "", invalid("la bóveda de secretos no está disponible")
	}
	b, err := s.Seal.Unseal(ctx, org, "hrlegal.provider."+p.Kind, p.Secret)
	return string(b), err
}

// ApproveAndSend is the approval the hand-off requires: a person other than the one who prepared it, with authority
// (Legal, compliance, direction, or a person the company named). The powers are checked again at this moment.
func (s *Service) ApproveAndSend(ctx context.Context, org string, a Actor, id string) (Envelope, error) {
	e, st, err := s.envelope(ctx, org, a, id)
	if err != nil {
		return e, err
	}
	if e.Status != EnvDraft && e.Status != EnvFailed {
		return e, invalid("esta firma ya se envió")
	}
	if a.ID == e.CreatedBy {
		return e, forbidden("Quien preparó la firma no puede aprobar su envío: lo aprueba otra persona.")
	}
	if !s.isLegal(a, st) && !slices.Contains(st.Signatories, a.ID) {
		return e, forbidden("El envío a firma lo aprueban Legal, cumplimiento o las personas que la empresa nombró.")
	}
	if err := s.CheckSigners(ctx, org, e.DocType, e.Amount, e.Currency, e.Signers, s.now()); err != nil {
		return e, err
	}
	prov, ok := st.Providers[e.Provider]
	if !ok || s.Send == nil || s.Docs == nil {
		return e, invalid("el envío a firma no está disponible: falta conectar el proveedor")
	}
	secret, err := s.secretOf(ctx, org, prov)
	if err != nil {
		return e, err
	}
	data, name, err := s.Docs.Read(ctx, org, e.File)
	if err != nil {
		return e, invalid("no pude leer el documento final del archivo de la empresa")
	}
	e.ApprovedBy = a.ID
	pid, err := s.Send.Send(ctx, prov, secret, e, data, name)
	if err != nil {
		e.Status, e.Error = EnvFailed, "El proveedor no aceptó el envío. Revisa la conexión en las opciones y vuelve a intentarlo."
		_ = s.saveEnv(ctx, org, a.ID, e, "falló el envío")
		s.audit(ctx, org, a.ID, "hrlegal.envelope.send_failed", "envelope", e.ID, map[string]any{"provider": e.Provider})
		return e, invalid("%s", e.Error)
	}
	e.Status, e.ProviderID, e.Error = EnvSent, pid, ""
	if err := s.saveEnv(ctx, org, a.ID, e, "aprobada por "+a.ID+" y enviada a "+e.Provider); err != nil {
		return e, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.envelope.send", "envelope", e.ID, map[string]any{"provider": e.Provider})
	return e, nil
}

// Refresh asks the provider for the status and, when it is signed, archives the PDF with its certificate.
func (s *Service) Refresh(ctx context.Context, org string, a Actor, id string) (Envelope, error) {
	e, st, err := s.envelope(ctx, org, a, id)
	if err != nil {
		return e, err
	}
	if e.Status != EnvSent {
		return e, nil
	}
	prov := st.Providers[e.Provider]
	if prov.Kind == "webhook" || s.Send == nil {
		return e, nil // a webhook provider tells us (ApplyStatus)
	}
	secret, err := s.secretOf(ctx, org, prov)
	if err != nil {
		return e, err
	}
	status, signed, cert, err := s.Send.Status(ctx, prov, secret, e)
	if err != nil {
		return e, invalid("no pude consultar el estado al proveedor de firma; vuelve a intentarlo en unos minutos")
	}
	return s.apply(ctx, org, a.ID, e, status, signed, cert)
}

// ApplyStatus is the callback of a provider that tells us the status (a generic webhook, or the company's own API).
func (s *Service) ApplyStatus(ctx context.Context, org string, a Actor, id, status string, signed, cert []byte) (Envelope, error) {
	e, st, err := s.envelope(ctx, org, a, id)
	if err != nil {
		return e, err
	}
	if !s.isLegal(a, st) && !slices.Contains(st.Signatories, a.ID) {
		return e, forbidden("El estado de una firma lo actualizan Legal o las personas que la empresa nombró.")
	}
	return s.apply(ctx, org, a.ID, e, status, signed, cert)
}

func (s *Service) apply(ctx context.Context, org, by string, e Envelope, status string, signed, cert []byte) (Envelope, error) {
	switch status {
	case EnvSent:
		return e, nil
	case EnvDeclined, EnvExpired:
		e.Status = status
		return e, s.saveEnv(ctx, org, by, e, "estado: "+status)
	case EnvSigned:
	default:
		return e, invalid("estado de firma desconocido")
	}
	if e.Status == EnvSigned {
		return e, nil
	}
	if s.Docs != nil && len(signed) > 0 && e.ArchiveTo != "" {
		base := strings.TrimSuffix(e.Title, ".pdf")
		p, err := s.Docs.Save(ctx, org, e.ArchiveTo, safeName(base)+" (firmado).pdf", signed, by)
		if err != nil {
			return e, invalid("el documento está firmado, pero no pude archivarlo en %s: revisa que la carpeta exista y tengas permiso", e.ArchiveTo)
		}
		e.SignedPath = p
		if len(cert) > 0 {
			if cp, err := s.Docs.Save(ctx, org, e.ArchiveTo, safeName(base)+" (certificado de firma).pdf", cert, by); err == nil {
				e.CertPath = cp
			}
		}
	}
	e.Status = EnvSigned
	// the key dates of a signed contract feed the calendar: a row waiting for a person to confirm it
	if e.DocType == "contract" && s.Docs != nil && e.ContractID == "" {
		if txt, err := s.Docs.Text(ctx, org, e.File); err == nil && txt != "" {
			x := ExtractContract(txt)
			c := Contract{ID: newID("ctr"), Dept: e.Dept, Title: e.Title, Parties: x.Parties, Start: x.Start, End: x.End, TermMonths: x.TermMonths,
				NoticeDays: x.NoticeDays, AutoRenew: x.AutoRenew, Amount: e.Amount, Currency: e.Currency, Owner: e.CreatedBy, Source: firstNonEmpty(e.SignedPath, e.File),
				Citations: x.Citations, Status: "active", Reminded: []int{}, Updated: s.now()}
			if err := s.put(ctx, org, KindContract, c.ID, c.Dept, "", by, c); err == nil {
				e.ContractID = c.ID
			}
		}
	}
	if err := s.saveEnv(ctx, org, by, e, "firmada y archivada"); err != nil {
		return e, err
	}
	s.audit(ctx, org, by, "hrlegal.envelope.signed", "envelope", e.ID, map[string]any{"archived": e.SignedPath != ""})
	return e, nil
}

func safeName(s string) string {
	s = strings.Map(func(r rune) rune {
		if strings.ContainsRune(`/\:*?"<>|`, r) || r < 32 {
			return '-'
		}
		return r
	}, s)
	return strings.TrimSpace(s)
}

// ListEnvelopes returns the envelopes the person may see.
func (s *Service) ListEnvelopes(ctx context.Context, org string, a Actor) ([]Envelope, error) {
	st, _ := s.Settings(ctx, org)
	all, err := loadAll[Envelope](ctx, s, org, KindEnvelope)
	if err != nil {
		return nil, err
	}
	out := []Envelope{}
	for _, e := range all {
		if s.canEnvelope(a, st, e.Dept) || e.CreatedBy == a.ID {
			out = append(out, e)
		}
	}
	return out, nil
}
