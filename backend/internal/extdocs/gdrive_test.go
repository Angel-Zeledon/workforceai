package extdocs

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"sync"
	"testing"
)

// fakeGoogle answers like Drive v3 and Cloud Identity, and checks the service account's signed request (RFC 7523).
type fakeGoogle struct {
	t      *testing.T
	srv    *httptest.Server
	pub    *rsa.PublicKey
	saJSON string

	mu       sync.Mutex
	files    map[string]string          // id -> file JSON
	visible  map[string]map[string]bool // user -> file id -> can open
	groups   map[string]string          // email -> memberships JSON
	changes  map[string]string          // page token -> changes.list body
	tokSubs  []string
	listCall int
	content  map[string]string
}

func newFakeGoogle(t *testing.T) *fakeGoogle {
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	der, _ := x509.MarshalPKCS8PrivateKey(key)
	pemKey := string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: der}))
	g := &fakeGoogle{t: t, pub: &key.PublicKey, files: map[string]string{}, visible: map[string]map[string]bool{}, groups: map[string]string{}, changes: map[string]string{}, content: map[string]string{}}
	g.srv = httptest.NewServer(http.HandlerFunc(g.serve))
	t.Cleanup(g.srv.Close)
	sa, _ := json.Marshal(map[string]string{"client_email": "svc@proj.iam.gserviceaccount.com", "private_key": pemKey, "token_uri": g.srv.URL + "/token"})
	g.saJSON = string(sa)
	return g
}

func (g *fakeGoogle) connector(cfg Config) *DriveAPI {
	d, err := NewDriveAPI(g.saJSON, cfg)
	if err != nil {
		g.t.Fatal(err)
	}
	d.DriveBase, d.IdentityBase, d.HTTP = g.srv.URL+"/drive/v3", g.srv.URL+"/v1", g.srv.Client()
	return d
}

func (g *fakeGoogle) verifyJWT(assertion string) (sub, scope string, ok bool) {
	parts := strings.Split(assertion, ".")
	if len(parts) != 3 {
		return "", "", false
	}
	sig, err := base64.RawURLEncoding.DecodeString(parts[2])
	if err != nil {
		return "", "", false
	}
	sum := sha256.Sum256([]byte(parts[0] + "." + parts[1]))
	if rsa.VerifyPKCS1v15(g.pub, crypto.SHA256, sum[:], sig) != nil {
		return "", "", false
	}
	raw, _ := base64.RawURLEncoding.DecodeString(parts[1])
	var c struct {
		Iss, Sub, Scope, Aud string
	}
	if json.Unmarshal(raw, &c) != nil || c.Iss != "svc@proj.iam.gserviceaccount.com" || c.Aud != g.srv.URL+"/token" {
		return "", "", false
	}
	return c.Sub, c.Scope, true
}

func fileJSON(id, name, mime, extra string) string {
	return `{"id":"` + id + `","name":"` + name + `","mimeType":"` + mime + `","webViewLink":"https://drive.google.com/file/d/` + id + `","modifiedTime":"2026-12-02T10:00:00Z","version":"3","parents":["P1"]` + extra + `}`
}

