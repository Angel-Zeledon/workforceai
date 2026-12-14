package capkits

import (
	"encoding/json"
	"os"
	"regexp"
	"slices"
	"sort"
	"testing"
)

// Every text of the catalog (what it does, the data it touches, what each tool does, why a kit recommends a connection)
// is whole in each language: present, not copied from another language and with no words of another one mixed in.
var (
	enWords   = regexp.MustCompile(`(?i)\b(the|and|with|from|for|reads?|checks?|sends?|creates?|updates?|deletes?|company|invoices?|payments?|approved|person|signed)\b`)
	esptWords = regexp.MustCompile(`(?i)\b(el|la|los|las|del|con|para|por|una|un|y|e|empresa|facturas?|fatura|pagos?|lee|consulta|crea|cria|envía|envia)\b`)
	esOnly    = regexp.MustCompile(`(?i)(\b(los|las|del|con|una|y|lee|crea|envía|facturas|pagos|cuenta|proveedor)\b|ción\b|ciones\b)`)
	ptOnly    = regexp.MustCompile(`(?i)(ção\b|ções\b|\b(não|uma|com|são|pelo|pela|fatura|faturas|fornecedor|fornecedores)\b)`)
)

func checkText(t *testing.T, where string, texts map[string]string, allowSame bool) {
	t.Helper()
	for _, loc := range Locales {
		if texts[loc] == "" {
			t.Errorf("%s: no text in %s", where, loc)
		}
	}
	if texts["es"] == "" {
		return
	}
	if enWords.MatchString(texts["es"]) && !regexp.MustCompile(`(?i)\b(e-?mail|CRM)\b`).MatchString(texts["es"]) {
		t.Errorf("%s: the Spanish text has English words: %q", where, texts["es"])
	}
	if m := esptWords.FindString(texts["en"]); m != "" && !regexp.MustCompile(`(?i)^(e|a|y)$`).MatchString(m) {
		t.Errorf("%s: the English text has Spanish or Portuguese words (%q): %q", where, m, texts["en"])
	}
	if esOnly.MatchString(texts["pt"]) {
		t.Errorf("%s: the Portuguese text has Spanish words: %q", where, texts["pt"])
	}
	if ptOnly.MatchString(texts["es"]) {
		t.Errorf("%s: the Spanish text has Portuguese words: %q", where, texts["es"])
	}
	if !allowSame {
		if texts["en"] == texts["es"] || texts["pt"] == texts["es"] {
			t.Errorf("%s: a language is a copy of Spanish", where)
		}
	}
}

func TestCatalogTextsAreWholeInEveryLanguage(t *testing.T) {
	if err := LoadError(); err != nil {
		t.Fatal(err)
	}
	for _, e := range Catalog() {
		for _, field := range []string{"what", "data"} {
			m := map[string]string{}
			for _, loc := range Locales {
				if field == "what" {
					m[loc] = e.I18n[loc].What
				} else {
					m[loc] = e.I18n[loc].Data
				}
			}
			checkText(t, e.ID+"."+field, m, false)
		}
		for _, tl := range e.Tools {
			if len(tl.Desc) > 0 {
				checkText(t, e.ID+"/"+tl.Name, tl.Desc, true)
			}
		}
	}
	for _, k := range Kits() {
		for _, c := range k.Connections {
			checkText(t, k.Profession+" why "+c.Catalog, c.Why, true)
		}
	}
}

// The screen labels every tool by its id (frontend/src/lib/toolLabel.ts, tested against this list): the list of ids the
// screen knows must be exactly the tools of the catalog.
func TestFrontendToolIdsMatchTheCatalog(t *testing.T) {
	raw, err := os.ReadFile("../../../frontend/src/lib/catalogToolIds.json")
	if err != nil {
		t.Skip("the frontend is not in this tree")
	}
	var have []string
	if err := json.Unmarshal(raw, &have); err != nil {
		t.Fatal(err)
	}
	set := map[string]bool{}
	for _, e := range Catalog() {
		for _, tl := range e.Tools {
			set[tl.Name] = true
		}
	}
	var want []string
	for n := range set {
		want = append(want, n)
	}
	sort.Strings(want)
	if !slices.Equal(have, want) {
		t.Fatalf("frontend/src/lib/catalogToolIds.json is out of date with the catalog: add labels in toolLabel.ts and regenerate it.\nwant %v", want)
	}
}
