package opsit

import (
	"context"
	"path"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/drive"
)

// Document validity (change 4 of the audit, ISO 9001 clause 7.5): a document that guides work has an owner and a review
// date. After that date it is EXPIRED: the agents of the company do not cite it (the Ventanilla leaves it out of what the
// agent receives, the passage search drops it) and say plainly that a document exists but is out of date and who owns it.
// A document with no record is not judged: validity is something a department opts its documents into.

// States of validity.
const (
	ValidityCurrent  = "current"
	ValidityExpiring = "expiring" // within 30 days
	ValidityExpired  = "expired"
	ValidityNone     = "none"
)

// ExpiringDays is the warning window.
const ExpiringDays = 30

// Validity is the record of one document.
type Validity struct {
	Key          string    `json:"key"` // the drive path in lower case without the leading slash, or "sop:<id>"
	Name         string    `json:"name"`
	Dept         string    `json:"dept"`
	OwnerID      string    `json:"owner_id"`
	ReviewBy     time.Time `json:"review_by"`
	Version      int       `json:"version,omitempty"`
	SupersededBy string    `json:"superseded_by,omitempty"` // the key of the document that replaces it: this one is out of force at once
	NotifiedAt   time.Time `json:"notified_at,omitempty"`
	UpdatedBy    string    `json:"updated_by"`
	UpdatedAt    time.Time `json:"updated_at"`
}

// DocState is what an agent-facing reader needs to know of a document.
type DocState struct {
	State        string
	Name         string
	OwnerName    string
	ReviewBy     time.Time
	SupersededBy string
}

// KeyOf is the canonical key of a drive path.
func KeyOf(p string) string {
	p = strings.ToLower(strings.TrimSpace(strings.ReplaceAll(p, "\\", "/")))
	if strings.HasPrefix(p, "sop:") {
		return p
	}
	return strings.TrimPrefix(path.Clean("/"+p), "/")
}

func (s *Service) stateOf(reviewBy *time.Time) string {
	if reviewBy == nil {
		return ValidityNone
	}
	return stateAt(*reviewBy, s.now())
}

func stateAt(review, now time.Time) string {
	today := day(now)
	switch {
	case day(review).Before(today):
		return ValidityExpired
	case !day(review).After(today.AddDate(0, 0, ExpiringDays)):
		return ValidityExpiring
	}
	return ValidityCurrent
}

// ValidityInput registers or renews the validity of a document.
type ValidityInput struct {
	Key          string `json:"key"`
	Name         string `json:"name"`
	Dept         string `json:"dept"`
	OwnerID      string `json:"owner_id"`
	ReviewBy     string `json:"review_by"`
	Version      int    `json:"version"`
	SupersededBy string `json:"superseded_by"`
}

