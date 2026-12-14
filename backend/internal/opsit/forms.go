package opsit

import (
	"context"
	"fmt"
	"math"
	"regexp"
	"strings"
	"time"
)

// Guided forms of Operations (change 7, 9, 12 and 13 of the audit): S&OP monthly, inventory count, carta porte checklist and
// customs file checklist. A form is a list of typed fields; a run of it is checked by `Verify`, which only READS: it says
// what is missing or does not add up. It never issues, stamps or files anything (the carta porte is stamped by the
// company's invoicing provider, the pedimento is filed by the customs agent) and it never adjusts inventory.

// Form ids.
const (
	FormSOP     = "sop_monthly"
	FormCount   = "inventory_count"
	FormCarta   = "carta_porte"
	FormCustoms = "customs_file"
)

// Field types.
const (
	TText   = "text"
	TNumber = "number"
	TDate   = "date"
	TYesNo  = "yesno"
	TSelect = "select"
	TLong   = "long"
)

// L is a label in the three languages of the product.
type L struct {
	ES string `json:"es"`
	EN string `json:"en"`
	PT string `json:"pt"`
}

// FieldDef is one field of a form.
type FieldDef struct {
	Key      string   `json:"key"`
	Type     string   `json:"type"`
	Required bool     `json:"required,omitempty"`
	Options  []string `json:"options,omitempty"`
	Label    L        `json:"label"`
	Hint     L        `json:"hint,omitempty"`
}

// FormDef is a form.
type FormDef struct {
	ID     string     `json:"id"`
	Title  L          `json:"title"`
	Intro  L          `json:"intro"`
	Fields []FieldDef `json:"fields"`
	Table  []FieldDef `json:"table,omitempty"`  // columns of the lines (count lines, goods)
	Notice string     `json:"notice,omitempty"` // a code of the note that always shows («solo verificación»)
}

func fd(key, typ string, req bool, es, en, pt string) FieldDef {
	return FieldDef{Key: key, Type: typ, Required: req, Label: L{es, en, pt}}
}

func sel(key string, req bool, es, en, pt string, opts ...string) FieldDef {
	f := fd(key, TSelect, req, es, en, pt)
	f.Options = opts
	return f
}

