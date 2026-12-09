package academy

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// The employee route is a short training (about 15 to 20 minutes) with a completion record, not an exam: the record
// says who finished which version of the module and when (the record a company keeps for compliance, e.g. AI literacy
// under art. 4 of the EU AI Act). When the module changes materially its version goes up and people review only what
// changed. The leader and direction routes keep their exam certification.

// TrainingModule is the current version of the training: the route id (it prefixes the unit ids), the version and
// the minutes it takes. It is generated from frontend/src/content/capacitacion/empleado.json into formacion.json.
type TrainingModule struct {
	Module  string `json:"module"`
	Version int    `json:"version"`
	Title   string `json:"title"`
	Minutes int    `json:"minutes"`
}

// ParseTraining reads and validates a formacion.json.
func ParseTraining(data []byte) (TrainingModule, error) {
	var t TrainingModule
	if err := json.Unmarshal(data, &t); err != nil {
		return TrainingModule{}, err
	}
	if _, ok := CertByID(t.Module); !ok {
		return TrainingModule{}, fmt.Errorf("training: unknown route %q", t.Module)
	}
	if t.Version < 1 {
		return TrainingModule{}, errors.New("training: the version must be 1 or more")
	}
	return t, nil
}

// EmbeddedTraining is the module shipped in the binary (version 1 of the employee route when the file is missing).
func EmbeddedTraining() TrainingModule {
	if raw, err := embedded.ReadFile("formacion.json"); err == nil {
		if t, err := ParseTraining(raw); err == nil {
			return t
		}
	}
	return TrainingModule{Module: "empleado", Version: 1}
}

// MarshalTraining is the exact content of formacion.json.
func MarshalTraining(t TrainingModule) []byte {
	b, _ := json.MarshalIndent(t, "", "  ")
	return append(b, '\n')
}

// TrainingFromContent reads the route file (<dir>/empleado.json) and returns its module: the version and the minutes
// (the sum of its units). It is what formacion.json is generated from.
func TrainingFromContent(dir string) (TrainingModule, error) {
	raw, err := readFile(dir + "/empleado.json")
	if err != nil {
		return TrainingModule{}, err
	}
	var r struct {
		ID      string `json:"id"`
		Titulo  string `json:"titulo"`
		Version int    `json:"version"`
		Modulos []struct {
			Unidades []struct {
				Minutos int `json:"minutos"`
			} `json:"unidades"`
		} `json:"modulos"`
	}
	if err := json.Unmarshal(raw, &r); err != nil {
		return TrainingModule{}, err
	}
	t := TrainingModule{Module: r.ID, Version: r.Version, Title: r.Titulo}
	for _, m := range r.Modulos {
		for _, u := range m.Unidades {
			t.Minutes += u.Minutos
		}
	}
	if t.Version == 0 {
		t.Version = 1
	}
	b, _ := json.Marshal(t)
	return ParseTraining(b)
}

// TrainingRecord is the constancia de formación: person, module, version and date. FromVersion is 0 for a full
// completion, or the version the person had completed before when this record is the review of what changed.
type TrainingRecord struct {
	UserID      string    `json:"user_id"`
	Module      string    `json:"module"`
	Version     int       `json:"version"`
	FromVersion int       `json:"from_version,omitempty"`
	CompletedAt time.Time `json:"completed_at"`
}

// Training statuses.
const (
	TrainingNone      = "none"      // never completed
	TrainingCompleted = "completed" // the current version is completed (or reviewed)
	TrainingReview    = "review"    // an older version was completed: only the changes are left to review
)

// TrainingState is the situation of one person with the module.
type TrainingState struct {
	Module  string `json:"module"`
	Version int    `json:"version"`
	Minutes int    `json:"minutes,omitempty"`
	Status  string `json:"status"`
	// CompletedAt is the date of the record of the current version (status completed).
	CompletedAt *time.Time `json:"completed_at,omitempty"`
	// ReviewFrom is the latest version the person completed (status review): the changes after it are the ones to read.
	ReviewFrom int `json:"review_from,omitempty"`
}

// stateFrom reduces the records of one person (any order) to their state against the current version.
func (m TrainingModule) stateFrom(recs []TrainingRecord) TrainingState {
	st := TrainingState{Module: m.Module, Version: m.Version, Minutes: m.Minutes, Status: TrainingNone}
	best := -1
	for i, r := range recs {
		if r.Module == m.Module && (best < 0 || r.Version > recs[best].Version) {
			best = i
		}
	}
	switch {
	case best < 0:
	case recs[best].Version >= m.Version:
		t := recs[best].CompletedAt
		st.Status, st.CompletedAt = TrainingCompleted, &t
	default:
		st.Status, st.ReviewFrom = TrainingReview, recs[best].Version
	}
	return st
}

// Training returns the current module.
func (s *Service) Training() TrainingModule { return s.cfg.Training }

