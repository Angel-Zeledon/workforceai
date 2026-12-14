package api_test

import (
	"context"
	"slices"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/roles"
)

// The trial account builds its sample company in the language it was asked for: the departments, the guest, the
// company, and the folders of each department (it used to be Spanish whatever the language of the screen).
func TestTrialIsBuiltInTheLanguageItWasAskedFor(t *testing.T) {
	spanishTeams := map[string]bool{"RR. HH.": true, "Ventas": true, "Contabilidad": true, "Compras": true, "Atención al cliente": true}
	spanishFolders := []string{"Base de conocimiento", "Clientes", "Proveedores", "Políticas", "Impuestos"}
	for _, loc := range []string{"en", "pt"} {
		t.Run(loc, func(t *testing.T) {
			e, dr := newDeptDriveEnv(t)
			acct, err := e.svc.CreateTrial(context.Background(), loc)
			if err != nil {
				t.Fatal(err)
			}
			s, err := e.svc.Login(context.Background(), auth.LoginInput{Email: acct.Email, Password: acct.Password}, auth.ClientMeta{})
			if err != nil {
				t.Fatal(err)
			}
			company, guest := auth.TrialNames(loc)
			if company == "Empresa de prueba" || guest == "Invitado" {
				t.Fatalf("the sample company and the guest are Spanish: %q %q", company, guest)
			}
			if s.User.Name != guest {
				t.Errorf("the guest is %q, want %q", s.User.Name, guest)
			}
			e.roles(s.AccessToken) // the first request builds the departments

			var deps struct {
				Items []struct {
					Name string `json:"name"`
				} `json:"items"`
			}
			if c := e.call("GET", "/api/v1/org/departments", s.AccessToken, nil, &deps); c != 200 {
				t.Fatalf("departments = %d", c)
			}
			got := []string{}
			for _, d := range deps.Items {
				got = append(got, d.Name)
				if spanishTeams[d.Name] && !(loc == "pt" && d.Name == "Compras") { // "Compras" is also Portuguese
					t.Errorf("%s: the department %q is in Spanish", loc, d.Name)
				}
			}
			for _, key := range []string{"hr", "sales", "accounting", "legal", "procurement", "support"} {
				p, _ := roles.ProfessionOf(key)
				if want := p.TeamName(loc); !slices.Contains(got, want) {
					t.Errorf("%s: no department %q among %v", loc, want, got)
				}
			}

			var ol officesList
			if c := e.call("GET", "/api/v1/offices", s.AccessToken, nil, &ol); c != 200 {
				t.Fatalf("offices = %d", c)
			}
			checked := 0
			for _, o := range ol.Offices {
				if o.FolderPath == "" {
					continue
				}
				for _, f := range folderNames(t, dr, s.OrgID, o.FolderPath) {
					if slices.Contains(spanishFolders, f) && loc == "en" {
						t.Errorf("en: the folder %q of %s is in Spanish", f, o.Name)
					}
					checked++
				}
				l, err := dr.List(application.WithOrg(context.Background(), s.OrgID), o.FolderPath)
				if err != nil {
					t.Fatal(err)
				}
				for _, f := range l.Files {
					if f.Name == "Cadena de aprobación.md" || f.Name == "Tareas sugeridas.md" {
						t.Errorf("%s: the file %q of %s is in Spanish", loc, f.Name, o.Name)
					}
				}
			}
			if checked == 0 {
				t.Fatal("no folder was checked: the sample company has no folders")
			}
		})
	}
}
