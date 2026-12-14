package tenantdata_test

import (
	"net/http"
	"strings"
	"testing"
)

// TestPGPersonHTTP: the routes. A member downloads only her own data; compliance previews, downloads and erases; a
// plain member, another company's compliance and a stranger's id get nothing; every step is audited.
func TestPGPersonHTTP(t *testing.T) {
	e := setup(t)
	e.personEnv()
	a := e.register(t, "owner@acme-uno.test", "Acme Uno")
	b := e.register(t, "owner@acme-dos.test", "Acme Dos")
	elena := e.join(t, a, elenaEmail, elenaName, false)
	other := e.join(t, a, "otro@acme-uno.test", "Otro Miembro", false)
	marta := e.join(t, b, "marta@acme-dos.test", "Marta Dos", false)
	e.populate(t, a)
	e.populatePerson(t, a, elena)
	base := "/api/v1"

	// the person's own copy: hers, never somebody else's
	w := e.do(t, "GET", base+"/me/data-export", elena.sess.AccessToken, nil)
	if w.Code != http.StatusOK || w.Header().Get("Content-Type") != "application/zip" {
		t.Fatalf("own export: %d %s", w.Code, w.Body)
	}
	own := unzipAll(t, w.Body.Bytes())
	if !strings.Contains(own["account.json"], elenaEmail) || strings.Contains(strings.Join(values(own), ""), "otro@acme-uno.test") {
		t.Errorf("own export is not exactly hers: %v", keys(own))
	}
	if w := e.do(t, "GET", base+"/me/data-export", "", nil); w.Code != http.StatusUnauthorized {
		t.Errorf("anonymous own export: %d", w.Code)
	}

	// a plain member has no access to the compliance routes, even for herself
	for _, tc := range [][2]string{{"GET", "/compliance/people/" + elena.user + "/erasure"}, {"GET", "/compliance/people/" + elena.user + "/export"},
		{"POST", "/compliance/people/" + other.user + "/erasure"}, {"GET", "/compliance/erasures"}} {
		var body any
		if tc[0] == "POST" {
			body = map[string]string{"confirm": "Otro Miembro"}
		}
		if w := e.do(t, tc[0], base+tc[1], other.sess.AccessToken, body); w.Code != http.StatusForbidden {
			t.Errorf("member %s %s: %d, want 403", tc[0], tc[1], w.Code)
		}
	}
	// another company's owner (compliance there) cannot reach A's person; A's owner cannot reach B's
	if w := e.do(t, "GET", base+"/compliance/people/"+elena.user+"/erasure", b.sess.AccessToken, nil); w.Code != http.StatusNotFound {
		t.Errorf("B's compliance previewing A's person: %d %s", w.Code, w.Body)
	}
	if w := e.do(t, "GET", base+"/compliance/people/"+elena.user+"/export", b.sess.AccessToken, nil); w.Code != http.StatusNotFound || w.Header().Get("Content-Type") == "application/zip" {
		t.Errorf("B's compliance exporting A's person: %d", w.Code)
	}
	if w := e.do(t, "POST", base+"/compliance/people/"+elena.user+"/erasure", b.sess.AccessToken, map[string]string{"confirm": elenaName}); w.Code != http.StatusNotFound {
		t.Errorf("B's compliance erasing A's person: %d %s", w.Code, w.Body)
	}
	if w := e.do(t, "GET", base+"/compliance/people/"+marta.user+"/erasure", a.sess.AccessToken, nil); w.Code != http.StatusNotFound || strings.Contains(w.Body.String(), "Marta") {
		t.Errorf("A's compliance previewing B's person: %d %s", w.Code, w.Body)
	}
	if e.count(t, `SELECT count(*) FROM users WHERE id = $1`, elena.user) != 1 || e.count(t, `SELECT count(*) FROM users WHERE id = $1`, marta.user) != 1 {
		t.Fatal("a refused request deleted an account")
	}

	// preview, the checks, the erasure under a legal hold, then the real one
	w = e.do(t, "GET", base+"/compliance/people/"+elena.user+"/erasure", a.sess.AccessToken, nil)
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), elenaName) || strings.Contains(w.Body.String(), "password") {
		t.Fatalf("preview: %d %s", w.Code, w.Body)
	}
	if w := e.do(t, "POST", base+"/compliance/people/"+elena.user+"/erasure", a.sess.AccessToken, map[string]string{"confirm": "elena"}); w.Code != http.StatusBadRequest || !strings.Contains(w.Body.String(), "name_mismatch") {
		t.Errorf("wrong confirmation: %d %s", w.Code, w.Body)
	}
	if w := e.do(t, "POST", base+"/compliance/people/"+a.user+"/erasure", a.sess.AccessToken, map[string]string{"confirm": a.email}); w.Code != http.StatusForbidden || !strings.Contains(w.Body.String(), "erase_self") {
		t.Errorf("owner erasing herself: %d %s", w.Code, w.Body)
	}
	hold := e.openHold(t, a.org, "org", "")
	w = e.do(t, "POST", base+"/compliance/people/"+elena.user+"/erasure", a.sess.AccessToken, map[string]string{"confirm": elenaName})
	if w.Code != http.StatusConflict || !strings.Contains(w.Body.String(), "person_legal_hold") || !strings.Contains(w.Body.String(), "conservación legal") {
		t.Fatalf("erasure under a hold: %d %s", w.Code, w.Body)
	}
	if strings.Contains(w.Body.String(), "SQLSTATE") || strings.Contains(w.Body.String(), "ErrPerson") {
		t.Errorf("technical text on the screen: %s", w.Body)
	}
	if e.count(t, `SELECT count(*) FROM users WHERE id = $1`, elena.user) != 1 {
		t.Fatal("the account was deleted under a legal hold")
	}
	if w := e.do(t, "GET", base+"/compliance/people/"+elena.user+"/export", a.sess.AccessToken, nil); w.Code != http.StatusOK || w.Header().Get("Content-Type") != "application/zip" {
		t.Errorf("export under a hold: %d", w.Code)
	}
	e.closeHold(t, a.org, hold)
	w = e.do(t, "POST", base+"/compliance/people/"+elena.user+"/erasure", a.sess.AccessToken, map[string]string{"confirm": elenaName, "reason": "solicitud del titular"})
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), "erased-") || strings.Contains(w.Body.String(), elena.user) {
		t.Fatalf("erasure: %d %s", w.Code, w.Body)
	}
	if e.count(t, `SELECT count(*) FROM users WHERE id = $1`, elena.user) != 0 {
		t.Error("the account is still there")
	}
	// her token no longer works, the log tells who erased what (by pseudonym), and the list names nobody
	if w := e.do(t, "GET", base+"/me/data-export", elena.sess.AccessToken, nil); w.Code == http.StatusOK {
		t.Errorf("erased person's token still works: %d", w.Code)
	}
	if n := e.count(t, `SELECT count(*) FROM audit_logs WHERE org_id = $1 AND action IN ('person.erased','person.erasure_denied','person.exported','person.exported_own')`, a.org); n < 3 {
		t.Errorf("person actions audited: %d, want at least 3", n)
	}
	if n := e.count(t, `SELECT count(*) FROM audit_logs WHERE org_id = $1 AND action = 'person.erased' AND entity_id LIKE 'erased-%' AND actor = $2`, a.org, a.user); n != 1 {
		t.Errorf("the erasure is not audited with the pseudonym and the person who did it: %d", n)
	}
	w = e.do(t, "GET", base+"/compliance/erasures", a.sess.AccessToken, nil)
	if w.Code != http.StatusOK || strings.Contains(w.Body.String(), "Elena") || strings.Contains(w.Body.String(), elena.user) {
		t.Errorf("record of erasures: %d %s", w.Code, w.Body)
	}
	rep, err := verifyChain(e, a.org)
	must(t, err)
	if !rep.OK {
		t.Errorf("chain after the HTTP erasure: %+v", rep)
	}
}