var forms = []FormDef{
	{
		ID: FormSOP, Title: L{"S&OP mensual", "Monthly S&OP", "S&OP mensal"},
		Intro: L{"Prepara el paquete de la reunión: demanda, suministro y capacidad de una familia de productos.", "Prepare the meeting pack: demand, supply and capacity for a product family.", "Prepare o pacote da reunião: demanda, suprimento e capacidade de uma família de produtos."},
		Fields: []FieldDef{
			fd("period", TDate, true, "Mes (primer día)", "Month (first day)", "Mês (primeiro dia)"),
			fd("family", TText, true, "Familia de productos", "Product family", "Família de produtos"),
			fd("demand", TNumber, true, "Demanda de consenso (unidades)", "Consensus demand (units)", "Demanda de consenso (unidades)"),
			fd("supply", TNumber, true, "Plan de suministro (unidades)", "Supply plan (units)", "Plano de suprimento (unidades)"),
			fd("capacity", TNumber, true, "Capacidad disponible (unidades)", "Available capacity (units)", "Capacidade disponível (unidades)"),
			fd("stock_start", TNumber, true, "Inventario inicial (unidades)", "Opening inventory (units)", "Estoque inicial (unidades)"),
			fd("stock_target", TNumber, false, "Inventario objetivo (unidades)", "Target inventory (units)", "Estoque objetivo (unidades)"),
			fd("sales_adjustment", TNumber, false, "Ajuste comercial (unidades)", "Commercial adjustment (units)", "Ajuste comercial (unidades)"),
			fd("adjustment_owner", TText, false, "Quién respalda el ajuste", "Who stands behind the adjustment", "Quem respalda o ajuste"),
			fd("assumptions", TLong, true, "Supuestos", "Assumptions", "Premissas"),
			fd("decisions", TLong, false, "Decisiones a tomar", "Decisions needed", "Decisões a tomar"),
		},
	},
	{
		ID: FormCount, Title: L{"Conteo de inventario", "Inventory count", "Contagem de estoque"},
		Intro: L{"Captura el conteo de una zona. Se compara con el sistema y se muestran las diferencias; no se ajusta nada.", "Enter the count of a zone. It is compared with the system and the differences are shown; nothing is adjusted.", "Registre a contagem de uma zona. É comparada com o sistema e as diferenças são mostradas; nada é ajustado."},
		Fields: []FieldDef{
			fd("zone", TText, true, "Zona", "Zone", "Zona"),
			sel("abc", true, "Clase ABC", "ABC class", "Classe ABC", "A", "B", "C"),
			fd("date", TDate, true, "Fecha del conteo", "Count date", "Data da contagem"),
			sel("shift", false, "Turno", "Shift", "Turno", "day", "night"),
			fd("tolerance_pct", TNumber, false, "Tolerancia (%)", "Tolerance (%)", "Tolerância (%)"),
		},
		Table: []FieldDef{fd("sku", TText, true, "SKU", "SKU", "SKU"), fd("system", TNumber, true, "Sistema", "System", "Sistema"), fd("counted", TNumber, true, "Contado", "Counted", "Contado")},
	},
	{
		ID: FormCarta, Title: L{"Revisión de carta porte", "Carta porte check", "Revisão da carta porte"},
		Intro: L{"Revisa los datos contra la lista de verificación antes de pasarlos a quien timbra. Aquí no se emite ni se timbra nada.", "Check the data against the checklist before handing it to whoever stamps. Nothing is issued or stamped here.", "Revise os dados contra a lista antes de passar a quem emite. Aqui nada é emitido nem carimbado."},
		Fields: []FieldDef{
			fd("emisor_rfc", TText, true, "RFC del emisor", "Issuer tax id", "RFC do emissor"),
			fd("receptor_rfc", TText, true, "RFC del receptor", "Recipient tax id", "RFC do destinatário"),
			fd("fecha_salida", TDate, true, "Fecha de salida", "Departure date", "Data de saída"),
			fd("origen_cp", TText, true, "Código postal de origen", "Origin postal code", "CEP de origem"),
			fd("destino_cp", TText, true, "Código postal de destino", "Destination postal code", "CEP de destino"),
			fd("distancia_km", TNumber, true, "Distancia recorrida (km)", "Distance (km)", "Distância (km)"),
			fd("peso_bruto_total", TNumber, true, "Peso bruto total (kg)", "Total gross weight (kg)", "Peso bruto total (kg)"),
			fd("num_mercancias", TNumber, true, "Número de mercancías", "Number of goods", "Número de mercadorias"),
			fd("placa", TText, true, "Placa del vehículo", "Vehicle plate", "Placa do veículo"),
			fd("anio_modelo", TNumber, true, "Año del vehículo", "Vehicle year", "Ano do veículo"),
			fd("perm_sct", TText, true, "Tipo de permiso SCT", "SCT permit type", "Tipo de permissão SCT"),
			fd("num_perm_sct", TText, true, "Número de permiso SCT", "SCT permit number", "Número da permissão SCT"),
			fd("aseguradora_rc", TText, true, "Aseguradora de responsabilidad civil", "Liability insurer", "Seguradora de responsabilidade civil"),
			fd("poliza_rc", TText, true, "Póliza de responsabilidad civil", "Liability policy", "Apólice de responsabilidade civil"),
			fd("operador_nombre", TText, true, "Nombre del operador", "Driver name", "Nome do motorista"),
			fd("operador_rfc", TText, true, "RFC del operador", "Driver tax id", "RFC do motorista"),
			fd("operador_licencia", TText, true, "Licencia del operador", "Driver licence", "Licença do motorista"),
		},
		Table: []FieldDef{
			fd("clave_prod_serv", TText, true, "Clave de producto o servicio (SAT)", "Product or service key (SAT)", "Código de produto ou serviço (SAT)"),
			fd("descripcion", TText, true, "Descripción", "Description", "Descrição"),
			fd("cantidad", TNumber, true, "Cantidad", "Quantity", "Quantidade"),
			fd("clave_unidad", TText, true, "Clave de unidad", "Unit key", "Código da unidade"),
			fd("peso_kg", TNumber, true, "Peso (kg)", "Weight (kg)", "Peso (kg)"),
			sel("material_peligroso", false, "Material peligroso", "Hazardous material", "Material perigoso", "si", "no"),
			fd("clave_material_peligroso", TText, false, "Clave de material peligroso", "Hazardous material key", "Código de material perigoso"),
		},
		Notice: "verification_only",
	},
	{
		ID: FormCustoms, Title: L{"Expediente de comercio exterior", "Customs file", "Dossiê de comércio exterior"},
		Intro: L{"Arma el expediente y revisa que los documentos cuadren entre sí. La fracción es una sugerencia: la confirma el agente aduanal.", "Build the file and check that the documents agree. The tariff code is a suggestion: the customs agent confirms it.", "Monte o dossiê e confira se os documentos batem. A classificação é sugestão: o despachante confirma."},
		Fields: []FieldDef{
			sel("operation", true, "Operación", "Operation", "Operação", "import", "export"),
			sel("incoterm", true, "Incoterm", "Incoterm", "Incoterm", "EXW", "FCA", "FAS", "FOB", "CFR", "CIF", "CPT", "CIP", "DAP", "DPU", "DDP"),
			fd("currency", TText, true, "Moneda", "Currency", "Moeda"),
			fd("invoice_total", TNumber, true, "Total de la factura", "Invoice total", "Total da fatura"),
			fd("invoice_lines_total", TNumber, false, "Suma de las partidas", "Sum of the lines", "Soma dos itens"),
			fd("invoice_qty", TNumber, true, "Cantidad en la factura", "Quantity on the invoice", "Quantidade na fatura"),
			fd("packing_qty", TNumber, true, "Cantidad en la lista de empaque", "Quantity on the packing list", "Quantidade na lista de embalagem"),
			fd("bl_qty", TNumber, false, "Cantidad en la guía o conocimiento", "Quantity on the bill of lading", "Quantidade no conhecimento"),
			fd("invoice_kg", TNumber, false, "Peso en la factura (kg)", "Invoice weight (kg)", "Peso na fatura (kg)"),
			fd("packing_kg", TNumber, true, "Peso en la lista de empaque (kg)", "Packing list weight (kg)", "Peso na lista de embalagem (kg)"),
			fd("bl_kg", TNumber, true, "Peso en la guía o conocimiento (kg)", "Bill of lading weight (kg)", "Peso no conhecimento (kg)"),
			fd("origin_country", TText, true, "País de origen", "Country of origin", "País de origem"),
			fd("cert_country", TText, false, "País en el certificado de origen", "Country on the origin certificate", "País no certificado de origem"),
			fd("hs_code", TText, false, "Fracción arancelaria sugerida", "Suggested tariff code", "Classificação sugerida"),
			fd("description", TLong, true, "Descripción de la mercancía", "Goods description", "Descrição da mercadoria"),
			fd("doc_factura", TYesNo, true, "Factura comercial", "Commercial invoice", "Fatura comercial"),
			fd("doc_empaque", TYesNo, true, "Lista de empaque", "Packing list", "Lista de embalagem"),
			fd("doc_guia", TYesNo, true, "Guía o conocimiento de embarque", "Bill of lading", "Conhecimento de embarque"),
			fd("doc_origen", TYesNo, false, "Certificado de origen", "Certificate of origin", "Certificado de origem"),
			fd("doc_instrucciones", TYesNo, true, "Carta de instrucciones al agente aduanal", "Instruction letter to the customs agent", "Carta de instruções ao despachante"),
			fd("doc_cove", TYesNo, false, "COVE", "COVE", "COVE"),
		},
		Notice: "verification_only",
	},
}

