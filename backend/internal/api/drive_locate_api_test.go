package api_test

import (
	"encoding/json"
	"net/url"
	"strings"
	"testing"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/officedoc"
)

// A citation opens the file at its exact place (sheet and cell), and the place is answered only to somebody who may read
// the file: another company, or an anonymous caller, gets exactly what a file that does not exist gets.
func TestDriveLocateAnswersOnlyToWhoCanReadTheFile(t *testing.T) {
	e := newEnv(t, opts{auth: true, drive: true})
	owner := e.register("owner-loc@example.com", "OwnerLoc")
	viewer := e.member(owner, "viewer-loc@example.com", auth.RoleViewer)
	rival := e.register("rival-loc@example.com", "RivalLoc")

	d, err := officedoc.Parse(map[string]any{"sheets": []any{
		map[string]any{"name": "Ventas", "columns": []any{"Mes", "Importe"}, "rows": []any{[]any{"Octubre", 48500.0}, []any{"Noviembre", 51200.0}}},
	}})
	if err != nil {
		t.Fatal(err)
	}
	data, err := officedoc.Build("xlsx", d)
	if err != nil {
		t.Fatal(err)
	}
	r, b := e.do("PUT", api1+"/drive/upload?path="+url.QueryEscape("/Shared/ventas.xlsx"), owner.AccessToken, data, map[string]string{"Content-Type": "application/octet-stream"})
	if r.StatusCode != 201 {
		t.Fatalf("upload = %d %s", r.StatusCode, b)
	}
	var up struct {
		File drive.File `json:"file"`
	}
	if err := json.Unmarshal(b, &up); err != nil {
		t.Fatal(err)
	}
	loc := api1 + "/drive/files/" + up.File.ID + "/locate"

	got := mustJSON(t, e.json("GET", loc+"?sheet=Ventas&range=B2&quote=48500", viewer, nil, 200))
	for _, want := range []string{`"found":true`, `"sheet":"Ventas"`, `"range":"B2"`} {
		if !strings.Contains(got, want) {
			t.Errorf("locate misses %s in %s", want, got)
		}
	}
	// a cell that does not exist is an honest «not there», not an error and not somebody else's data
	if got := mustJSON(t, e.json("GET", loc+"?sheet=Ventas&range=Z99", viewer, nil, 200)); !strings.Contains(got, `"found":false`) || !strings.Contains(got, "no_such_cell") {
		t.Errorf("missing cell: %s", got)
	}
	if got := mustJSON(t, e.json("GET", loc+"?sheet=Nomina&range=A1", viewer, nil, 200)); !strings.Contains(got, `"found":false`) || strings.Contains(got, "48500") {
		t.Errorf("missing sheet: %s", got)
	}
	// a page of a workbook is not a thing
	if got := mustJSON(t, e.json("GET", loc+"?page=1", viewer, nil, 200)); !strings.Contains(got, `"found":false`) {
		t.Errorf("page of a workbook: %s", got)
	}
	// no place asked
	if r, _ := e.do("GET", loc, viewer, nil, nil); r.StatusCode != 400 {
		t.Errorf("no place = %d, want 400", r.StatusCode)
	}
	// another company, or nobody: nothing leaks (same answer as a file that does not exist)
	for name, token := range map[string]string{"rival": rival.AccessToken, "anonymous": ""} {
		r, b := e.do("GET", loc+"?sheet=Ventas&range=B2", token, nil, nil)
		want := 404
		if name == "anonymous" {
			want = 401
		}
		if r.StatusCode != want || strings.Contains(string(b), "48500") {
			t.Errorf("%s = %d %s, want %d without data", name, r.StatusCode, b, want)
		}
	}
	missing, _ := e.do("GET", api1+"/drive/files/nope/locate?sheet=Ventas&range=B2", rival.AccessToken, nil, nil)
	if missing.StatusCode != 404 {
		t.Errorf("unknown file = %d", missing.StatusCode)
	}
}