func (g *fakeGoogle) serve(w http.ResponseWriter, r *http.Request) {
	g.mu.Lock()
	defer g.mu.Unlock()
	reply := func(b string) { w.Header().Set("Content-Type", "application/json"); _, _ = w.Write([]byte(b)) }
	if r.URL.Path == "/token" {
		_ = r.ParseForm()
		sub, _, ok := g.verifyJWT(r.Form.Get("assertion"))
		if !ok || r.Form.Get("grant_type") != "urn:ietf:params:oauth:grant-type:jwt-bearer" {
			w.WriteHeader(http.StatusBadRequest)
			reply(`{"error":"invalid_grant","error_description":"secret provider text"}`)
			return
		}
		g.tokSubs = append(g.tokSubs, sub)
		reply(`{"access_token":"tok:` + sub + `","expires_in":3600}`)
		return
	}
	who := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer tok:")
	if who == "" || who == r.Header.Get("Authorization") {
		w.WriteHeader(http.StatusUnauthorized)
		return
	}
	switch {
	case r.URL.Path == "/drive/v3/changes/startPageToken":
		reply(`{"startPageToken":"S1"}`)
	case r.URL.Path == "/drive/v3/files":
		g.listCall++
		if r.URL.Query().Get("pageToken") == "" {
			reply(`{"nextPageToken":"N2","files":[` + g.files["doc1"] + `,` + g.files["fold"] + `]}`)
		} else {
			reply(`{"files":[` + g.files["sheet"] + `]}`)
		}
	case r.URL.Path == "/drive/v3/changes":
		b, ok := g.changes[r.URL.Query().Get("pageToken")]
		if !ok {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		reply(b)
	case strings.HasPrefix(r.URL.Path, "/drive/v3/files/") && strings.HasSuffix(r.URL.Path, "/export"):
		id := strings.TrimSuffix(strings.TrimPrefix(r.URL.Path, "/drive/v3/files/"), "/export")
		_, _ = w.Write([]byte(g.content[id]))
	case strings.HasPrefix(r.URL.Path, "/drive/v3/files/"):
		id := strings.TrimPrefix(r.URL.Path, "/drive/v3/files/")
		if v, ok := g.visible[who]; ok && who != "admin@empresa.com" { // acting as a person: only what they can open
			if !v[id] {
				w.WriteHeader(http.StatusNotFound)
				return
			}
			reply(`{"id":"` + id + `","trashed":false}`)
			return
		}
		if r.URL.Query().Get("alt") == "media" {
			_, _ = w.Write([]byte(g.content[id]))
			return
		}
		f, ok := g.files[id]
		if !ok {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		reply(f)
	case r.URL.Path == "/v1/groups/-/memberships:searchTransitiveGroups":
		q := r.URL.Query().Get("query")
		email := ""
		if i := strings.Index(q, "'"); i >= 0 {
			email, _, _ = strings.Cut(q[i+1:], "'")
		}
		reply(`{"memberships":` + g.groups[email] + `}`)
	default:
		g.t.Errorf("unexpected %s %s", r.Method, r.URL)
		w.WriteHeader(http.StatusNotFound)
	}
}

func gCfg() Config {
	return Config{SyncUser: "admin@empresa.com", Domain: "empresa.com", LabelIDs: []string{"LBL-X"}}
}

func TestNewDriveAPIRejectsABrokenKey(t *testing.T) {
	for _, in := range []string{``, `{}`, `{"client_email":"a@b","private_key":"not a pem"}`} {
		if _, err := NewDriveAPI(in, gCfg()); !errors.Is(err, ErrInvalid) {
			t.Errorf("%q: %v", in, err)
		}
	}
}

func TestDriveAPITokenIsASignedRequestActingAsTheUser(t *testing.T) {
	g := newFakeGoogle(t)
	d := g.connector(gCfg())
	if err := d.Check(context.Background()); err != nil {
		t.Fatalf("check: %v", err)
	}
	if !slices.Contains(g.tokSubs, "admin@empresa.com") {
		t.Fatalf("acted as the sync user: %v", g.tokSubs)
	}
	bad := g.connector(gCfg())
	bad.privateKey, _ = rsa.GenerateKey(rand.Reader, 2048) // signed with another key
	if err := bad.Check(context.Background()); !errors.Is(err, ErrAuth) {
		t.Fatalf("a forged request is refused and plain: %v", err)
	}
}

func TestDriveAPIFirstRoundListsEverythingThenFollowsChanges(t *testing.T) {
	g := newFakeGoogle(t)
	g.files["doc1"] = fileJSON("doc1", "Politica.txt", "text/plain", `,"size":"40","permissions":[`+
		`{"type":"user","emailAddress":"Ana@empresa.com","role":"reader"},{"type":"group","emailAddress":"rrhh@empresa.com","role":"writer"},`+
		`{"type":"domain","domain":"empresa.com","role":"reader","allowFileDiscovery":false},{"type":"user","emailAddress":"old@empresa.com","role":"reader","deleted":true}]`)
	g.files["fold"] = fileJSON("fold", "Carpeta", "application/vnd.google-apps.folder", "")
	g.files["sheet"] = fileJSON("sheet", "Cifras", "application/vnd.google-apps.spreadsheet", `,"permissions":[{"type":"anyone","role":"reader"}],"labelInfo":{"labels":[{"id":"LBL-X"}]}`)
	g.changes["S1"] = `{"nextPageToken":"S2","changes":[{"fileId":"doc1","removed":false,"file":` + g.files["doc1"] + `}]}`
	g.changes["S2"] = `{"newStartPageToken":"S9","changes":[{"fileId":"sheet","removed":true},{"changeType":"drive","driveId":"D"}]}`
	d := g.connector(gCfg())
	ctx := context.Background()

	scopes, _ := d.Scopes(ctx)
	if !slices.Equal(scopes, []string{"all"}) {
		t.Fatal(scopes)
	}
	p1, err := d.Delta(ctx, "all", "")
	if err != nil || p1.Final != "" || p1.Next != "L|N2|S1" || len(p1.Items) != 2 {
		t.Fatalf("page 1 resumes where it stopped and remembers where changes start: %+v %v", p1, err)
	}
	doc := p1.Items[0]
	if !slices.Equal(doc.Readers, []string{"user:ana@empresa.com", "group:rrhh@empresa.com"}) {
		t.Fatalf("readers (a deleted permission and a link-only domain share are not readers): %v", doc.Readers)
	}
	if !p1.Items[1].Folder {
		t.Fatal("folders are marked")
	}
	p2, err := d.Delta(ctx, "all", p1.Next)
	if err != nil || p2.Final != "C|S1" || len(p2.Items) != 1 {
		t.Fatalf("page 2 ends the full round: %+v %v", p2, err)
	}
	if sh := p2.Items[0]; !slices.Contains(sh.Readers, KeyAnyone) || !slices.Equal(sh.Labels, []string{"lbl-x"}) {
		t.Fatalf("anyone link and a Drive label: %+v", sh)
	}
	c1, err := d.Delta(ctx, "all", p2.Final)
	if err != nil || c1.Next != "C|S2" || len(c1.Items) != 1 || c1.Items[0].ID != "doc1" {
		t.Fatalf("changes page: %+v %v", c1, err)
	}
	c2, err := d.Delta(ctx, "all", c1.Next)
	if err != nil || c2.Final != "C|S9" || len(c2.Items) != 1 || !c2.Items[0].Deleted || c2.Items[0].ID != "sheet" {
		t.Fatalf("a removed file is a deletion, a change of a shared drive itself is skipped: %+v %v", c2, err)
	}
}

func TestDriveAPIIdentityReadsGroupsLiveAndRefusesOtherDomains(t *testing.T) {
	g := newFakeGoogle(t)
	g.groups["ana@empresa.com"] = `[{"groupKey":{"id":"Finanzas@empresa.com"}},{"groupKey":{"id":"todos@empresa.com"}}]`
	d := g.connector(gCfg())
	id, err := d.Identity(context.Background(), "Ana@Empresa.com")
	if err != nil {
		t.Fatal(err)
	}
	for _, k := range []string{"user:ana@empresa.com", "group:finanzas@empresa.com", "group:todos@empresa.com", "domain:empresa.com", KeyAnyone} {
		if !slices.Contains(id.Keys, k) {
			t.Errorf("misses %s: %v", k, id.Keys)
		}
	}
	if _, err := d.Identity(context.Background(), "ana@otra.com"); !errors.Is(err, ErrGone) {
		t.Fatalf("a person of another domain is not one of ours: %v", err)
	}
}

func TestDriveAPICanReadAsksDriveAsThePerson(t *testing.T) {
	g := newFakeGoogle(t)
	g.visible["ana@empresa.com"] = map[string]bool{"doc1": true}
	d := g.connector(gCfg())
	ctx := context.Background()
	if ok, err := d.CanRead(ctx, "doc1", "ana@empresa.com", Identity{}); err != nil || !ok {
		t.Fatalf("Drive lets Ana open it: %v %v", ok, err)
	}
	if !slices.Contains(g.tokSubs, "ana@empresa.com") {
		t.Fatalf("the question was asked acting as Ana: %v", g.tokSubs)
	}
	if _, err := d.CanRead(ctx, "doc2", "ana@empresa.com", Identity{}); !errors.Is(err, ErrGone) {
		t.Fatalf("Drive answers not found for what Ana cannot open: %v", err)
	}
}

func TestDriveAPIContentExportsNativeDocuments(t *testing.T) {
	g := newFakeGoogle(t)
	g.content["sheet"] = "region,total\nnorte,10\n"
	g.content["doc1"] = "Texto de la politica de viajes.\n"
	d := g.connector(gCfg())
	txt, err := d.Content(context.Background(), Item{ID: "sheet", Name: "Cifras", Mime: "application/vnd.google-apps.spreadsheet"})
	if err != nil || !strings.Contains(txt, "norte") {
		t.Fatalf("sheet exported as csv: %q %v", txt, err)
	}
	txt, err = d.Content(context.Background(), Item{ID: "doc1", Name: "Politica.txt", Mime: "text/plain", Size: 30})
	if err != nil || !strings.Contains(txt, "viajes") {
		t.Fatalf("a plain file is downloaded: %q %v", txt, err)
	}
	if txt, _ := d.Content(context.Background(), Item{ID: "x", Name: "Mapa", Mime: "application/vnd.google-apps.drawing"}); txt != "" {
		t.Fatalf("other native formats have no text")
	}
}

// The whole chain on Google: the service asks Drive as the person before showing a result.
func TestServiceOnGoogleChecksAsThePersonBeforeShowing(t *testing.T) {
	g := newFakeGoogle(t)
	g.files["doc1"] = fileJSON("doc1", "Politica.txt", "text/plain", `,"size":"40","permissions":[{"type":"group","emailAddress":"rrhh@empresa.com","role":"reader"}]`)
	g.files["fold"] = fileJSON("fold", "Carpeta", "application/vnd.google-apps.folder", "")
	g.files["sheet"] = fileJSON("sheet", "Cifras", "application/vnd.google-apps.spreadsheet", `,"permissions":[{"type":"anyone","role":"reader"}]`)
	g.content["doc1"] = "La politica de viajes exige aprobacion previa.\n"
	g.content["sheet"] = "region,total\nnorte,10\n"
	g.groups["ana@empresa.com"] = `[{"groupKey":{"id":"rrhh@empresa.com"}}]`
	g.visible["ana@empresa.com"] = map[string]bool{"doc1": true, "sheet": true}
	st := NewMemStore()
	svc := New(ServiceConfig{Store: st, Seal: func(_ context.Context, _, _ string, p []byte) ([]byte, error) { return p, nil },
		Unseal:  func(_ context.Context, _, _ string, p []byte) ([]byte, error) { return p, nil },
		Factory: func(c Connection, s Secret) (Connector, error) { return g.connector(c.Config), nil },
		PersonEmail: func(_ context.Context, _, id string) (string, error) {
			return map[string]string{"ana": "ana@empresa.com"}[id], nil
		}})
	ctx := context.Background()
	if err := svc.Connect(ctx, "o", "admin", Google, gCfg(), Secret{ServiceAccountJSON: g.saJSON}); err != nil {
		t.Fatal(err)
	}
	svc.Wait()
	hits, _ := svc.Search(ctx, "o", SearchQuery{Person: "ana", Query: "politica viajes", Limit: 5})
	if len(hits) != 1 || hits[0].Name != "Politica.txt" {
		t.Fatalf("%+v", hits)
	}
	g.mu.Lock()
	g.visible["ana@empresa.com"] = map[string]bool{} // unshared at Google since the sync
	g.mu.Unlock()
	if hits, _ := svc.Search(ctx, "o", SearchQuery{Person: "ana", Query: "politica viajes", Limit: 5}); len(hits) != 0 {
		t.Fatalf("Drive itself says no, so it is not shown: %+v", hits)
	}
	// a Google-native sheet the label policy has not excluded is searchable by its text
	g.mu.Lock()
	g.visible["ana@empresa.com"] = map[string]bool{"sheet": true}
	g.mu.Unlock()
	if hits, _ := svc.Search(ctx, "o", SearchQuery{Person: "ana", Query: "norte", Limit: 5}); len(hits) != 1 || hits[0].Name != "Cifras" {
		t.Fatalf("%+v", hits)
	}
}