// Forms returns the guided forms.
func Forms() []FormDef { return append([]FormDef(nil), forms...) }

// FormByID finds one.
func FormByID(id string) (FormDef, bool) {
	for _, f := range forms {
		if f.ID == id {
			return f, true
		}
	}
	return FormDef{}, false
}

// Finding is one result of a check. The screen words it from Code; Detail carries the values.
type Finding struct {
	Field  string `json:"field,omitempty"`
	Level  string `json:"level"` // error | warn | info
	Code   string `json:"code"`
	Detail string `json:"detail,omitempty"`
}

var (
	rfcRe      = regexp.MustCompile(`^[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}$`)
	cpRe       = regexp.MustCompile(`^\d{5}$`)
	claveSATRe = regexp.MustCompile(`^\d{8}$`)
	unitRe     = regexp.MustCompile(`^[A-Z0-9]{2,3}$`)
	plateRe    = regexp.MustCompile(`^[A-Z0-9-]{5,8}$`)
	hsRe       = regexp.MustCompile(`^\d{8}(\d{2})?$`)
	ccyRe      = regexp.MustCompile(`^[A-Z]{3}$`)
)

func fnd(level, code, field, detail string) Finding {
	return Finding{Level: level, Code: code, Field: field, Detail: detail}
}

func req(def FormDef, v map[string]string) []Finding {
	var out []Finding
	for _, f := range def.Fields {
		val := strings.TrimSpace(v[f.Key])
		if f.Required && val == "" {
			out = append(out, fnd("error", "missing", f.Key, ""))
			continue
		}
		if val == "" {
			continue
		}
		switch f.Type {
		case TNumber:
			if _, ok := Num(val); !ok {
				out = append(out, fnd("error", "not_number", f.Key, val))
			}
		case TDate:
			if parseDate(val) == nil {
				out = append(out, fnd("error", "bad_date", f.Key, val))
			}
		case TSelect:
			ok := false
			for _, o := range f.Options {
				ok = ok || strings.EqualFold(o, val)
			}
			if !ok {
				out = append(out, fnd("error", "bad_option", f.Key, val))
			}
		}
	}
	return out
}

