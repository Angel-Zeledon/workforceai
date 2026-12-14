package api_test

import (
	"aiworkforce/backend/internal/evidence"
	"archive/zip"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/json"
	"io"
	"mime/multipart"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/events"
)

func p2pMultipart(t *testing.T, files map[string][][2]string, fields map[string]string) ([]byte, string) {
	t.Helper()
	var buf bytes.Buffer
	w := multipart.NewWriter(&buf)
	for field, fs := range files {
		for _, f := range fs {
			part, err := w.CreateFormFile(field, f[0])
			if err != nil {
				t.Fatal(err)
			}
			_, _ = part.Write([]byte(f[1]))
		}
	}
	for k, v := range fields {
		_ = w.WriteField(k, v)
	}
	_ = w.Close()
	return buf.Bytes(), w.FormDataContentType()
}

const goodAuthoritySheet = "Tipo;Departamento;Desde;Hasta;Moneda;Aprobador\nCompra;;0;10000;MXN;Líder del departamento\nCompra;;10000.01;;MXN;Dirección\n"

// The authority matrix: the sheet is previewed with what is wrong, saved only when it has no errors, and «¿quién
// aprobaría esto?» answers from it. Only finance (or business) loads it.
func TestAuthorityMatrixImportPreviewAndWho(t *testing.T) {
	var sod *application.SoD
	e := newEnv(t, opts{auth: true, v2: true, deps: func(d *api.Deps) {
		rec := &application.Recorder{OrgID: d.Cfg.OrgID, Store: d.Store, Pub: events.LocalBus{Hub: d.Hub}, Log: d.Log}
		cs := d.Profiles.Tones
		sod = &application.SoD{Store: cs, Rec: rec, OrgID: d.Cfg.OrgID}
		sod.Policy = &application.PolicyService{Store: cs, Cfg: d.Cfg}
		d.SoD = sod
	}})
	owner := e.register("owner-auth@example.com", "OwnerAuth")
	fin := e.member(owner, "fin-auth@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(fin)+"/functions", owner.AccessToken, map[string]any{"functions": []string{"finance"}}, 200)
	employee := e.member(owner, "emp-auth@example.com", auth.RoleMember)

	post := func(path, token, sheet string) (int, map[string]any) {
		body, ct := p2pMultipart(t, map[string][][2]string{"file": {{"matriz.csv", sheet}}}, nil)
		resp, raw := e.do("POST", api1+path, token, body, map[string]string{"Content-Type": ct})
		var out map[string]any
		_ = json.Unmarshal(raw, &out)
		return resp.StatusCode, out
	}
	if c, _ := post("/finance/authority/preview", employee, goodAuthoritySheet); c != 403 {
		t.Fatalf("an employee does not load the matrix: %d", c)
	}
	// a sheet with a gap: the preview says so and the import refuses with the same list
	bad := "Tipo;Desde;Hasta;Aprobador\nCompra;0;100;Jefe\nCompra;500;900;Dirección\n"
	c, v := post("/finance/authority/preview", fin, bad)
	if c != 200 || v["can_import"] != false || v["errors"].(float64) < 1 {
		t.Fatalf("preview of a sheet with a gap: %d %v", c, v)
	}
	if c, _ = post("/finance/authority/import", fin, bad); c != 422 {
		t.Fatalf("import refuses a sheet with errors: %d", c)
	}
	if sod.Authority(application.WithOrg(t.Context(), owner.OrgID)) != nil {
		t.Fatal("nothing was saved")
	}
	// a sound sheet
	if c, v = post("/finance/authority/import", fin, goodAuthoritySheet); c != 200 || v["can_import"] != true {
		t.Fatalf("import: %d %v", c, v)
	}
	if m := sod.Authority(application.WithOrg(t.Context(), owner.OrgID)); m == nil || len(m.Rows) != 2 || m.ImportedBy == "" {
		t.Fatalf("%+v", m)
	}
	audited := false
	for _, a := range e.store.Audit() {
		audited = audited || a.Action == "authority.imported"
	}
	if !audited {
		t.Fatal("the import is audited")
	}
	// who would approve
	var who map[string]any
	raw := e.do2("GET", api1+"/finance/authority/who?type=compra&amount=250000&currency=MXN", fin)
	_ = json.Unmarshal(raw, &who)
	steps, _ := who["steps"].([]any)
	if len(steps) != 1 || who["fallback"] != false {
		t.Fatalf("%s", raw)
	}
	e.json("GET", api1+"/finance/authority/who?type=viaje&amount=5", fin, nil, 400)
	e.json("GET", api1+"/finance/authority/who?type=compra&amount=abc", fin, nil, 400)
}

func TestThreeWayEndpointAcceptsCFDIAndCSV(t *testing.T) {
	var sod *application.SoD
	e := newEnv(t, opts{auth: true, v2: true, deps: func(d *api.Deps) {
		cs := d.Profiles.Tones
		sod = &application.SoD{Store: cs, OrgID: d.Cfg.OrgID}
		d.SoD = sod
	}})
	owner := e.register("owner-3w@example.com", "Owner3W")
	fin := e.member(owner, "fin-3w@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(fin)+"/functions", owner.AccessToken, map[string]any{"functions": []string{"finance"}}, 200)

	po := "Pedido;Proveedor;Clave;Cantidad;Precio unitario;Tasa IVA;Moneda\nPO-5;Acme SA;A-1;100;10;16%;MXN\nPO-5;Acme SA;B-2;10;200;16%;MXN\n"
	rc := "Clave;Cantidad recibida\nA-1;100\nB-2;10\n"
	cfdi := `<?xml version="1.0"?><cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" Version="4.0" Fecha="2026-12-01T10:00:00" Moneda="MXN" Total="3480"><cfdi:Emisor Rfc="ACM010101AB1" Nombre="Acme SA"/><cfdi:Conceptos>` +
		`<cfdi:Concepto NoIdentificacion="A-1" Cantidad="100" Descripcion="Papel" ValorUnitario="10" Importe="1000"><cfdi:Impuestos><cfdi:Traslados><cfdi:Traslado Impuesto="002" TipoFactor="Tasa" TasaOCuota="0.160000" Importe="160.00"/></cfdi:Traslados></cfdi:Impuestos></cfdi:Concepto>` +
		`<cfdi:Concepto NoIdentificacion="B-2" Cantidad="10" Descripcion="Tinta" ValorUnitario="200" Importe="2000"><cfdi:Impuestos><cfdi:Traslados><cfdi:Traslado Impuesto="002" TipoFactor="Tasa" TasaOCuota="0.160000" Importe="320.00"/></cfdi:Traslados></cfdi:Impuestos></cfdi:Concepto>` +
		`</cfdi:Conceptos><cfdi:Complemento><tfd:TimbreFiscalDigital UUID="aaaa-1111"/></cfdi:Complemento></cfdi:Comprobante>`
	body, ct := p2pMultipart(t, map[string][][2]string{
		"po": {{"pedido.csv", po}}, "receipt": {{"recepcion.csv", rc}}, "invoice": {{"factura.xml", cfdi}},
	}, map[string]string{"register": "true"})
	resp, raw := e.do("POST", api1+"/finance/threeway", fin, body, map[string]string{"Content-Type": ct})
	var out struct {
		Result struct {
			Status string `json:"status"`
		} `json:"result"`
		Registered bool `json:"registered"`
	}
	_ = json.Unmarshal(raw, &out)
	if resp.StatusCode != 200 || out.Result.Status != "matched" || !out.Registered {
		t.Fatalf("%d %s", resp.StatusCode, raw)
	}
	// the same CFDI again is a repeat: blocked, and it names who decides
	resp, raw = e.do("POST", api1+"/finance/threeway", fin, body, map[string]string{"Content-Type": ct})
	_ = json.Unmarshal(raw, &out)
	if resp.StatusCode != 200 || out.Result.Status != "blocked" {
		t.Fatalf("a repeated invoice: %d %s", resp.StatusCode, raw)
	}
	// a file that is not a document is a sentence, not a stack trace
	bad, ct2 := p2pMultipart(t, map[string][][2]string{"po": {{"p.csv", "a,b\n1,2\n"}}, "invoice": {{"f.xml", "<html/>"}}}, nil)
	resp, raw = e.do("POST", api1+"/finance/threeway", fin, bad, map[string]string{"Content-Type": ct2})
	if resp.StatusCode != 400 || bytes.Contains(raw, []byte("panic")) || bytes.Contains(raw, []byte("goroutine")) {
		t.Fatalf("%d %s", resp.StatusCode, raw)
	}
	// tolerances: finance sets them
	e.json("PUT", api1+"/finance/tolerances", fin, map[string]any{"default": map[string]any{"price": map[string]any{"percent": 500}}}, 400)
	e.json("PUT", api1+"/finance/tolerances", fin, map[string]any{"default": map[string]any{"price": map[string]any{"percent": 1, "absolute": 10}}}, 200)
}

func TestAuditorPackAndExpenseReviewPermissions(t *testing.T) {
	e := newEnv(t, opts{auth: true, v2: true, deps: func(d *api.Deps) {
		rec := &application.Recorder{OrgID: d.Cfg.OrgID, Store: d.Store, Pub: events.LocalBus{Hub: d.Hub}, Log: d.Log}
		d.SoD = &application.SoD{Store: d.Profiles.Tones, Rec: rec, OrgID: d.Cfg.OrgID}
	}})
	owner := e.register("owner-pk@example.com", "OwnerPk")
	fin := e.member(owner, "fin-pk@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(fin)+"/functions", owner.AccessToken, map[string]any{"functions": []string{"finance"}}, 200)
	employee := e.member(owner, "emp-pk@example.com", auth.RoleMember)

	if c := e.status("GET", api1+"/finance/periods/2026-11/auditor-pack", employee, nil); c != 403 {
		t.Fatalf("employee: %d", c)
	}
	e.json("GET", api1+"/finance/periods/nada/auditor-pack", fin, nil, 400)
	resp, raw := e.do("GET", api1+"/finance/periods/"+time.Now().UTC().Format("2006-01")+"/auditor-pack", fin, nil, nil)
	if resp.StatusCode != 200 || resp.Header.Get("X-Pack-Manifest-Sha256") == "" {
		t.Fatalf("%d %s", resp.StatusCode, raw)
	}
	if _, bad, err := audit.VerifyPack(raw); err != nil || len(bad) != 0 {
		t.Fatalf("%v %v", err, bad)
	}
	issued := false
	for _, a := range e.store.Audit() {
		issued = issued || a.Action == audit.PackAction
	}
	if !issued {
		t.Fatal("the issue of the pack is in the chain")
	}

	sheet := "Empleado;Fecha;Categoría;Importe;Comprobante;CFDI\nAna;2026-12-05;Comida;900;t1;U1\n"
	body, ct := p2pMultipart(t, map[string][][2]string{"file": {{"gastos.csv", sheet}}}, map[string]string{"country": "MX"})
	if resp, _ := e.do("POST", api1+"/finance/expenses/review", employee, body, map[string]string{"Content-Type": ct}); resp.StatusCode != 403 {
		t.Fatalf("employee: %d", resp.StatusCode)
	}
	resp, raw = e.do("POST", api1+"/finance/expenses/review", fin, body, map[string]string{"Content-Type": ct})
	var out struct{ Blocking int }
	_ = json.Unmarshal(raw, &out)
	if resp.StatusCode != 200 || out.Blocking != 1 {
		t.Fatalf("%d %s", resp.StatusCode, raw)
	}
	flagged := false
	for _, a := range e.store.Audit() {
		flagged = flagged || a.Action == "expenses.violation"
	}
	if !flagged {
		t.Fatal("the violation goes to the chain for the independent auditor")
	}
}

type fakeReceiptOCR struct{ text string }

func (f fakeReceiptOCR) OCR(_ context.Context, in application.OCRRequest) (application.OCRResponse, error) {
	pages := []application.OCRPage{}
	for range in.Images {
		pages = append(pages, application.OCRPage{Page: 1, Lines: []application.OCRLine{{Text: f.text}}})
	}
	return application.OCRResponse{Pages: pages}, nil
}

// A photo of a receipt goes through the same policy as a sheet; what the OCR could not read is a doubt, not a guess.
// The pack is signed with the evidence key and an edited pack fails verification.
func TestExpensePhotosAndSignedPack(t *testing.T) {
	_, priv, _ := ed25519.GenerateKey(rand.Reader)
	e := newEnv(t, opts{auth: true, v2: true, deps: func(d *api.Deps) {
		rec := &application.Recorder{OrgID: d.Cfg.OrgID, Store: d.Store, Pub: events.LocalBus{Hub: d.Hub}, Log: d.Log}
		d.SoD = &application.SoD{Store: d.Profiles.Tones, Rec: rec, OrgID: d.Cfg.OrgID}
		d.ReceiptOCR = fakeReceiptOCR{text: "Restaurante La Esquina\nFecha 05/12/2026\nTotal 980.00 MXN"}
		d.Evidence = &evidence.Builder{Key: priv}
	}})
	owner := e.register("owner-ph@example.com", "OwnerPh")
	fin := e.member(owner, "fin-ph@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(fin)+"/functions", owner.AccessToken, map[string]any{"functions": []string{"finance"}}, 200)

	var buf bytes.Buffer
	mw := multipart.NewWriter(&buf)
	part, _ := mw.CreateFormFile("photos", "ticket.png")
	_, _ = part.Write(tinyPNG(t))
	_ = mw.WriteField("country", "MX")
	_ = mw.WriteField("person", "Ana")
	_ = mw.Close()
	resp, raw := e.do("POST", api1+"/finance/expenses/review", fin, buf.Bytes(), map[string]string{"Content-Type": mw.FormDataContentType()})
	var out struct {
		Result struct {
			Findings []struct{ Kind string }
		}
	}
	_ = json.Unmarshal(raw, &out)
	kinds := map[string]bool{}
	for _, f := range out.Result.Findings {
		kinds[f.Kind] = true
	}
	// 980 of food in one day is over 750, and the receipt has no CFDI
	if resp.StatusCode != 200 || !kinds["over_day"] || !kinds["no_fiscal"] {
		t.Fatalf("%d %s", resp.StatusCode, raw)
	}

	resp, pack := e.do("GET", api1+"/finance/periods/"+time.Now().UTC().Format("2006-01")+"/auditor-pack", fin, nil, nil)
	if resp.StatusCode != 200 || resp.Header.Get("X-Pack-Key-Fingerprint") == "" {
		t.Fatalf("%d signed with the evidence key", resp.StatusCode)
	}
	if _, bad, err := audit.VerifyPack(pack); err != nil || len(bad) != 0 {
		t.Fatalf("%v %v", err, bad)
	}
	zr, _ := zip.NewReader(bytes.NewReader(pack), int64(len(pack)))
	var edited bytes.Buffer
	zw := zip.NewWriter(&edited)
	for _, f := range zr.File {
		rc, _ := f.Open()
		b, _ := io.ReadAll(rc)
		if f.Name == "manifest.json" {
			b = bytes.Replace(b, []byte(`"chain_ok": true`), []byte(`"chain_ok": false`), 1)
			b = append(b, ' ')
		}
		w, _ := zw.Create(f.Name)
		_, _ = w.Write(b)
	}
	_ = zw.Close()
	if _, bad, _ := audit.VerifyPack(edited.Bytes()); len(bad) == 0 {
		t.Fatal("an edited manifest breaks the signature")
	}
}
