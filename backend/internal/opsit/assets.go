package opsit

import (
	"context"
	"encoding/csv"
	"io"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

// Assets and licenses from CSV (change 18 of the audit): IT exports from Intune, Jamf, an ITAM or a spreadsheet, uploads
// the file here and reads the report: licenses nobody uses, equipment without an owner or held by somebody who left,
// warranties and licenses that end soon. Nothing is written anywhere: it is a reading.

// Limits of an import.
const (
	MaxCSVRows  = 20000
	MaxCSVBytes = 5 << 20
)

// Asset is one device.
type Asset struct {
	ID        string     `json:"id"`
	Tag       string     `json:"tag"`
	Serial    string     `json:"serial"`
	Model     string     `json:"model"`
	Kind      string     `json:"kind"`
	OwnerID   string     `json:"owner_id,omitempty"`   // a person of the company
	OwnerText string     `json:"owner_text,omitempty"` // what the file said (an e-mail or a name), kept when it did not match anybody
	Location  string     `json:"location,omitempty"`
	Status    string     `json:"status,omitempty"`
	Warranty  *time.Time `json:"warranty,omitempty"`
}

// License is one product's licenses.
type License struct {
	ID        string     `json:"id"`
	Product   string     `json:"product"`
	Vendor    string     `json:"vendor,omitempty"`
	Purchased int        `json:"purchased"`
	Assigned  int        `json:"assigned"`
	Used      int        `json:"used"` // assigned and active in the last 90 days
	UnitCost  float64    `json:"unit_cost"`
	Currency  string     `json:"currency,omitempty"`
	Expires   *time.Time `json:"expires,omitempty"`
}

// ImportResult says what a file did.
type ImportResult struct {
	Created  int      `json:"created"`
	Updated  int      `json:"updated"`
	Skipped  int      `json:"skipped"`
	Problems []string `json:"problems"` // lines that could not be read, in plain words
}

var assetCols = map[string][]string{
	"tag":      {"tag", "etiqueta", "asset tag", "asset_tag", "activo", "inventario", "id activo"},
	"serial":   {"serie", "serial", "serial number", "serialnumber", "numero de serie", "no. de serie"},
	"model":    {"modelo", "model", "device model", "equipo"},
	"kind":     {"tipo", "type", "category", "categoria", "device type"},
	"owner":    {"responsable", "owner", "assigned to", "assigned_to", "usuario", "user", "email", "primary user", "user principal name", "upn", "asignado a"},
	"location": {"ubicacion", "location", "sede", "site"},
	"status":   {"estado", "status", "state"},
	"warranty": {"garantia", "warranty", "warranty end", "warranty_end", "fin de garantia", "warranty expiration"},
}

var licCols = map[string][]string{
	"product":   {"producto", "product", "licencia", "license", "software", "sku"},
	"vendor":    {"proveedor", "vendor", "fabricante", "publisher"},
	"purchased": {"compradas", "purchased", "cantidad", "quantity", "total", "licenses", "seats"},
	"assigned":  {"asignadas", "assigned", "en uso", "in use", "allocated"},
	"used":      {"activas", "active", "usadas", "used", "active_90d", "activas 90 dias", "active last 90 days"},
	"cost":      {"costo", "cost", "unit cost", "costo unitario", "precio", "price", "unit_cost"},
	"currency":  {"moneda", "currency"},
	"expires":   {"vence", "expires", "expiration", "renewal", "renovacion", "vencimiento", "end date"},
}

func readCSV(r io.Reader) ([][]string, error) {
	b, err := io.ReadAll(io.LimitReader(r, MaxCSVBytes+1))
	if err != nil {
		return nil, invalid("No pude leer el archivo.")
	}
	if len(b) > MaxCSVBytes {
		return nil, invalid("El archivo es muy grande (máximo 5 MB). Divídelo en partes.")
	}
	txt := string(b)
	txt = strings.TrimPrefix(txt, bom)
	if !utf8.ValidString(txt) {
		txt = strings.ToValidUTF8(txt, "?")
	}
	first := txt
	if i := strings.IndexByte(txt, '\n'); i >= 0 {
		first = txt[:i]
	}
	cr := csv.NewReader(strings.NewReader(txt))
	cr.Comma = ','
	if strings.Count(first, ";") > strings.Count(first, ",") {
		cr.Comma = ';'
	} else if strings.Count(first, "\t") > strings.Count(first, ",") {
		cr.Comma = '\t'
	}
	cr.FieldsPerRecord = -1
	cr.LazyQuotes = true
	rows, err := cr.ReadAll()
	if err != nil {
		return nil, invalid("El archivo no parece un CSV: guárdalo desde Excel como «CSV UTF-8».")
	}
	if len(rows) < 2 {
		return nil, invalid("El archivo no tiene filas.")
	}
	if len(rows)-1 > MaxCSVRows {
		return nil, invalid("El archivo tiene más de %d filas. Divídelo en partes.", MaxCSVRows)
	}
	return rows, nil
}

func colIndex(header []string, cols map[string][]string) map[string]int {
	out := map[string]int{}
	for i, h := range header {
		hk := key(h)
		for name, aliases := range cols {
			if _, done := out[name]; done {
				continue
			}
			for _, al := range aliases {
				if hk == key(al) {
					out[name] = i
				}
			}
		}
	}
	return out
}

func cell(row []string, idx map[string]int, name string) string {
	i, ok := idx[name]
	if !ok || i >= len(row) {
		return ""
	}
	return clean(row[i], 200)
}

func parseDate(s string) *time.Time {
	s = strings.TrimSpace(s)
	for _, l := range []string{"2006-01-02", "02/01/2006", "2/1/2006", "2006/01/02", "01/02/2006", time.RFC3339, "2006-01-02 15:04:05"} {
		if t, err := time.Parse(l, s); err == nil {
			t = day(t)
			return &t
		}
	}
	return nil
}

func parseInt(s string) (int, bool) {
	s = strings.ReplaceAll(strings.TrimSpace(s), ",", "")
	if s == "" {
		return 0, true
	}
	n, err := strconv.Atoi(s)
	return n, err == nil && n >= 0
}

func (s *Service) itOnly(ctx context.Context, org string, a Actor) error {
	if s.isIT(ctx, org, a) || a.Business {
		return nil
	}
	return forbidden("El inventario de activos y licencias lo ve TI o la dirección.")
}

// ImportAssets reads a CSV of devices. A device is identified by its serial number (or its tag): importing again updates it.
func (s *Service) ImportAssets(ctx context.Context, org string, a Actor, r io.Reader) (ImportResult, error) {
	if err := s.itOnly(ctx, org, a); err != nil {
		return ImportResult{}, err
	}
	rows, err := readCSV(r)
	if err != nil {
		return ImportResult{}, err
	}
	idx := colIndex(rows[0], assetCols)
	if _, ok := idx["serial"]; !ok {
		if _, ok2 := idx["tag"]; !ok2 {
			return ImportResult{}, invalid("Falta la columna de número de serie (o de etiqueta de activo).")
		}
	}
	existing, _ := loadAll[Asset](ctx, s, org, KindAsset)
	bySerial := map[string]Asset{}
	for _, e := range existing {
		bySerial[key(e.Serial)+"|"+key(e.Tag)] = e
		if e.Serial != "" {
			bySerial["s|"+key(e.Serial)] = e
		}
		if e.Tag != "" {
			bySerial["t|"+key(e.Tag)] = e
		}
	}
	res := ImportResult{Problems: []string{}}
	for n, row := range rows[1:] {
		line := n + 2
		as := Asset{Tag: cell(row, idx, "tag"), Serial: cell(row, idx, "serial"), Model: cell(row, idx, "model"), Kind: cell(row, idx, "kind"),
			Location: cell(row, idx, "location"), Status: cell(row, idx, "status")}
		if as.Serial == "" && as.Tag == "" {
			res.Skipped++
			if len(res.Problems) < 20 {
				res.Problems = append(res.Problems, "Línea "+strconv.Itoa(line)+": no tiene serie ni etiqueta.")
			}
			continue
		}
		if w := cell(row, idx, "warranty"); w != "" {
			if as.Warranty = parseDate(w); as.Warranty == nil && len(res.Problems) < 20 {
				res.Problems = append(res.Problems, "Línea "+strconv.Itoa(line)+": la fecha de garantía «"+w+"» no se entiende; usa AAAA-MM-DD.")
			}
		}
		if o := cell(row, idx, "owner"); o != "" {
			as.OwnerText = o
			if p, ok := s.findPerson(ctx, org, o); ok {
				as.OwnerID = p.ID
			}
		}
		prev, found := bySerial["s|"+key(as.Serial)]
		if !found || as.Serial == "" {
			prev, found = bySerial["t|"+key(as.Tag)]
		}
		if found {
			as.ID = prev.ID
			res.Updated++
		} else {
			as.ID = newID("as")
			res.Created++
		}
		if err := s.put(ctx, org, KindAsset, as.ID, "", as.OwnerID, a.ID, as); err != nil {
			return res, err
		}
		if as.Serial != "" {
			bySerial["s|"+key(as.Serial)] = as
		}
		if as.Tag != "" {
			bySerial["t|"+key(as.Tag)] = as
		}
	}
	s.audit(ctx, org, a.ID, "opsit.assets_imported", "assets", "csv", map[string]any{"created": res.Created, "updated": res.Updated, "skipped": res.Skipped})
	return res, nil
}

func (s *Service) findPerson(ctx context.Context, org, text string) (PersonInfo, bool) {
	if s.People == nil {
		return PersonInfo{}, false
	}
	return s.People.Find(ctx, org, text)
}

// ImportLicenses reads a CSV of licenses (one row per product). A product is identified by its name and vendor.
func (s *Service) ImportLicenses(ctx context.Context, org string, a Actor, r io.Reader) (ImportResult, error) {
	if err := s.itOnly(ctx, org, a); err != nil {
		return ImportResult{}, err
	}
	rows, err := readCSV(r)
	if err != nil {
		return ImportResult{}, err
	}
	idx := colIndex(rows[0], licCols)
	if _, ok := idx["product"]; !ok {
		return ImportResult{}, invalid("Falta la columna del producto.")
	}
	if _, ok := idx["purchased"]; !ok {
		return ImportResult{}, invalid("Falta la columna de licencias compradas.")
	}
	existing, _ := loadAll[License](ctx, s, org, KindLicense)
	byKey := map[string]License{}
	for _, e := range existing {
		byKey[key(e.Product)+"|"+key(e.Vendor)] = e
	}
	res := ImportResult{Problems: []string{}}
	for n, row := range rows[1:] {
		line := n + 2
		l := License{Product: cell(row, idx, "product"), Vendor: cell(row, idx, "vendor"), Currency: strings.ToUpper(cell(row, idx, "currency"))}
		if l.Product == "" {
			res.Skipped++
			continue
		}
		var ok1, ok2, ok3 bool
		l.Purchased, ok1 = parseInt(cell(row, idx, "purchased"))
		l.Assigned, ok2 = parseInt(cell(row, idx, "assigned"))
		l.Used, ok3 = parseInt(cell(row, idx, "used"))
		if !ok1 || !ok2 || !ok3 {
			res.Skipped++
			if len(res.Problems) < 20 {
				res.Problems = append(res.Problems, "Línea "+strconv.Itoa(line)+": las cantidades deben ser números.")
			}
			continue
		}
		if _, has := idx["used"]; !has {
			l.Used = l.Assigned // no usage column: we cannot say they are idle
		}
		if c := strings.ReplaceAll(strings.ReplaceAll(cell(row, idx, "cost"), "$", ""), ",", ""); c != "" {
			l.UnitCost, _ = strconv.ParseFloat(c, 64)
		}
		if e := cell(row, idx, "expires"); e != "" {
			l.Expires = parseDate(e)
		}
		k := key(l.Product) + "|" + key(l.Vendor)
		if prev, found := byKey[k]; found {
			l.ID = prev.ID
			res.Updated++
		} else {
			l.ID = newID("lic")
			res.Created++
		}
		byKey[k] = l
		if err := s.put(ctx, org, KindLicense, l.ID, "", "", a.ID, l); err != nil {
			return res, err
		}
	}
	s.audit(ctx, org, a.ID, "opsit.licenses_imported", "licenses", "csv", map[string]any{"created": res.Created, "updated": res.Updated, "skipped": res.Skipped})
	return res, nil
}

// InventoryReport is what the lead of IT reads.
type InventoryReport struct {
	Assets          int                `json:"assets"`
	Licenses        int                `json:"licenses"`
	NoOwner         []Asset            `json:"no_owner"`        // equipment nobody answers for
	OwnerLeft       []Asset            `json:"owner_left"`      // the person is not in the company any more
	OwnerUnknown    []Asset            `json:"owner_unknown"`   // the file names somebody who is not in the directory
	WarrantyEnding  []Asset            `json:"warranty_ending"` // within 90 days
	UnusedLicenses  []Unused           `json:"unused_licenses"` // paid and not used
	LicensesEnding  []License          `json:"licenses_ending"` // within 90 days
	WastedByCurrent map[string]float64 `json:"wasted_by_currency"`
}

// Unused is a product with licenses that cost money and nobody uses.
type Unused struct {
	License
	Idle  int     `json:"idle"` // purchased - used
	Value float64 `json:"value"`
}

// Inventory builds the report. It reads; it changes nothing.
func (s *Service) Inventory(ctx context.Context, org string, a Actor) (InventoryReport, error) {
	if err := s.itOnly(ctx, org, a); err != nil {
		return InventoryReport{}, err
	}
	assets, err := loadAll[Asset](ctx, s, org, KindAsset)
	if err != nil {
		return InventoryReport{}, err
	}
	lics, err := loadAll[License](ctx, s, org, KindLicense)
	if err != nil {
		return InventoryReport{}, err
	}
	now := s.now()
	soon := now.AddDate(0, 0, 90)
	rep := InventoryReport{Assets: len(assets), Licenses: len(lics), NoOwner: []Asset{}, OwnerLeft: []Asset{}, OwnerUnknown: []Asset{}, WarrantyEnding: []Asset{},
		UnusedLicenses: []Unused{}, LicensesEnding: []License{}, WastedByCurrent: map[string]float64{}}
	for _, as := range assets {
		switch {
		case as.OwnerID == "" && as.OwnerText == "":
			rep.NoOwner = append(rep.NoOwner, as)
		case as.OwnerID == "":
			rep.OwnerUnknown = append(rep.OwnerUnknown, as)
		default:
			if p, ok := s.person(ctx, org, as.OwnerID); !ok || !p.Active {
				rep.OwnerLeft = append(rep.OwnerLeft, as)
			}
		}
		if as.Warranty != nil && !as.Warranty.After(soon) {
			rep.WarrantyEnding = append(rep.WarrantyEnding, as)
		}
	}
	for _, l := range lics {
		if idle := l.Purchased - l.Used; idle > 0 {
			v := float64(idle) * l.UnitCost
			rep.UnusedLicenses = append(rep.UnusedLicenses, Unused{License: l, Idle: idle, Value: v})
			rep.WastedByCurrent[l.Currency] += v
		}
		if l.Expires != nil && !l.Expires.After(soon) {
			rep.LicensesEnding = append(rep.LicensesEnding, l)
		}
	}
	sort.Slice(rep.UnusedLicenses, func(i, j int) bool { return rep.UnusedLicenses[i].Value > rep.UnusedLicenses[j].Value })
	return rep, nil
}

// assetsOf is the equipment on a person's name (for the leaver's checklist).
func (s *Service) assetsOf(ctx context.Context, org, userID string) []Asset {
	out, _ := loadRef[Asset](ctx, s, org, KindAsset, userID)
	return out
}

const bom = "\xef\xbb\xbf"