func n(v map[string]string, k string) (float64, bool) { return Num(v[k]) }

// Verify checks a run of a form. It reads what the person wrote and says what is missing, wrong or does not add up. It is
// deterministic and writes nothing.
func Verify(formID string, v map[string]string, rows [][]string, now time.Time) ([]Finding, error) {
	def, ok := FormByID(formID)
	if !ok {
		return nil, invalid("Ese formulario no existe.")
	}
	out := req(def, v)
	switch formID {
	case FormSOP:
		out = append(out, verifySOP(v)...)
	case FormCount:
		out = append(out, verifyCount(v, rows)...)
	case FormCarta:
		out = append(out, verifyCarta(v, rows, now)...)
	case FormCustoms:
		out = append(out, verifyCustoms(v)...)
	}
	if def.Notice != "" {
		out = append(out, fnd("info", def.Notice, "", ""))
	}
	return out, nil
}

func verifySOP(v map[string]string) []Finding {
	var out []Finding
	d, ok1 := n(v, "demand")
	s, ok2 := n(v, "supply")
	c, ok3 := n(v, "capacity")
	st, ok4 := n(v, "stock_start")
	if ok2 && ok3 && s > c {
		out = append(out, fnd("error", "supply_over_capacity", "supply", fmt.Sprintf("%.0f > %.0f", s, c)))
	}
	if ok1 && ok2 && ok4 {
		end := st + s - d
		if end < 0 {
			out = append(out, fnd("error", "stockout", "stock_start", fmt.Sprintf("%.0f", end)))
		}
		if tgt, ok := n(v, "stock_target"); ok && end < tgt {
			out = append(out, fnd("warn", "below_target", "stock_target", fmt.Sprintf("%.0f < %.0f", end, tgt)))
		}
		if d > 0 {
			out = append(out, fnd("info", "coverage_days", "stock_start", fmt.Sprintf("%.0f", math.Round(end/(d/30)))))
		}
	}
	if adj, ok := n(v, "sales_adjustment"); ok && adj != 0 && strings.TrimSpace(v["adjustment_owner"]) == "" {
		out = append(out, fnd("warn", "adjustment_without_owner", "adjustment_owner", ""))
	}
	return out
}

