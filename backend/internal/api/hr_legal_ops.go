package api

import (
	"encoding/json"
	"io"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/hrlegal"
)

// Compensation bands, NOM-035 aggregates, PLD notices and REPSE checks (WP-10 of the completeness audit), all inside
// /hr-legal (the service decides who may read: bands and NOM-035 only the people HR names; PLD and REPSE the legal
// contacts). The refusal to an outsider is the same «not found» as for any other private record.
func (s *server) mountHRLegalOps(r chi.Router) {
	r.Put("/settings/hr-confidential", s.hlHRConfidential)
	r.Get("/bands", s.hlBands)
	r.Post("/bands", s.hlBandSave)
	r.Post("/bands/import", s.hlBandImport)
	r.Post("/bands/check", s.hlBandCheck)

	r.Get("/nom035", s.hlNomList)
	r.Post("/nom035", s.hlNomSave)

	r.Get("/pld/settings", s.hlPLDSettings)
	r.Put("/pld/settings", s.hlPLDSettingsPut)
	r.Get("/pld/operations", s.hlPLDOps)
	r.Post("/pld/operations", s.hlPLDOpSave)
	r.Get("/pld/notices", s.hlPLDNotices)
	r.Post("/pld/notices", s.hlPLDNoticePrepare)
	r.Post("/pld/notices/{id}/ready", s.hlPLDNoticeReady)
	r.Post("/pld/notices/{id}/file", s.hlPLDNoticeFile)

	r.Get("/repse", s.hlRepseList)
	r.Post("/repse", s.hlRepseSave)
	r.Post("/repse/{id}/verify", s.hlRepseVerify)
}

func (s *server) hlOut(w http.ResponseWriter, status int, key string, v any, err error) {
	if err != nil {
		s.hlFail(w, err)
		return
	}
	if key == "" {
		writeJSON(w, status, v)
		return
	}
	writeJSON(w, status, map[string]any{key: v})
}

func (s *server) hlBands(w http.ResponseWriter, r *http.Request) {
	l, err := s.HRLegal.Bands(r.Context(), s.org(r), s.hlActor(r))
	s.hlOut(w, 200, "bands", list(l), err)
}

func (s *server) hlBandSave(w http.ResponseWriter, r *http.Request) {
	var in hrlegal.Band
	if !s.hlBody(w, r, &in) {
		return
	}
	b, err := s.HRLegal.SaveBand(r.Context(), s.org(r), s.hlActor(r), in)
	s.hlOut(w, 200, "", b, err)
}

func (s *server) hlBandImport(w http.ResponseWriter, r *http.Request) {
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 2<<20))
	if err != nil {
		s.fail(w, domain.Coded(domain.ErrInvalid, "band_columns"))
		return
	}
	n, rej, err := s.HRLegal.ImportBands(r.Context(), s.org(r), s.hlActor(r), data)
	s.hlOut(w, 200, "", map[string]any{"saved": n, "rejected": rej}, err)
}

