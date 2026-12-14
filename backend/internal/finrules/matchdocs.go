package finrules

import (
	"bytes"
	"encoding/csv"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"strconv"
	"strings"

	"github.com/xuri/excelize/v2"
)

// Loading the documents of a three-way match (threeway.go) from what companies really have: a CFDI (the XML of the
// Mexican electronic invoice), an Excel sheet or a CSV export of the order and of the receipts.

// MaxMatchFile bounds what is read from one document.
const MaxMatchFile = 8 << 20

// ParseCFDI reads a CFDI 3.3 / 4.0 invoice. It reads local names, so any namespace prefix works. Taxes withheld
// (retenciones) are not part of what the order says, so they are added back to Total: Total is the gross, and the
// lines' own figures compare with the order.
func ParseCFDI(data []byte) (MatchDoc, error) {
	if len(data) == 0 || len(data) > MaxMatchFile {
		return MatchDoc{}, errors.New("el archivo de la factura está vacío o es demasiado grande")
	}
	dec := xml.NewDecoder(bytes.NewReader(data))
	dec.Strict = false
	dec.Entity = nil // never resolve entities: nothing external is read
	var doc MatchDoc
	var cur *MatchLine
	var serie, folio string
	var sawRoot bool
	var retained float64
	inRetenciones := 0
	for {
		tok, err := dec.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return MatchDoc{}, errors.New("el archivo de la factura no es un CFDI legible")
		}
		switch t := tok.(type) {
		case xml.StartElement:
			a := attrs(t)
			switch t.Name.Local {
			case "Comprobante":
				sawRoot = true
				serie, folio = a["Serie"], a["Folio"]
				doc.Currency = strings.ToUpper(a["Moneda"])
				doc.Date = datePart(a["Fecha"])
				doc.Total = parseNum(a["Total"])
				doc.Rate = parseNum(a["TipoCambio"])
			case "Emisor":
				doc.Supplier, doc.TaxID = a["Nombre"], strings.ToUpper(a["Rfc"])
			case "Concepto":
				l := MatchLine{
					Key: a["NoIdentificacion"], Description: a["Descripcion"], Category: a["ClaveProdServ"],
					Qty: parseNum(a["Cantidad"]), UnitPrice: parseNum(a["ValorUnitario"]), Discount: parseNum(a["Descuento"]),
				}
				if l.Key == "" {
					l.Key = a["ClaveProdServ"] + ":" + a["Descripcion"]
				}
				doc.Lines = append(doc.Lines, l)
				cur = &doc.Lines[len(doc.Lines)-1]
			case "Retenciones":
				inRetenciones++
			case "Retencion":
				if inRetenciones > 0 && cur != nil {
					retained += parseNum(a["Importe"])
				}
			case "Traslado":
				if cur != nil && inRetenciones == 0 && !strings.EqualFold(a["TipoFactor"], "Exento") {
					cur.TaxAmount += parseNum(a["Importe"])
					if r := parseNum(a["TasaOCuota"]); r > 0 && (a["Impuesto"] == "002" || cur.TaxRate == 0) {
						cur.TaxRate = r
					}
				}
			case "TimbreFiscalDigital":
				if u := a["UUID"]; u != "" {
					doc.Ref = strings.ToUpper(u)
				}
			}
		case xml.EndElement:
			switch t.Name.Local {
			case "Concepto":
				cur = nil
			case "Retenciones":
				if inRetenciones > 0 {
					inRetenciones--
				}
			}
		}
	}
	if !sawRoot || len(doc.Lines) == 0 {
		return MatchDoc{}, errors.New("el archivo no parece una factura CFDI (no trae comprobante o conceptos)")
	}
	if doc.Ref == "" {
		doc.Ref = strings.TrimSpace(serie + "-" + folio)
	}
	doc.Total = r2(doc.Total + retained)
	return doc, nil
}

func attrs(t xml.StartElement) map[string]string {
	m := make(map[string]string, len(t.Attr))
	for _, a := range t.Attr {
		m[a.Name.Local] = strings.TrimSpace(a.Value)
	}
	return m
}

func datePart(s string) string {
	if len(s) >= 10 {
		return s[:10]
	}
	return s
}