func verifyCount(v map[string]string, rows [][]string) []Finding {
	var out []Finding
	if len(rows) == 0 {
		return append(out, fnd("error", "no_lines", "", ""))
	}
	tol := 2.0
	if t, ok := n(v, "tolerance_pct"); ok && t >= 0 && t <= 100 {
		tol = t
	}
	rec, err := Reconcile([]string{"sku", "sistema", "contado"}, rows, ReconcileOptions{TolerancePct: tol})
	if err != nil {
		return append(out, fnd("error", "bad_lines", "", ""))
	}
	for _, l := range rec.Lines {
		if l.Outside {
			out = append(out, fnd("warn", "difference", l.Item, fmt.Sprintf("%.0f / %.0f", l.System, l.Counted)))
		}
	}
	if len(rec.Skipped) > 0 {
		out = append(out, fnd("error", "unreadable_lines", "", strings.Join(rec.Skipped, ",")))
	}
	for _, an := range rec.Anomalies {
		out = append(out, fnd("warn", "anomaly", "", an))
	}
	out = append(out, fnd("info", "accuracy", "", fmt.Sprintf("%.0f", rec.Accuracy*100)))
	return out
}

func verifyCarta(v map[string]string, rows [][]string, now time.Time) []Finding {
	var out []Finding
	for _, k := range []string{"emisor_rfc", "receptor_rfc", "operador_rfc"} {
		val := strings.ToUpper(strings.TrimSpace(v[k]))
		if val == "" {
			continue
		}
		switch {
		case !rfcRe.MatchString(val):
			out = append(out, fnd("error", "bad_rfc", k, val))
		case val == "XAXX010101000" || val == "XEXX010101000":
			out = append(out, fnd("warn", "generic_rfc", k, val))
		}
	}
	for _, k := range []string{"origen_cp", "destino_cp"} {
		if val := strings.TrimSpace(v[k]); val != "" && !cpRe.MatchString(val) {
			out = append(out, fnd("error", "bad_cp", k, val))
		}
	}
	if d := parseDate(v["fecha_salida"]); d != nil && d.Before(day(now).AddDate(0, 0, -1)) {
		out = append(out, fnd("warn", "departure_past", "fecha_salida", v["fecha_salida"]))
	}
	if km, ok := n(v, "distancia_km"); ok && km <= 0 {
		out = append(out, fnd("error", "bad_distance", "distancia_km", ""))
	}
	if y, ok := n(v, "anio_modelo"); ok && (y < 1970 || y > float64(now.Year()+1)) {
		out = append(out, fnd("error", "bad_year", "anio_modelo", v["anio_modelo"]))
	}
	if p := strings.ToUpper(strings.TrimSpace(v["placa"])); p != "" && !plateRe.MatchString(p) {
		out = append(out, fnd("warn", "bad_plate", "placa", p))
	}
	if len(rows) == 0 {
		return append(out, fnd("error", "no_goods", "", ""))
	}
	sum := 0.0
	haz := false
	for i, r := range rows {
		cell := func(c int) string {
			if c < len(r) {
				return strings.TrimSpace(r[c])
			}
			return ""
		}
		line := fmt.Sprintf("%d", i+1)
		if !claveSATRe.MatchString(cell(0)) {
			out = append(out, fnd("error", "bad_sat_key", line, cell(0)))
		}
		if cell(1) == "" {
			out = append(out, fnd("error", "missing_description", line, ""))
		}
		if q, ok := Num(cell(2)); !ok || q <= 0 {
			out = append(out, fnd("error", "bad_quantity", line, cell(2)))
		}
		if !unitRe.MatchString(strings.ToUpper(cell(3))) {
			out = append(out, fnd("error", "bad_unit_key", line, cell(3)))
		}
		if w, ok := Num(cell(4)); !ok || w <= 0 {
			out = append(out, fnd("error", "bad_weight", line, cell(4)))
		} else {
			sum += w
		}
		if strings.EqualFold(cell(5), "si") || strings.EqualFold(cell(5), "sí") {
			haz = true
			if cell(6) == "" {
				out = append(out, fnd("error", "hazmat_without_key", line, ""))
			}
		}
	}
	if haz {
		out = append(out, fnd("warn", "hazmat_confirm", "", ""))
	}
	if total, ok := n(v, "peso_bruto_total"); ok {
		if total <= 0 || math.Abs(total-sum) > math.Max(0.5, total*0.01) {
			out = append(out, fnd("error", "weight_mismatch", "peso_bruto_total", fmt.Sprintf("%.1f vs %.1f", total, sum)))
		}
	}
	if cnt, ok := n(v, "num_mercancias"); ok && int(cnt) != len(rows) {
		out = append(out, fnd("error", "goods_count", "num_mercancias", fmt.Sprintf("%d vs %d", int(cnt), len(rows))))
	}
	return out
}