// SetValidity registers a document's owner and review date. The leader of its department does it.
func (s *Service) SetValidity(ctx context.Context, org string, a Actor, in ValidityInput) (Validity, error) {
	if !a.manages(in.Dept) {
		return Validity{}, forbidden("La vigencia de un documento la fija el líder de su departamento.")
	}
	k := KeyOf(in.Key)
	if k == "" || k == "." {
		return Validity{}, invalid("Indica el documento.")
	}
	d := parseDate(in.ReviewBy)
	if d == nil {
		return Validity{}, invalid("Escribe la fecha de revisión (AAAA-MM-DD).")
	}
	if in.OwnerID == "" {
		return Validity{}, invalid("Elige quién responde por el documento.")
	}
	if pi, ok := s.person(ctx, org, in.OwnerID); !ok || !pi.Active {
		return Validity{}, invalid("Esa persona no está activa en la empresa.")
	}
	v := Validity{Key: k, Name: clean(in.Name, 160), Dept: in.Dept, OwnerID: in.OwnerID, ReviewBy: *d, Version: in.Version, UpdatedBy: a.ID, UpdatedAt: s.now()}
	if v.Name == "" {
		v.Name = path.Base(k)
	}
	if in.SupersededBy != "" {
		v.SupersededBy = KeyOf(in.SupersededBy)
	}
	if old, ok, _ := load[Validity](ctx, s, org, KindValidity, k); ok {
		if old.Dept != in.Dept {
			return Validity{}, forbidden("Ese documento pertenece a otro departamento.")
		}
		v.NotifiedAt = old.NotifiedAt
	}
	if err := s.put(ctx, org, KindValidity, k, v.Dept, v.OwnerID, a.ID, v); err != nil {
		return Validity{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.validity_set", "document", k, map[string]any{"dept": v.Dept})
	return v, nil
}

// Lookup says whether a document is in force. ok=false: nobody registered its validity (it is not judged).
func (s *Service) Lookup(ctx context.Context, org, docPath string) (DocState, bool) {
	k := KeyOf(docPath)
	v, ok, err := load[Validity](ctx, s, org, KindValidity, k)
	if err != nil || !ok {
		return DocState{}, false
	}
	st := DocState{State: stateAt(v.ReviewBy, s.now()), Name: v.Name, ReviewBy: v.ReviewBy, SupersededBy: v.SupersededBy}
	if v.SupersededBy != "" {
		st.State = ValidityExpired
	}
	if pi, ok := s.person(ctx, org, v.OwnerID); ok {
		st.OwnerName = pi.Name
	}
	return st, true
}

// Validities lists the department's documents with validity records, soonest to expire first.
func (s *Service) Validities(ctx context.Context, org string, a Actor, dept string) ([]ValidityRow, error) {
	all, err := loadAll[Validity](ctx, s, org, KindValidity)
	if err != nil {
		return nil, err
	}
	out := []ValidityRow{}
	for _, v := range all {
		if (dept != "" && v.Dept != dept) || !a.sees(v.Dept) {
			continue
		}
		st := stateAt(v.ReviewBy, s.now())
		if v.SupersededBy != "" {
			st = ValidityExpired
		}
		row := ValidityRow{Validity: v, State: st}
		if pi, ok := s.person(ctx, org, v.OwnerID); ok {
			row.OwnerName = pi.Name
		}
		out = append(out, row)
	}
	sortRows(out)
	return out, nil
}

// ValidityRow is a record with its state today.
type ValidityRow struct {
	Validity
	State     string `json:"state"`
	OwnerName string `json:"owner_name,omitempty"`
}

func sortRows(r []ValidityRow) {
	for i := 1; i < len(r); i++ {
		for j := i; j > 0 && r[j].ReviewBy.Before(r[j-1].ReviewBy); j-- {
			r[j], r[j-1] = r[j-1], r[j]
		}
	}
}

// SweepValidity tells the owners of the documents that expire soon or already expired (once a week each).
func (s *Service) SweepValidity(ctx context.Context, org string) (int, error) {
	all, err := loadAll[Validity](ctx, s, org, KindValidity)
	if err != nil {
		return 0, err
	}
	n := 0
	for _, v := range all {
		st := stateAt(v.ReviewBy, s.now())
		if st != ValidityExpiring && st != ValidityExpired || s.now().Sub(v.NotifiedAt) < 7*24*time.Hour {
			continue
		}
		v.NotifiedAt = s.now()
		if err := s.put(ctx, org, KindValidity, v.Key, v.Dept, v.OwnerID, "system", v); err != nil {
			return n, err
		}
		title := "Un documento vence pronto: " + v.Name
		if st == ValidityExpired {
			title = "Documento vencido: " + v.Name
		}
		s.notify(ctx, org, Notice{To: []string{v.OwnerID}, Title: title, Body: "Revísalo y renueva su fecha.", URL: "/departamento?tab=docs"})
		n++
	}
	return n, nil
}

// ---- the passage search of the agents ----

// ValiditySearcher wraps the passage search of the drive: passages of an expired document are dropped and the answer says
// so, in plain words, with the name of the document and who owns it. A document with no record passes through.
type ValiditySearcher struct {
	Inner drive.ChunkSearcher
	V     *Service
}

// SearchChunks implements drive.ChunkSearcher.
func (w ValiditySearcher) SearchChunks(ctx context.Context, q drive.ChunkQuery) (drive.ChunkResult, error) {
	res, err := w.Inner.SearchChunks(ctx, q)
	if err != nil || w.V == nil || len(res.Hits) == 0 {
		return res, err
	}
	org := application.OrgFrom(ctx, "")
	kept := res.Hits[:0:0]
	skipped := map[string]DocState{}
	for _, h := range res.Hits {
		if st, ok := w.V.Lookup(ctx, org, h.Path); ok && st.State == ValidityExpired {
			skipped[h.Name] = st
			continue
		}
		kept = append(kept, h)
	}
	res.Hits = kept
	if len(skipped) > 0 {
		var parts []string
		for name, st := range skipped {
			p := "«" + name + "» (out of date since " + st.ReviewBy.Format("2006-01-02")
			if st.OwnerName != "" {
				p += ", owner " + st.OwnerName
			}
			parts = append(parts, p+")")
		}
		note := "Not used because they are out of date: " + strings.Join(parts, "; ") + ". Say so to the person; do not cite them."
		if res.Note != "" {
			note = res.Note + " " + note
		}
		res.Note = note
	}
	return res, nil
}
