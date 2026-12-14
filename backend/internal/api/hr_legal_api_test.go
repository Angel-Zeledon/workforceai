package api_test

import (
	"bytes"
	"mime/multipart"
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/hrlegal"
)

func hrEnv(t *testing.T) *privateWork {
	t.Helper()
	return newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			d.HRLegal = &hrlegal.Service{Store: hrlegal.NewMem()}
		}
	})
}

func hrMultipart(t *testing.T, fields map[string]string, file, content string) ([]byte, string) {
	t.Helper()
	var b bytes.Buffer
	w := multipart.NewWriter(&b)
	for k, v := range fields {
		_ = w.WriteField(k, v)
	}
	fw, _ := w.CreateFormFile("file", file)
	_, _ = fw.Write([]byte(content))
	_ = w.Close()
	return b.Bytes(), w.FormDataContentType()
}

// Cases and payroll over HTTP: the department leader, TI and direction get nothing, and the organization export carries none of it.
func TestHRLegalConfidentialOverHTTP(t *testing.T) {
	p := hrEnv(t)
	e, owner := p.e, p.owner.AccessToken
	pay := e.member(p.owner, "pay-hl@example.com", auth.RoleMember)
	hrbp := e.member(p.owner, "hrbp-hl@example.com", auth.RoleMember)
	lawyer := e.member(p.owner, "law-hl@example.com", auth.RoleMember)
	lead := e.member(p.owner, "lead-hl@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(lead), owner, map[string]any{"role": "lead"}, 200)
	ti := e.member(p.owner, "ti-hl@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(ti)+"/functions", owner, map[string]any{"functions": []string{"platform"}}, 200)

	// settings: only direction / compliance
	set := map[string]any{"payroll_owners": []string{e.userID(pay)}, "case_openers": []string{e.userID(hrbp)}, "legal_contacts": []string{e.userID(lawyer)},
		"channels": []map[string]any{{"country": "*", "name": "Canal ético", "url": "https://etica.example.com"}}}
	e.json("PUT", api1+"/hr-legal/settings", lead, set, 403)
	e.json("PUT", api1+"/hr-legal/settings", ti, set, 403)
	e.json("PUT", api1+"/hr-legal/settings", owner, set, 200)
	if ch := e.json("GET", api1+"/hr-legal/report-channel?country=ES", lead, nil, 200); ch["configured"] != true {
		t.Fatalf("every member reads the channel: %v", ch)
	}

	// payroll: the owner of payroll only
	csv := "Empleado,Nombre,Salario bruto,Deducciones,Neto,CLABE\nE1,Ana,20000,3000,17000,002010077777777771\n"
	body, ct := hrMultipart(t, map[string]string{"period": "2026-12", "country": "ES"}, "nomina.csv", csv)
	for _, who := range []string{lead, ti, owner, lawyer} {
		resp, _ := e.do("POST", api1+"/hr-legal/payroll/reviews", who, body, map[string]string{"Content-Type": ct})
		if resp.StatusCode != 404 {
			t.Fatalf("a non payroll owner must get 404, got %d", resp.StatusCode)
		}
	}
	resp, raw := e.do("POST", api1+"/hr-legal/payroll/reviews", pay, body, map[string]string{"Content-Type": ct})
	if resp.StatusCode != 200 {
		t.Fatalf("payroll run: %d %s", resp.StatusCode, raw)
	}
	if resp.Header.Get("Cache-Control") != "private, no-store" {
		t.Fatal("payroll answers are never cached")
	}
	id := e.json("GET", api1+"/hr-legal/payroll/reviews", pay, nil, 200)["reviews"].([]any)[0].(map[string]any)["id"].(string)
	for _, who := range []string{lead, ti, owner, lawyer, hrbp} {
		e.json("GET", api1+"/hr-legal/payroll/reviews/"+id, who, nil, 404)
		e.json("GET", api1+"/hr-legal/payroll/reviews", who, nil, 404)
	}

	// cases: only the circle
	e.json("POST", api1+"/hr-legal/cases", lead, map[string]any{"type": "investigation", "title": "x", "reason": "motivo suficiente"}, 403)
	c := e.json("POST", api1+"/hr-legal/cases", hrbp, map[string]any{"type": "investigation", "title": "Caso Confidencial Uno", "reason": "Revisión interna de un incidente", "members": []string{e.userID(lawyer)}}, 200)
	cid := c["id"].(string)
	e.json("POST", api1+"/hr-legal/cases/"+cid+"/notes", hrbp, map[string]any{"text": "Testigo: Marta dijo algo muy sensible"}, 200)
	for _, who := range []string{lead, ti, owner, pay} {
		e.json("GET", api1+"/hr-legal/cases/"+cid, who, nil, 404)
		e.json("GET", api1+"/hr-legal/cases/"+cid+"/notes", who, nil, 404)
		e.json("GET", api1+"/hr-legal/cases/"+cid+"/export", who, nil, 404)
		e.json("GET", api1+"/hr-legal/cases/"+cid+"/access-log", who, nil, 404)
		if l := e.json("GET", api1+"/hr-legal/cases", who, nil, 200)["cases"].([]any); len(l) != 0 {
			t.Fatalf("a title leaked to a non member: %v", l)
		}
	}
	e.json("GET", api1+"/hr-legal/cases/"+cid+"/notes", lawyer, nil, 200)
	e.json("GET", api1+"/hr-legal/cases/"+cid+"/access-log", lawyer, nil, 403)
	if log := e.json("GET", api1+"/hr-legal/cases/"+cid+"/access-log", hrbp, nil, 200)["log"].([]any); len(log) < 3 {
		t.Fatalf("the owner sees who read: %v", log)
	}

	// the organization export carries neither payroll nor cases
	_, exp := e.do("GET", api1+"/org/export", owner, nil, nil)
	for _, secret := range []string{"Caso Confidencial Uno", "Marta dijo", "nomina.csv", "E1"} {
		if strings.Contains(string(exp), secret) {
			t.Fatalf("the export leaked %q", secret)
		}
	}
}
