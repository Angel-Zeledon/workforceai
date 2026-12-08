package academy

import (
	"bytes"
	"embed"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

//go:embed exams units.json formacion.json
var embedded embed.FS

// MinBank is the smallest bank the real certifications accept (the exam draws 30 of them).
const MinBank = 60

// Question is one question of a bank. By convention Options[0] is the right one: the server shuffles when it draws.
type Question struct {
	ID      string   `json:"id"`
	Module  string   `json:"module"`
	Q       string   `json:"q"`
	Options []string `json:"options"`
	Why     string   `json:"why"`
}

// Bank is the question bank of one certification (exams/<cert>.json).
type Bank struct {
	Cert      string     `json:"cert"`
	Questions []Question `json:"questions"`
}

// ParseBank reads and validates one bank: the certification matches, ids are unique, every question has at least 3
// distinct non-empty options and a known module (modules == nil skips that check).
func ParseBank(cert string, data []byte, modules map[string]bool) (Bank, error) {
	var b Bank
	dec := json.NewDecoder(bytes.NewReader(data))
	if err := dec.Decode(&b); err != nil {
		return Bank{}, fmt.Errorf("%s: %w", cert, err)
	}
	if _, ok := CertByID(cert); !ok {
		return Bank{}, fmt.Errorf("%s: unknown certification", cert)
	}
	if b.Cert != cert {
		return Bank{}, fmt.Errorf("%s: the bank says cert %q", cert, b.Cert)
	}
	seen := map[string]bool{}
	for i, q := range b.Questions {
		where := fmt.Sprintf("%s question %d (%s)", cert, i+1, q.ID)
		switch {
		case strings.TrimSpace(q.ID) == "":
			return Bank{}, fmt.Errorf("%s: no id", where)
		case seen[q.ID]:
			return Bank{}, fmt.Errorf("%s: duplicated id", where)
		case strings.TrimSpace(q.Q) == "":
			return Bank{}, fmt.Errorf("%s: empty question", where)
		case len(q.Options) < 3:
			return Bank{}, fmt.Errorf("%s: needs at least 3 options, has %d", where, len(q.Options))
		case modules != nil && !modules[q.Module]:
			return Bank{}, fmt.Errorf("%s: unknown module %q", where, q.Module)
		}
		opts := map[string]bool{}
		for _, o := range q.Options {
			o = strings.TrimSpace(o)
			if o == "" || opts[o] {
				return Bank{}, fmt.Errorf("%s: an option is empty or repeated", where)
			}
			opts[o] = true
		}
		seen[q.ID] = true
	}
	return b, nil
}

// checkCoverage: at least min questions and every known module covered.
func checkCoverage(b Bank, modules map[string]bool, min int) error {
	if len(b.Questions) < min {
		return fmt.Errorf("%s: %d questions, at least %d needed", b.Cert, len(b.Questions), min)
	}
	have := map[string]bool{}
	for _, q := range b.Questions {
		have[q.Module] = true
	}
	var missing []string
	for m := range modules {
		if !have[m] {
			missing = append(missing, m)
		}
	}
	sort.Strings(missing)
	if len(missing) > 0 {
		return fmt.Errorf("%s: no question for module(s) %s", b.Cert, strings.Join(missing, ", "))
	}
	return nil
}

// Catalog is what the exams and the progress are validated against: the units that exist and the question banks.
type Catalog struct {
	units   map[string]bool
	order   []string
	modules map[string]map[string]bool // cert -> module ids
	banks   map[string]Bank
	// Problems lists the banks that were left out and why (an installation without a bank still serves the rest).
	Problems []error
}

// NewCatalog builds a catalogue from the unit ids ("<cert>/<module>/<unit>") and the banks; banks smaller than
// min or not covering every module of their route are dropped and reported in Problems.
func NewCatalog(units []string, banks map[string]Bank, min int) *Catalog {
	c := &Catalog{units: map[string]bool{}, modules: map[string]map[string]bool{}, banks: map[string]Bank{}}
	for _, u := range units {
		parts := strings.Split(u, "/")
		if len(parts) != 3 || c.units[u] {
			c.Problems = append(c.Problems, fmt.Errorf("unit id %q is malformed or repeated", u))
			continue
		}
		c.units[u] = true
		c.order = append(c.order, u)
		if c.modules[parts[0]] == nil {
			c.modules[parts[0]] = map[string]bool{}
		}
		c.modules[parts[0]][parts[1]] = true
	}
	for id, b := range banks {
		if err := checkCoverage(b, c.modules[id], max(min, ExamQuestions)); err != nil {
			c.Problems = append(c.Problems, err)
			continue
		}
		c.banks[id] = b
	}
	return c
}

// HasUnit reports whether a unit id exists.
func (c *Catalog) HasUnit(id string) bool { return c.units[id] }

// Units returns the unit ids in order.
func (c *Catalog) Units() []string { return append([]string(nil), c.order...) }

// Bank returns the usable bank of a certification.
func (c *Catalog) Bank(cert string) (Bank, bool) { b, ok := c.banks[cert]; return b, ok }

// Embedded loads the units and the banks shipped in the binary. An invalid bank is left out of the catalogue and
// reported in Problems (the certification then shows as not available instead of failing the server).
func Embedded() *Catalog {
	var units []string
	if raw, err := embedded.ReadFile("units.json"); err == nil {
		_ = json.Unmarshal(raw, &units)
	}
	return loadCatalog(embedded, "exams", units, MinBank, true)
}

// LoadDir builds a catalogue from a directory of banks (<cert>.json), for tests and tooling.
func LoadDir(dir string, units []string, min int) *Catalog {
	return loadCatalog(os.DirFS(dir), ".", units, min, false)
}

// loadCatalog reads the banks; with skipRetired the banks of retired certifications are not loaded (production: the
// employee exam bank stays in the history of the repository, so its certificates remain verifiable, but nobody sits it).
func loadCatalog(fsys fs.FS, dir string, units []string, min int, skipRetired bool) *Catalog {
	c0 := NewCatalog(units, nil, min) // modules only
	banks := map[string]Bank{}
	var problems []error
	for _, ct := range Certs {
		if skipRetired && ct.Retired {
			continue
		}
		raw, err := fs.ReadFile(fsys, filepath.ToSlash(filepath.Join(dir, ct.ID+".json")))
		if errors.Is(err, fs.ErrNotExist) {
			continue
		}
		if err != nil {
			problems = append(problems, err)
			continue
		}
		b, err := ParseBank(ct.ID, raw, c0.modules[ct.ID])
		if err != nil {
			problems = append(problems, err)
			continue
		}
		banks[ct.ID] = b
	}
	c := NewCatalog(units, banks, min)
	c.Problems = append(problems, c.Problems...)
	return c
}

// UnitsFromContent reads the practice content of the frontend (<dir>/*.json, one file per route) and returns every
// unit id "<route>/<module>/<unit>" in the order of the content. It is what units.json is generated from.
func UnitsFromContent(dir string) ([]string, error) {
	files, err := filepath.Glob(filepath.Join(dir, "*.json"))
	if err != nil {
		return nil, err
	}
	type route struct {
		ID      string `json:"id"`
		Modulos []struct {
			ID       string `json:"id"`
			Unidades []struct {
				ID string `json:"id"`
			} `json:"unidades"`
		} `json:"modulos"`
	}
	order := map[string]int{}
	for i, c := range Certs {
		order[c.ID] = i
	}
	type routeUnits struct {
		id    string
		units []string
	}
	var routes []routeUnits
	for _, f := range files {
		raw, err := os.ReadFile(f)
		if err != nil {
			return nil, err
		}
		var r route
		if err := json.Unmarshal(raw, &r); err != nil {
			return nil, fmt.Errorf("%s: %w", f, err)
		}
		if _, ok := order[r.ID]; !ok {
			return nil, fmt.Errorf("%s: unknown route id %q", f, r.ID)
		}
		ru := routeUnits{id: r.ID}
		for _, m := range r.Modulos {
			for _, u := range m.Unidades {
				ru.units = append(ru.units, r.ID+"/"+m.ID+"/"+u.ID)
			}
		}
		routes = append(routes, ru)
	}
	sort.Slice(routes, func(i, j int) bool { return order[routes[i].id] < order[routes[j].id] })
	out := []string{}
	for _, r := range routes {
		out = append(out, r.units...)
	}
	return out, nil
}

// MarshalUnits is the exact content of units.json for a list of ids.
func MarshalUnits(units []string) []byte {
	if units == nil {
		units = []string{}
	}
	b, _ := json.MarshalIndent(units, "", "  ")
	return append(b, '\n')
}

func readFile(path string) ([]byte, error) { return os.ReadFile(path) }