// ParseNumber reads an amount the way people write it: «1,234.56», «1.234,56», «$ 1 234,5», «16 %».
func ParseNumber(s string) (float64, bool) {
	t := strings.TrimSpace(s)
	if t == "" {
		return 0, false
	}
	neg := strings.HasPrefix(t, "(") && strings.HasSuffix(t, ")")
	var b strings.Builder
	for _, r := range t {
		switch {
		case r >= '0' && r <= '9', r == '.', r == ',', r == '-':
			b.WriteRune(r)
		}
	}
	x := b.String()
	if x == "" {
		return 0, false
	}
	lastDot, lastCom := strings.LastIndex(x, "."), strings.LastIndex(x, ",")
	switch {
	case lastDot >= 0 && lastCom >= 0:
		if lastCom > lastDot { // 1.234,56
			x = strings.ReplaceAll(strings.ReplaceAll(x, ".", ""), ",", ".")
		} else {
			x = strings.ReplaceAll(x, ",", "")
		}
	case lastCom >= 0:
		// «1,234» is a thousand when three digits follow the only comma; «1,5» a decimal
		if strings.Count(x, ",") > 1 || len(x)-lastCom-1 == 3 {
			x = strings.ReplaceAll(x, ",", "")
		} else {
			x = strings.ReplaceAll(x, ",", ".")
		}
	case strings.Count(x, ".") > 1:
		x = strings.ReplaceAll(x, ".", "")
	}
	f, err := strconv.ParseFloat(x, 64)
	if err != nil {
		return 0, false
	}
	if neg && f > 0 {
		f = -f
	}
	return f, true
}

func parseNum(s string) float64 {
	f, _ := ParseNumber(s)
	return f
}

// ReadTable reads the first sheet of an Excel file (.xlsx) or a CSV (comma or semicolon) into rows of text.
func ReadTable(name string, data []byte) ([][]string, error) {
	if len(data) == 0 || len(data) > MaxMatchFile {
		return nil, errors.New("el archivo está vacío o es demasiado grande")
	}
	lower := strings.ToLower(name)
	if strings.HasSuffix(lower, ".xlsx") || strings.HasSuffix(lower, ".xlsm") || bytes.HasPrefix(data, []byte("PK")) {
		f, err := excelize.OpenReader(bytes.NewReader(data))
		if err != nil {
			return nil, errors.New("no se pudo abrir el Excel: ¿está dañado o protegido con contraseña?")
		}
		defer f.Close()
		sheets := f.GetSheetList()
		if len(sheets) == 0 {
			return nil, errors.New("el Excel no tiene hojas")
		}
		rows, err := f.GetRows(sheets[0])
		if err != nil {
			return nil, errors.New("no se pudo leer la primera hoja del Excel")
		}
		return rows, nil
	}
	text := strings.TrimPrefix(string(data), "\xef\xbb\xbf")
	r := csv.NewReader(strings.NewReader(text))
	r.FieldsPerRecord = -1
	r.LazyQuotes = true
	first := text
	if i := strings.IndexByte(text, '\n'); i >= 0 {
		first = text[:i]
	}
	if strings.Count(first, ";") > strings.Count(first, ",") {
		r.Comma = ';'
	} else if strings.Count(first, "\t") > strings.Count(first, ",") {
		r.Comma = '\t'
	}
	rows, err := r.ReadAll()
	if err != nil {
		return nil, errors.New("no se pudo leer el CSV: revisa que las filas tengan las mismas columnas")
	}
	return rows, nil
}

var tableCols = map[string][]string{
	"key":      {"clave", "sku", "codigo", "codigo de producto", "item", "no identificacion", "noidentificacion", "part", "part number", "articulo", "material", "producto"},
	"desc":     {"descripcion", "concepto", "description", "detalle", "nombre"},
	"qty":      {"cantidad", "cant", "qty", "quantity", "cantidad recibida", "recibido", "received"},
	"price":    {"precio unitario", "precio", "valor unitario", "unit price", "price", "costo unitario", "pu"},
	"taxrate":  {"tasa", "tasa iva", "iva %", "% iva", "tax rate", "tasa impuesto", "tasa de impuesto"},
	"taxamt":   {"iva", "impuesto", "importe iva", "importe impuesto", "tax", "tax amount", "iva importe"},
	"discount": {"descuento", "discount"},
	"category": {"categoria", "category", "rubro", "familia", "tipo de gasto"},
	"currency": {"moneda", "currency", "divisa"},
	"ref":      {"pedido", "po", "orden de compra", "oc", "folio", "referencia", "numero de pedido", "no. pedido", "uuid", "factura", "invoice", "recepcion", "no. recepcion"},
	"supplier": {"proveedor", "supplier", "vendor"},
	"taxid":    {"rfc", "rfc proveedor", "tax id", "nit", "ruc"},
	"date":     {"fecha", "date", "fecha factura"},
	"total":    {"total", "importe total", "monto total"},
}

