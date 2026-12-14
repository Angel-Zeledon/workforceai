package cfdi

import (
	"archive/zip"
	"bytes"
	"errors"
	"fmt"
	"io"
	"path"
	"sort"
	"strings"

	"aiworkforce/backend/internal/fincents"
)

// Limits of one upload (a ZIP of the month's XML, or a watched folder).
const (
	MaxZipEntries     = 20000
	MaxZipTotalBytes  = 512 << 20 // inflated, all files together
	MaxZipEntryBytes  = 8 << 20
	MaxZipRatio       = 1000 // inflated / compressed of one entry
	MaxNestedZipDepth = 2
	MaxRows           = 20000
)

// StatusChecker is the optional connector to the SAT (estatus del CFDI). Without it every CFDI stays "sin verificar".
type StatusChecker interface {
	// Status returns "vigente", "cancelado" or "no encontrado".
	Status(uuid, emisorRFC, receptorRFC string, totalCents int64) (string, error)
}

// Options of a register.
type Options struct {
	Company   Company
	Direction string // "recibidas" | "emitidas" | "" (decide per invoice from the company RFC)
	Status    StatusChecker
	// Existing are invoices already registered before this upload (key -> where), so that a repeated UUID is found
	// across uploads and across ZIPs.
	Existing map[string]string
}

// Skip is a file that was not an invoice, with the reason in plain words.
type Skip struct {
	Source string
	Reason string
}

// Row is one invoice in the register.
type Row struct {
	Invoice
	N         int    // position in the register (1-based): the "fila de origen" of every derived number
	Direction string // recibida | emitida | ajena | ""
	Estatus   string // sin verificar | vigente | cancelado | no encontrado
	Duplicate bool   // repeated key: shown, but not added to any total
	DupOf     string // source of the first copy
}

// Register is the invoice register of one upload.
type Register struct {
	Opt     Options
	Rows    []Row
	Skipped []Skip
	Notes   []string

	seen   map[string]int // key -> index in Rows
	seen2  map[string]int // emisor|serie|folio|total -> index
	budget int64          // inflated bytes still allowed
	files  int
}

// NewRegister starts an empty register.
func NewRegister(opt Options) *Register {
	opt.Company.RFC = up(opt.Company.RFC)
	return &Register{Opt: opt, seen: map[string]int{}, seen2: map[string]int{}, budget: MaxZipTotalBytes}
}

// AddFile reads one file by its content: a ZIP is opened, an XML is parsed, anything else is skipped with a reason.
func (r *Register) AddFile(name string, data []byte) {
	r.addFile(name, data, 0)
}

func (r *Register) addFile(name string, data []byte, depth int) {
	switch {
	case len(data) >= 4 && bytes.Equal(data[:4], []byte("PK\x03\x04")):
		if err := r.addZip(name, data, depth); err != nil {
			r.Skipped = append(r.Skipped, Skip{name, "No se pudo abrir el ZIP: " + zipReason(err)})
		}
	case bytes.Contains(data[:min(len(data), 2048)], []byte("<")):
		r.addXML(name, data)
	default:
		r.Skipped = append(r.Skipped, Skip{name, "No es un XML de factura."})
	}
}

// AddZip opens a ZIP of XML invoices (nested ZIPs up to two levels). Inflated size, entry count, ratio and the size of
// each file are bounded; a declared size is never trusted (the bytes actually read are counted).
func (r *Register) AddZip(name string, data []byte) error { return r.addZip(name, data, 0) }

var errZip = errors.New("zip")

func zipReason(err error) string {
	switch {
	case errors.Is(err, errZip):
		return strings.TrimPrefix(err.Error(), "zip: ")
	default:
		return "el archivo está dañado o no es un ZIP."
	}
}