func verifyCustoms(v map[string]string) []Finding {
	var out []Finding
	for _, k := range []string{"doc_factura", "doc_empaque", "doc_guia", "doc_instrucciones"} {
		if val := strings.ToLower(strings.TrimSpace(v[k])); val == "no" || val == "false" {
			out = append(out, fnd("error", "doc_missing", k, ""))
		}
	}
	for _, k := range []string{"doc_origen", "doc_cove"} {
		if val := strings.ToLower(strings.TrimSpace(v[k])); val == "no" || val == "false" {
			out = append(out, fnd("warn", "doc_missing", k, ""))
		}
	}
	if c := strings.ToUpper(strings.TrimSpace(v["currency"])); c != "" && !ccyRe.MatchString(c) {
		out = append(out, fnd("error", "bad_currency", "currency", c))
	}
	if t, ok1 := n(v, "invoice_total"); ok1 {
		if l, ok2 := n(v, "invoice_lines_total"); ok2 && math.Abs(t-l) > math.Max(0.01, t*0.001) {
			out = append(out, fnd("error", "invoice_total_mismatch", "invoice_total", fmt.Sprintf("%.2f vs %.2f", t, l)))
		}
	}
	qa, ok1 := n(v, "invoice_qty")
	qb, ok2 := n(v, "packing_qty")
	if ok1 && ok2 && qa != qb {
		out = append(out, fnd("error", "qty_mismatch", "packing_qty", fmt.Sprintf("%.0f vs %.0f", qa, qb)))
	}
	if qc, ok := n(v, "bl_qty"); ok && ok1 && qc != qa {
		out = append(out, fnd("error", "qty_mismatch", "bl_qty", fmt.Sprintf("%.0f vs %.0f", qa, qc)))
	}
	pk, okp := n(v, "packing_kg")
	if bl, ok := n(v, "bl_kg"); ok && okp && math.Abs(pk-bl) > math.Max(1, pk*0.02) {
		out = append(out, fnd("error", "weight_mismatch", "bl_kg", fmt.Sprintf("%.1f vs %.1f", pk, bl)))
	}
	if iv, ok := n(v, "invoice_kg"); ok && okp && math.Abs(pk-iv) > math.Max(1, pk*0.02) {
		out = append(out, fnd("warn", "weight_mismatch", "invoice_kg", fmt.Sprintf("%.1f vs %.1f", pk, iv)))
	}
	if o, c := key(v["origin_country"]), key(v["cert_country"]); o != "" && c != "" && o != c {
		out = append(out, fnd("error", "origin_mismatch", "cert_country", v["origin_country"]+" vs "+v["cert_country"]))
	}
	if hs := strings.ReplaceAll(strings.ReplaceAll(strings.TrimSpace(v["hs_code"]), ".", ""), " ", ""); hs != "" {
		if !hsRe.MatchString(hs) {
			out = append(out, fnd("error", "bad_hs", "hs_code", hs))
		} else {
			out = append(out, fnd("warn", "hs_confirm", "hs_code", hs))
		}
	}
	return out
}