func headerKey(h string) string {
	h = fold1(h)
	h = strings.NewReplacer("_", " ", ".", "", ":", "").Replace(h)
	for k, names := range tableCols {
		for _, n := range names {
			if h == strings.ReplaceAll(n, ".", "") {
				return k
			}
		}
	}
	return ""
}

// DocFromTable reads one document (order, receipt or invoice) from rows with a header: one line per row. Columns it
// does not know are ignored; the header row is found among the first ten rows. Rows without quantity and price are
// skipped (subtotals, notes). The document's reference, supplier, currency and date are read from the first row that
// has them.
func DocFromTable(rows [][]string) (MatchDoc, error) {
	hdr := -1
	var cols map[string]int
	for i := 0; i < len(rows) && i < 10; i++ {
		m := map[string]int{}
		for j, c := range rows[i] {
			if k := headerKey(c); k != "" {
				if _, dup := m[k]; !dup {
					m[k] = j
				}
			}
		}
		_, hasQty := m["qty"]
		_, hasPrice := m["price"]
		_, hasKey := m["key"]
		_, hasDesc := m["desc"]
		if hasQty && (hasPrice || hasKey || hasDesc) {
			hdr, cols = i, m
			break
		}
	}
	if hdr < 0 {
		return MatchDoc{}, errors.New("no encontré las columnas del documento: se necesita al menos «cantidad» y «precio unitario» (y la clave o la descripción de cada línea)")
	}
	get := func(row []string, k string) string {
		if j, ok := cols[k]; ok && j < len(row) {
			return strings.TrimSpace(row[j])
		}
		return ""
	}
	var doc MatchDoc
	for _, row := range rows[hdr+1:] {
		if doc.Ref == "" {
			doc.Ref = get(row, "ref")
		}
		if doc.Supplier == "" {
			doc.Supplier = get(row, "supplier")
		}
		if doc.TaxID == "" {
			doc.TaxID = strings.ToUpper(get(row, "taxid"))
		}
		if doc.Currency == "" {
			doc.Currency = strings.ToUpper(get(row, "currency"))
		}
		if doc.Date == "" {
			doc.Date = datePart(get(row, "date"))
		}
		q, okq := ParseNumber(get(row, "qty"))
		p, okp := ParseNumber(get(row, "price"))
		if !okq || (!okp && cols["price"] != 0) {
			continue
		}
		l := MatchLine{Key: get(row, "key"), Description: get(row, "desc"), Category: get(row, "category"), Qty: q, UnitPrice: p}
		if l.Key == "" && l.Description == "" {
			continue
		}
		if v, ok := ParseNumber(get(row, "discount")); ok {
			l.Discount = v
		}
		if v, ok := ParseNumber(get(row, "taxrate")); ok {
			l.TaxRate = rateOf(v)
		}
		if v, ok := ParseNumber(get(row, "taxamt")); ok {
			if _, isRate := cols["taxrate"]; !isRate && v > 0 && v <= 1 && l.net() > 100 {
				l.TaxRate = v // a column of «0.16» is a rate whatever it is called
			} else {
				l.TaxAmount = v
			}
		}
		doc.Lines = append(doc.Lines, l)
	}
	if len(doc.Lines) == 0 {
		return MatchDoc{}, errors.New("el documento no trae líneas con cantidad y precio")
	}
	if _, ok := cols["total"]; ok {
		// the last non-empty total of the sheet is the document's
		for i := len(rows) - 1; i > hdr; i-- {
			if v, ok := ParseNumber(get(rows[i], "total")); ok && v != 0 && get(rows[i], "qty") == "" {
				doc.Total = v
				break
			}
		}
	}
	return doc, nil
}

// rateOf turns «16», «0.16» or «16 %» into 0.16.
func rateOf(v float64) float64 {
	if v > 1 {
		return v / 100
	}
	return v
}

// LoadDoc reads a document from a file by its name: .xml is a CFDI, anything else is an Excel or CSV table.
func LoadDoc(name string, data []byte) (MatchDoc, error) {
	if strings.HasSuffix(strings.ToLower(name), ".xml") || bytes.HasPrefix(bytes.TrimSpace(data), []byte("<?xml")) || bytes.HasPrefix(bytes.TrimSpace(data), []byte("<cfdi:")) {
		return ParseCFDI(data)
	}
	rows, err := ReadTable(name, data)
	if err != nil {
		return MatchDoc{}, err
	}
	d, err := DocFromTable(rows)
	if err != nil {
		return MatchDoc{}, fmt.Errorf("%s: %w", name, err)
	}
	return d, nil
}