func (r *Register) addZip(name string, data []byte, depth int) error {
	if depth >= MaxNestedZipDepth {
		return fmt.Errorf("%w: hay ZIP dentro de ZIP más de %d veces", errZip, MaxNestedZipDepth)
	}
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return err
	}
	if len(zr.File) > MaxZipEntries {
		return fmt.Errorf("%w: trae %d archivos y el máximo es %d; divídelo por mes", errZip, len(zr.File), MaxZipEntries)
	}
	for _, f := range zr.File {
		if f.FileInfo().IsDir() {
			continue
		}
		label := name + "!" + cleanName(f.Name)
		base := path.Base(strings.ReplaceAll(f.Name, "\\", "/"))
		if strings.HasPrefix(f.Name, "__MACOSX/") || strings.HasPrefix(base, "._") || base == ".DS_Store" {
			continue
		}
		lower := strings.ToLower(base)
		isZip := strings.HasSuffix(lower, ".zip")
		if !strings.HasSuffix(lower, ".xml") && !isZip {
			if strings.HasSuffix(lower, ".pdf") {
				r.Notes = appendOnce(r.Notes, "Los PDF del ZIP se ignoran: el XML es el documento válido.")
				continue
			}
			r.Skipped = append(r.Skipped, Skip{label, "No es un XML de factura."})
			continue
		}
		if f.UncompressedSize64 > MaxZipEntryBytes && !isZip {
			r.Skipped = append(r.Skipped, Skip{label, fmt.Sprintf("Pesa más de %d MB: es demasiado grande para una factura.", MaxZipEntryBytes>>20)})
			continue
		}
		if f.CompressedSize64 > 0 && f.UncompressedSize64/f.CompressedSize64 > MaxZipRatio {
			r.Skipped = append(r.Skipped, Skip{label, "Se descarta: se infla de forma desproporcionada y puede ser un archivo malicioso."})
			continue
		}
		rc, err := f.Open()
		if err != nil {
			r.Skipped = append(r.Skipped, Skip{label, "No se pudo leer dentro del ZIP."})
			continue
		}
		limit := int64(MaxZipEntryBytes)
		if isZip {
			limit = 64 << 20
		}
		if limit > r.budget {
			limit = r.budget
		}
		b, rerr := io.ReadAll(io.LimitReader(rc, limit+1))
		rc.Close()
		if rerr != nil {
			r.Skipped = append(r.Skipped, Skip{label, "No se pudo leer dentro del ZIP."})
			continue
		}
		if int64(len(b)) > limit {
			if r.budget <= int64(MaxZipEntryBytes) {
				return fmt.Errorf("%w: el contenido inflado pasa de %d MB; divídelo en varios ZIP", errZip, MaxZipTotalBytes>>20)
			}
			r.Skipped = append(r.Skipped, Skip{label, "Pesa demasiado para ser una factura."})
			continue
		}
		r.budget -= int64(len(b))
		if isZip {
			r.addFile(label, b, depth+1)
		} else {
			r.addXML(label, b)
		}
	}
	return nil
}

func cleanName(s string) string {
	s = strings.ReplaceAll(s, "\\", "/")
	var b strings.Builder
	for _, c := range s {
		if c >= 0x20 && c != 0x7f {
			b.WriteRune(c)
		}
	}
	t := b.String()
	if len(t) > 200 {
		t = t[:200]
	}
	return t
}

func appendOnce(l []string, s string) []string {
	for _, x := range l {
		if x == s {
			return l
		}
	}
	return append(l, s)
}

// AddXML parses one XML (a CFDI, or a Facturae with several invoices) and adds what it holds.
func (r *Register) AddXML(name string, data []byte) { r.addXML(name, data) }

func (r *Register) addXML(name string, data []byte) {
	r.files++
	invs, err := ParseAny(name, data)
	if err != nil {
		r.Skipped = append(r.Skipped, Skip{name, skipReason(err)})
		return
	}
	for _, inv := range invs {
		if len(r.Rows) >= MaxRows {
			r.Skipped = append(r.Skipped, Skip{name, fmt.Sprintf("El registro llegó a %d facturas; sube el resto en otro lote.", MaxRows)})
			return
		}
		r.add(inv)
	}
}

func skipReason(err error) string {
	switch {
	case errors.Is(err, ErrNotInvoice):
		return "El XML no es un CFDI ni una factura Facturae."
	case strings.Contains(err.Error(), "DOCTYPE"):
		return "Se rechaza: trae una declaración DOCTYPE/entidades, que no se aceptan por seguridad."
	case strings.Contains(err.Error(), "too deeply"), strings.Contains(err.Error(), "too many"), strings.Contains(err.Error(), "exceeds"):
		return "El XML es demasiado grande o complejo para ser una factura."
	default:
		return "El XML está dañado o incompleto y no se pudo leer."
	}
}