func (s *server) hlBandCheck(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Position string  `json:"position"`
		Level    string  `json:"level"`
		Country  string  `json:"country"`
		Currency string  `json:"currency"`
		Period   string  `json:"period"`
		Gross    float64 `json:"gross"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	c, err := s.HRLegal.CheckSalary(r.Context(), s.org(r), s.hlActor(r), in.Position, in.Level, in.Country, in.Currency, in.Period, in.Gross)
	s.hlOut(w, 200, "", c, err)
}

func (s *server) hlNomList(w http.ResponseWriter, r *http.Request) {
	l, err := s.HRLegal.Nom035Results(r.Context(), s.org(r), s.hlActor(r))
	s.hlOut(w, 200, "results", list(l), err)
}

// hlNomSave reads the body as a loose map FIRST: anything that looks like an individual answer is refused before it is
// shaped into the typed input, so a person's answers never reach the service, the log or the database.
func (s *server) hlNomSave(w http.ResponseWriter, r *http.Request) {
	var raw map[string]any
	if !s.hlBody(w, r, &raw) {
		return
	}
	if hrlegal.RejectIndividual(raw) {
		s.fail(w, domain.Coded(domain.ErrInvalid, "nom035_individual_refused"))
		return
	}
	var in hrlegal.Nom035Input
	b, _ := json.Marshal(raw)
	if err := json.Unmarshal(b, &in); err != nil {
		s.fail(w, domain.Coded(domain.ErrInvalid, "nom035_levels"))
		return
	}
	v, err := s.HRLegal.SaveNom035(r.Context(), s.org(r), s.hlActor(r), in)
	s.hlOut(w, 200, "", v, err)
}

func (s *server) hlPLDSettings(w http.ResponseWriter, r *http.Request) {
	v, err := s.HRLegal.PLDSettings(r.Context(), s.org(r), s.hlActor(r))
	s.hlOut(w, 200, "", v, err)
}

func (s *server) hlPLDSettingsPut(w http.ResponseWriter, r *http.Request) {
	var in hrlegal.PLDSettings
	if !s.hlBody(w, r, &in) {
		return
	}
	v, err := s.HRLegal.PutPLDSettings(r.Context(), s.org(r), s.hlActor(r), in)
	s.hlOut(w, 200, "", v, err)
}

func (s *server) hlPLDOps(w http.ResponseWriter, r *http.Request) {
	l, err := s.HRLegal.PLDOps(r.Context(), s.org(r), s.hlActor(r), r.URL.Query().Get("month"))
	s.hlOut(w, 200, "operations", list(l), err)
}

func (s *server) hlPLDOpSave(w http.ResponseWriter, r *http.Request) {
	var in hrlegal.PLDOpInput
	if !s.hlBody(w, r, &in) {
		return
	}
	v, err := s.HRLegal.RecordPLDOp(r.Context(), s.org(r), s.hlActor(r), in)
	s.hlOut(w, http.StatusCreated, "", v, err)
}

func (s *server) hlPLDNotices(w http.ResponseWriter, r *http.Request) {
	l, err := s.HRLegal.PLDNotices(r.Context(), s.org(r), s.hlActor(r))
	s.hlOut(w, 200, "notices", list(l), err)
}

func (s *server) hlPLDNoticePrepare(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Country  string `json:"country"`
		Activity string `json:"activity"`
		Month    string `json:"month"`
		Due      string `json:"due"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	v, err := s.HRLegal.PrepareNotice(r.Context(), s.org(r), s.hlActor(r), in.Country, in.Activity, in.Month, in.Due)
	s.hlOut(w, http.StatusCreated, "", v, err)
}

func (s *server) hlPLDNoticeReady(w http.ResponseWriter, r *http.Request) {
	v, err := s.HRLegal.MarkNoticeReady(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"))
	s.hlOut(w, 200, "", v, err)
}

func (s *server) hlPLDNoticeFile(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Receipt string `json:"receipt"`
		FiledOn string `json:"filed_on"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	v, err := s.HRLegal.FileNotice(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"), in.Receipt, in.FiledOn)
	s.hlOut(w, 200, "", v, err)
}

func (s *server) hlRepseList(w http.ResponseWriter, r *http.Request) {
	l, err := s.HRLegal.RepseChecks(r.Context(), s.org(r), s.hlActor(r))
	s.hlOut(w, 200, "checks", list(l), err)
}

func (s *server) hlRepseSave(w http.ResponseWriter, r *http.Request) {
	var in hrlegal.RepseInput
	if !s.hlBody(w, r, &in) {
		return
	}
	v, err := s.HRLegal.SaveRepse(r.Context(), s.org(r), s.hlActor(r), in)
	s.hlOut(w, 200, "", v, err)
}

func (s *server) hlRepseVerify(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Evidence string `json:"evidence"`
		On       string `json:"on"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	v, err := s.HRLegal.VerifyRepse(r.Context(), s.org(r), s.hlActor(r), chi.URLParam(r, "id"), in.Evidence, in.On)
	s.hlOut(w, 200, "", v, err)
}

// hlHRConfidential sets who may read the salary bands and the NOM-035 aggregates. Direction or compliance only.
func (s *server) hlHRConfidential(w http.ResponseWriter, r *http.Request) {
	var in struct {
		People []string `json:"people"`
	}
	if !s.hlBody(w, r, &in) {
		return
	}
	st, err := s.HRLegal.SetHRConfidential(r.Context(), s.org(r), s.hlActor(r), in.People)
	s.hlOut(w, 200, "", map[string]any{"people": st.HRConfidential}, err)
}