// ---- runs ----

// FormRun is one filled form.
type FormRun struct {
	ID        string            `json:"id"`
	Form      string            `json:"form"`
	Dept      string            `json:"dept"`
	By        string            `json:"by"`
	Values    map[string]string `json:"values"`
	Rows      [][]string        `json:"rows,omitempty"`
	Findings  []Finding         `json:"findings"`
	Status    string            `json:"status"` // draft | checked | closed
	CreatedAt time.Time         `json:"created_at"`
	UpdatedAt time.Time         `json:"updated_at"`
}

// FormInput is what a person fills.
type FormInput struct {
	ID     string            `json:"id"` // an existing run to update
	Form   string            `json:"form"`
	Dept   string            `json:"dept"`
	Values map[string]string `json:"values"`
	Rows   [][]string        `json:"rows"`
	Close  bool              `json:"close"` // the person says it is done; refused while an error finding stands
}

// SaveForm stores a run and verifies it. Only the person who filled it (and the leaders of the department) read it.
func (s *Service) SaveForm(ctx context.Context, org string, a Actor, in FormInput) (FormRun, error) {
	if !a.member(in.Dept) {
		return FormRun{}, forbidden("Solo llenas formularios del departamento donde trabajas.")
	}
	if _, ok := FormByID(in.Form); !ok {
		return FormRun{}, invalid("Ese formulario no existe.")
	}
	if len(in.Rows) > MaxCapRows {
		return FormRun{}, invalid("Hay demasiadas líneas.")
	}
	vals := map[string]string{}
	for k, v := range in.Values {
		if len(vals) < 60 {
			vals[clean(k, 40)] = clean(v, 2000)
		}
	}
	rows := make([][]string, 0, len(in.Rows))
	for _, r := range in.Rows {
		nr := make([]string, 0, len(r))
		for i, c := range r {
			if i < MaxCapCols {
				nr = append(nr, clean(c, 200))
			}
		}
		rows = append(rows, nr)
	}
	run := FormRun{ID: in.ID, Form: in.Form, Dept: in.Dept, By: a.ID, CreatedAt: s.now()}
	if run.ID != "" {
		old, ok, _ := load[FormRun](ctx, s, org, KindFormRun, run.ID)
		if !ok || old.By != a.ID || old.Dept != in.Dept {
			return FormRun{}, notFound()
		}
		if old.Status == "closed" {
			return FormRun{}, invalid("Esta revisión ya se cerró.")
		}
		run.CreatedAt = old.CreatedAt
	} else {
		run.ID = newID("frm")
	}
	fs, err := Verify(in.Form, vals, rows, s.now())
	if err != nil {
		return FormRun{}, err
	}
	run.Values, run.Rows, run.Findings, run.UpdatedAt, run.Status = vals, rows, fs, s.now(), "checked"
	if in.Close {
		for _, f := range fs {
			if f.Level == "error" {
				return FormRun{}, invalid("Todavía hay errores por corregir; revisa la lista antes de cerrar.")
			}
		}
		run.Status = "closed"
	}
	if err := s.put(ctx, org, KindFormRun, run.ID, run.Dept, run.By, a.ID, run); err != nil {
		return FormRun{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.form_saved", "form_run", run.ID, map[string]any{"form": run.Form, "status": run.Status, "findings": len(fs)})
	return run, nil
}

// FormRuns lists the runs the person may read.
func (s *Service) FormRuns(ctx context.Context, org string, a Actor, dept, form string) ([]FormRun, error) {
	all, err := loadAll[FormRun](ctx, s, org, KindFormRun)
	if err != nil {
		return nil, err
	}
	out := []FormRun{}
	for i := len(all) - 1; i >= 0; i-- {
		r := all[i]
		if (dept == "" || r.Dept == dept) && (form == "" || r.Form == form) && (r.By == a.ID || a.manages(r.Dept)) {
			out = append(out, r)
		}
	}
	return out, nil
}