func (s *Service) trainingState(ctx context.Context, org, user string) (TrainingState, error) {
	recs, err := s.cfg.Store.ListTrainingRecords(ctx, org, user)
	if err != nil {
		return TrainingState{}, err
	}
	return s.cfg.Training.stateFrom(recs), nil
}

// CompleteTraining records that the person finished the current version of the module. The first time every unit of
// the route must be marked as done (ErrTrainingIncomplete otherwise); when an older version was completed only the
// review of the changes is recorded, no unit is asked again. Calling it again once completed changes nothing.
// created is true when a record was written (the caller audits it).
func (s *Service) CompleteTraining(ctx context.Context, org, user string) (st TrainingState, rec TrainingRecord, created bool, err error) {
	if st, err = s.trainingState(ctx, org, user); err != nil {
		return st, rec, false, err
	}
	if st.Status == TrainingCompleted {
		return st, rec, false, nil
	}
	if st.Status == TrainingNone {
		done, err := s.cfg.Store.ListProgress(ctx, org, user)
		if err != nil {
			return st, rec, false, err
		}
		have := map[string]bool{}
		for _, u := range done {
			have[u] = true
		}
		for _, u := range s.cat.Units() {
			if strings.HasPrefix(u, s.cfg.Training.Module+"/") && !have[u] {
				return st, rec, false, ErrTrainingIncomplete
			}
		}
	}
	rec = TrainingRecord{UserID: user, Module: s.cfg.Training.Module, Version: s.cfg.Training.Version, FromVersion: st.ReviewFrom, CompletedAt: s.now()}
	werr := s.cfg.Store.AddTrainingRecord(ctx, org, rec)
	if werr != nil && !errors.Is(werr, domain.ErrConflict) {
		return st, rec, false, werr
	}
	st, err = s.trainingState(ctx, org, user)
	return st, rec, werr == nil, err // on a conflict (two taps at once) the first record stands
}

// TeamTraining is the training of one person of Mi equipo.
type TeamTraining struct {
	Status      string     `json:"status"`
	Version     int        `json:"version"`                // the latest version the person completed or reviewed (0 = none)
	CompletedAt *time.Time `json:"completed_at,omitempty"` // when that record was made
}

func teamTraining(m TrainingModule, recs []TrainingRecord) TeamTraining {
	st := m.stateFrom(recs)
	t := TeamTraining{Status: st.Status}
	for _, r := range recs {
		if r.Module == m.Module && r.Version > t.Version {
			c := r.CompletedAt
			t.Version, t.CompletedAt = r.Version, &c
		}
	}
	return t
}

// TrainingCSV is the compliance record for HR: one row per person and department (a person of two departments
// appears in both; one with none appears under "General"), sorted by department and name. UTF-8 with a BOM, Spanish
// headers; cells a spreadsheet could take for a formula are prefixed with an apostrophe.
func TrainingCSV(rows []TeamRow, m TrainingModule) []byte {
	type line struct {
		office, name string
		cells        []string
	}
	var lines []line
	state := map[string]string{TrainingCompleted: "Formación completada", TrainingReview: "Falta revisar los cambios", TrainingNone: "Sin completar"}
	for _, r := range rows {
		offs := r.Offices
		if len(offs) == 0 {
			offs = []string{"General"}
		}
		ver, date := "", ""
		if r.Training.Version > 0 {
			ver = fmt.Sprint(r.Training.Version)
		}
		if r.Training.CompletedAt != nil {
			date = r.Training.CompletedAt.UTC().Format("2006-01-02")
		}
		old := ""
		for _, c := range r.Certs {
			if c.Cert == m.Module {
				old = c.Code + " (" + c.IssuedAt.UTC().Format("2006-01-02") + ")"
			}
		}
		for _, o := range offs {
			lines = append(lines, line{o, r.Name, []string{safeCell(o), safeCell(r.Name), safeCell(r.Email), m.Module, fmt.Sprint(m.Version),
				state[r.Training.Status], ver, date, safeCell(old)}})
		}
	}
	sort.SliceStable(lines, func(i, j int) bool {
		if a, b := strings.ToLower(lines[i].office), strings.ToLower(lines[j].office); a != b {
			return a < b
		}
		return strings.ToLower(lines[i].name) < strings.ToLower(lines[j].name)
	})
	out := make([][]string, 0, len(lines)+1)
	out = append(out, []string{"Departamento", "Nombre", "Correo", "Módulo", "Versión vigente", "Estado", "Versión completada", "Fecha de la constancia", "Certificado anterior de usuario"})
	for _, l := range lines {
		out = append(out, l.cells)
	}
	return writeCSV(out)
}

// UpToDate is true when the person completed (or reviewed) the current version of the employee training.
func (r TeamRow) UpToDate() bool { return r.Training.Status == TrainingCompleted }

// HasLeaderCert is true when the person holds a certificate of a route that still ends in an exam (leaders and
// direction); the old employee certificate no longer counts, the employee route is now a training.
func (r TeamRow) HasLeaderCert(m TrainingModule) bool {
	for _, c := range r.Certs {
		if c.Cert != m.Module {
			return true
		}
	}
	return false
}