func (r *Register) add(inv Invoice) {
	row := Row{Invoice: inv, N: len(r.Rows) + 1, Estatus: "sin verificar"}
	c := r.Opt.Company
	switch {
	case c.RFC == "":
	case inv.EmisorRFC == c.RFC:
		row.Direction = "emitida"
	case inv.ReceptorRFC == c.RFC:
		row.Direction = "recibida"
	default:
		row.Direction = "ajena"
	}
	if r.Opt.Direction == "recibidas" && row.Direction == "emitida" {
		row.flag(FlagReceptor, "revisar", "Es una factura emitida por la propia empresa y se cargó como recibida.")
	}
	if r.Opt.Direction == "emitidas" && row.Direction == "recibida" {
		row.flag(FlagReceptor, "revisar", "Es una factura recibida y se cargó como emitida.")
	}
	if c.RFC != "" && row.Direction == "ajena" {
		row.flag(FlagReceptor, "revisar", fmt.Sprintf("Ni el emisor (%s) ni el receptor (%s) son la empresa (%s): no es de esta empresa.", inv.EmisorRFC, inv.ReceptorRFC, c.RFC))
	}
	if c.RFC != "" && row.Direction == "recibida" && inv.Tipo != "P" {
		if c.Nombre != "" && inv.ReceptorNombre != "" && NormName(c.Nombre) != NormName(inv.ReceptorNombre) {
			row.flag(FlagReceptorNombre, "revisar", fmt.Sprintf("El nombre del receptor («%s») no coincide con el de la empresa («%s»). El CFDI 4.0 exige el nombre tal cual en la constancia fiscal; revisa con tu asesor.", inv.ReceptorNombre, c.Nombre))
		}
		if c.Regimen != "" && inv.ReceptorRegimen != "" && inv.ReceptorRegimen != c.Regimen {
			row.flag(FlagReceptorRegimen, "revisar", fmt.Sprintf("El régimen del receptor (%s) no es el de la empresa (%s).", inv.ReceptorRegimen, c.Regimen))
		}
		if c.CP != "" && inv.ReceptorCP != "" && inv.ReceptorCP != c.CP {
			row.flag(FlagReceptorCP, "revisar", fmt.Sprintf("El código postal del receptor (%s) no es el de la empresa (%s).", inv.ReceptorCP, c.CP))
		}
	}
	if r.Opt.Status != nil && inv.UUID != "" {
		if st, err := r.Opt.Status.Status(inv.UUID, inv.EmisorRFC, inv.ReceptorRFC, inv.Total); err == nil && st != "" {
			row.Estatus = st
			row.Flags = removeFlag(row.Flags, FlagSinVerificar)
			if st == "cancelado" {
				row.flag(FlagCancelado, "revisar", "El SAT lo reporta cancelado: no lo registres ni lo pagues.")
			}
		}
	}
	// duplicates, across files, ZIPs and earlier uploads
	if inv.Key != "" {
		if i, ok := r.seen[inv.Key]; ok {
			first := r.Rows[i]
			row.Duplicate, row.DupOf = true, first.Source
			if first.Total != inv.Total || first.EmisorRFC != inv.EmisorRFC {
				row.flag(FlagDuplicadoDistinto, "revisar", fmt.Sprintf("El mismo folio fiscal ya está en %s pero con otros datos (total o emisor): revisa cuál es el bueno.", first.Source))
			} else {
				row.flag(FlagDuplicado, "revisar", fmt.Sprintf("El mismo folio fiscal ya está en %s: no se suma otra vez.", first.Source))
			}
		} else if where, ok := r.Opt.Existing[inv.Key]; ok {
			row.Duplicate, row.DupOf = true, where
			row.flag(FlagDuplicado, "revisar", fmt.Sprintf("El mismo folio fiscal ya estaba registrado (%s): no se suma otra vez.", where))
		} else {
			r.seen[inv.Key] = len(r.Rows)
		}
	}
	if inv.Folio != "" && inv.EmisorRFC != "" && !row.Duplicate {
		k := inv.EmisorRFC + "|" + inv.Serie + "|" + inv.Folio + "|" + fincents.Format(inv.Total)
		if i, ok := r.seen2[k]; ok && r.Rows[i].UUID != inv.UUID {
			row.flag(FlagPosibleDuplicado, "revisar", fmt.Sprintf("Mismo emisor, serie, folio e importe que %s pero otro folio fiscal: puede ser una refacturación o un duplicado.", r.Rows[i].Source))
		} else if !ok {
			r.seen2[k] = len(r.Rows)
		}
	}
	r.Rows = append(r.Rows, row)
}

func removeFlag(fl []Flag, code string) []Flag {
	out := fl[:0:0]
	for _, f := range fl {
		if f.Code != code {
			out = append(out, f)
		}
	}
	return out
}

// Finalize adds the flags that need every file: a PPD invoice with no payment complement among the files loaded, and a
// complement that pays more than the invoice. Call it once, after the last file.
func (r *Register) Finalize() {
	paid := map[string]int64{} // UUID -> total paid by complements (loaded, not duplicated)
	seenPay := map[string]bool{}
	for _, row := range r.Rows {
		if row.Duplicate {
			continue
		}
		for _, p := range row.Pagos {
			for _, d := range p.Related {
				if d.UUID != "" {
					paid[d.UUID] += d.Pagado
					seenPay[d.UUID] = true
				}
			}
		}
	}
	for i := range r.Rows {
		row := &r.Rows[i]
		if row.Duplicate || row.Country != "MX" || row.Tipo != "I" {
			continue
		}
		if row.MetodoPago == "PPD" && !seenPay[row.UUID] {
			row.flag(FlagPPDSinComplemento, "revisar", "Es PPD (pago en parcialidades o diferido) y no hay complemento de pago en los archivos cargados. Sin él, el pago puede no ser deducible ni acreditable; revisa con tu asesor.")
		}
		if row.MetodoPago == "PPD" && seenPay[row.UUID] && row.Moneda == row.Base() && paid[row.UUID] > row.Total {
			row.flag(FlagPagoDeMas, "revisar", fmt.Sprintf("Los complementos suman %s, más que el total de la factura (%s).", fincents.Format(paid[row.UUID]), fincents.Format(row.Total)))
		}
	}
	if r.Opt.Company.RFC == "" {
		r.Notes = appendOnce(r.Notes, "No se indicó el RFC de la empresa: no se comprobó si el receptor es la empresa.")
	}
	if r.Opt.Status == nil {
		r.Notes = appendOnce(r.Notes, "Sin conexión con el SAT: ningún CFDI se verificó contra cancelaciones («sin verificar»).")
	}
}

// Summary totals, per currency, computed in integers from the non-duplicate rows.
type Total struct {
	Moneda   string
	Facturas int
	Subtotal int64 // with the sign of each document (credit notes subtract)
	Traslado int64
	Retenido int64
	Total    int64
}

// Totals adds up the register by currency (recibidas and emitidas together unless Direction filters), in cents.
func (r *Register) Totals() []Total {
	m := map[string]*Total{}
	for _, row := range r.Rows {
		e := row.Efecto()
		if row.Duplicate || e == 0 {
			continue
		}
		t := m[row.Moneda]
		if t == nil {
			t = &Total{Moneda: row.Moneda}
			m[row.Moneda] = t
		}
		t.Facturas++
		t.Subtotal += e * (row.Subtotal - row.Descuento)
		t.Traslado += e * row.Traslados
		t.Retenido += e * row.Retenciones
		t.Total += e * row.Total
	}
	out := make([]Total, 0, len(m))
	for _, t := range m {
		out = append(out, *t)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Moneda < out[j].Moneda })
	return out
}

// Counts by flag code over the non-duplicate rows plus the duplicates themselves.
func (r *Register) FlagCounts() map[string]int {
	m := map[string]int{}
	for _, row := range r.Rows {
		for _, f := range row.Flags {
			m[f.Code]++
		}
	}
	return m
}
