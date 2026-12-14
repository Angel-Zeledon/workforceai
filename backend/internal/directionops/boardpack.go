package directionops

import (
	"context"
	"fmt"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Board pack states (C7).
const (
	PackDraft    = "draft_for_secretary" // only the secretary reads it
	PackReleased = "released"            // the secretary released it to the named board members
	PackExpired  = "expired"             // a draft that was never released and whose retention ended: its content was erased
)

// DraftRetentionDays is how long an unreleased draft is kept: short by default, because a draft is not the record.
const DraftRetentionDays = 30

// FigureSource is where a figure of the pack comes from.
type FigureSource struct {
	File string `json:"file"`          // the file of the drive
	Ref  string `json:"ref,omitempty"` // page or cell
}

// Figure is one fact of the one-pager with its source. A figure with no source is marked as such and the release
// shows it to the secretary.
type Figure struct {
	Text      string        `json:"text"`
	Source    *FigureSource `json:"source,omitempty"`
	Traceable bool          `json:"traceable"`
}

// OnePager is the executive page: three facts, three risks, three decisions.
type OnePager struct {
	Facts     []Figure `json:"facts"`
	Risks     []Figure `json:"risks"`
	Decisions []Figure `json:"decisions"`
}

// Section is one chapter of the pack.
type Section struct {
	Title   string         `json:"title"`
	Body    string         `json:"body"`
	Sources []FigureSource `json:"sources,omitempty"`
}

// BoardPack is the material of a board meeting. It is sealed: it has no office rule, only the people named.
type BoardPack struct {
	ID          string    `json:"id"`
	Title       string    `json:"title"`
	MeetingDate string    `json:"meeting_date,omitempty"`
	Secretary   string    `json:"secretary"`
	Members     []string  `json:"members"` // the board members named; never anybody else
	Status      string    `json:"status"`
	Sections    []Section `json:"sections"`
	OnePager    *OnePager `json:"one_pager,omitempty"`
	Unsourced   int       `json:"unsourced"` // figures of the one-pager with no source: the secretary sees it before releasing
	// NoTranscript is always true: the product keeps no recording or transcript of a board meeting.
	NoTranscript bool       `json:"no_transcript"`
	ExpiresAt    *time.Time `json:"expires_at,omitempty"` // the end of the retention of an unreleased draft
	ReleasedBy   string     `json:"released_by,omitempty"`
	ReleasedAt   *time.Time `json:"released_at,omitempty"`
	Version      int        `json:"version"`
	PreviousID   string     `json:"previous_id,omitempty"`
	CreatedBy    string     `json:"created_by"`
	CreatedAt    time.Time  `json:"created_at"`
	UpdatedAt    time.Time  `json:"updated_at"`
}

// PackInput creates or replaces the content of a draft. There is no field for a transcript on purpose.
type PackInput struct {
	Title       string    `json:"title"`
	MeetingDate string    `json:"meeting_date"`
	Members     []string  `json:"members"`
	Sections    []Section `json:"sections"`
	OnePager    *OnePager `json:"one_pager"`
}

func packOf(r bizrec.Record) BoardPack {
	var p BoardPack
	_ = r.Decode(&p)
	p.ID, p.Status, p.CreatedBy, p.CreatedAt, p.UpdatedAt = r.ID, r.Status, r.CreatedBy, r.CreatedAt, r.UpdatedAt
	p.NoTranscript = true
	return p
}

func (s *Service) putPack(ctx context.Context, org string, p BoardPack, aud []string) error {
	r := bizrec.Record{ID: p.ID, Kind: bizrec.KindBoardPack, Status: p.Status, Audience: aud, CreatedBy: p.CreatedBy, CreatedAt: p.CreatedAt, UpdatedAt: p.UpdatedAt}
	if err := r.Encode(p); err != nil {
		return err
	}
	return s.Store.Put(ctx, org, r)
}

func (s *Service) cleanPack(in PackInput) ([]Section, *OnePager, int, error) {
	var secs []Section
	for _, sec := range in.Sections {
		if strings.TrimSpace(sec.Title) == "" && strings.TrimSpace(sec.Body) == "" {
			continue
		}
		if len(secs) >= 40 {
			return nil, nil, 0, bizrec.Invalid("too many sections")
		}
		t, err := s.Clean("section title", sec.Title, 160, true)
		if err != nil {
			return nil, nil, 0, err
		}
		b, err := s.Clean("section", sec.Body, 20000, false)
		if err != nil {
			return nil, nil, 0, err
		}
		cs := Section{Title: t, Body: b}
		for _, src := range sec.Sources {
			if strings.TrimSpace(src.File) != "" && len(cs.Sources) < 30 {
				cs.Sources = append(cs.Sources, FigureSource{File: strings.TrimSpace(src.File), Ref: strings.TrimSpace(src.Ref)})
			}
		}
		secs = append(secs, cs)
	}
	var op *OnePager
	unsourced := 0
	if in.OnePager != nil {
		op = &OnePager{}
		fix := func(in []Figure, max int) ([]Figure, error) {
			var out []Figure
			for _, f := range in {
				if strings.TrimSpace(f.Text) == "" {
					continue
				}
				if len(out) >= max {
					return nil, bizrec.Invalid("the one-pager has room for " + fmt.Sprint(max) + " facts, risks and decisions each")
				}
				t, err := s.Clean("figure", f.Text, 400, true)
				if err != nil {
					return nil, err
				}
				nf := Figure{Text: t}
				if f.Source != nil && strings.TrimSpace(f.Source.File) != "" {
					nf.Source = &FigureSource{File: strings.TrimSpace(f.Source.File), Ref: strings.TrimSpace(f.Source.Ref)}
					nf.Traceable = true
				} else {
					unsourced++
				}
				out = append(out, nf)
			}
			return out, nil
		}
		var err error
		if op.Facts, err = fix(in.OnePager.Facts, 3); err != nil {
			return nil, nil, 0, err
		}
		if op.Risks, err = fix(in.OnePager.Risks, 3); err != nil {
			return nil, nil, 0, err
		}
		if op.Decisions, err = fix(in.OnePager.Decisions, 3); err != nil {
			return nil, nil, 0, err
		}
	}
	return secs, op, unsourced, nil
}

func cleanPeople(l []string, exclude string) []string {
	seen := map[string]bool{exclude: true}
	var out []string
	for _, p := range l {
		p = strings.TrimSpace(p)
		if p != "" && !seen[p] {
			seen[p] = true
			out = append(out, p)
		}
	}
	return out
}

// CreatePack creates a board pack as a draft for the secretary: the person who creates it is the secretary, and
// until they release it nobody else reads it, administrators included. Members named here can read it only after the
// release.
func (s *Service) CreatePack(ctx context.Context, org string, a bizrec.Actor, in PackInput, retentionDays int) (BoardPack, error) {
	if a.ID == "" {
		return BoardPack{}, bizrec.Forbidden("sign in to prepare a board pack")
	}
	title, err := s.Clean("title", in.Title, 200, true)
	if err != nil {
		return BoardPack{}, err
	}
	if in.MeetingDate != "" {
		if _, err := time.Parse("2006-01-02", in.MeetingDate); err != nil {
			return BoardPack{}, bizrec.Invalid("dates are YYYY-MM-DD")
		}
	}
	secs, op, unsourced, err := s.cleanPack(in)
	if err != nil {
		return BoardPack{}, err
	}
	if retentionDays <= 0 {
		retentionDays = DraftRetentionDays
	}
	now := s.Clock()
	exp := now.AddDate(0, 0, retentionDays)
	p := BoardPack{ID: bizrec.NewID(), Title: title, MeetingDate: in.MeetingDate, Secretary: a.ID, Members: cleanPeople(in.Members, a.ID), Status: PackDraft, Sections: secs,
		OnePager: op, Unsourced: unsourced, NoTranscript: true, ExpiresAt: &exp, Version: 1, CreatedBy: a.ID, CreatedAt: now, UpdatedAt: now}
	if err := s.putPack(ctx, org, p, []string{a.ID}); err != nil {
		return BoardPack{}, err
	}
	s.Log(ctx, org, a, "boardpack.created", p.ID, map[string]any{"members": len(p.Members)})
	return p, nil
}

// UpdatePack changes the draft (the secretary only; a released pack is not edited: revise it).
func (s *Service) UpdatePack(ctx context.Context, org string, a bizrec.Actor, id string, in PackInput) (BoardPack, error) {
	r, _, err := s.Load(ctx, org, a, bizrec.KindBoardPack, id)
	if err != nil {
		return BoardPack{}, err
	}
	p := packOf(r)
	if p.Secretary != a.ID {
		return BoardPack{}, bizrec.Forbidden("only the secretary edits the pack")
	}
	if p.Status != PackDraft {
		return BoardPack{}, bizrec.Invalid("a released pack is not edited: make a new version")
	}
	secs, op, unsourced, err := s.cleanPack(in)
	if err != nil {
		return BoardPack{}, err
	}
	if t := strings.TrimSpace(in.Title); t != "" {
		if p.Title, err = s.Clean("title", t, 200, true); err != nil {
			return BoardPack{}, err
		}
	}
	if in.MeetingDate != "" {
		if _, err := time.Parse("2006-01-02", in.MeetingDate); err != nil {
			return BoardPack{}, bizrec.Invalid("dates are YYYY-MM-DD")
		}
		p.MeetingDate = in.MeetingDate
	}
	if in.Members != nil {
		p.Members = cleanPeople(in.Members, a.ID)
	}
	p.Sections, p.OnePager, p.Unsourced, p.UpdatedAt = secs, op, unsourced, s.Clock()
	if err := s.putPack(ctx, org, p, r.Audience); err != nil {
		return BoardPack{}, err
	}
	s.Log(ctx, org, a, "boardpack.updated", id, nil)
	return p, nil
}

// ReleasePack is the release step: the secretary opens the pack to the board members named. From then on the named
// people read it; nobody else ever does.
func (s *Service) ReleasePack(ctx context.Context, org string, a bizrec.Actor, id string) (BoardPack, error) {
	r, _, err := s.Load(ctx, org, a, bizrec.KindBoardPack, id)
	if err != nil {
		return BoardPack{}, err
	}
	p := packOf(r)
	if p.Secretary != a.ID {
		return BoardPack{}, bizrec.Forbidden("only the secretary releases the pack")
	}
	if p.Status != PackDraft {
		return BoardPack{}, bizrec.Invalid("the pack is already released")
	}
	if len(p.Members) == 0 {
		return BoardPack{}, bizrec.Invalid("name the board members who will read it before releasing")
	}
	now := s.Clock()
	p.Status, p.ReleasedBy, p.ReleasedAt, p.ExpiresAt, p.UpdatedAt = PackReleased, a.ID, &now, nil, now
	aud := append([]string{a.ID}, p.Members...)
	if err := s.putPack(ctx, org, p, aud); err != nil {
		return BoardPack{}, err
	}
	s.Log(ctx, org, a, "boardpack.released", id, map[string]any{"members": len(p.Members), "unsourced": p.Unsourced})
	return p, nil
}

// RevisePack copies a released pack into a new draft for the secretary (the released one stays as it was).
func (s *Service) RevisePack(ctx context.Context, org string, a bizrec.Actor, id string) (BoardPack, error) {
	r, _, err := s.Load(ctx, org, a, bizrec.KindBoardPack, id)
	if err != nil {
		return BoardPack{}, err
	}
	old := packOf(r)
	if old.Secretary != a.ID || old.Status != PackReleased {
		return BoardPack{}, bizrec.Forbidden("only the secretary revises a released pack")
	}
	now := s.Clock()
	exp := now.AddDate(0, 0, DraftRetentionDays)
	n := old
	n.ID, n.Status, n.Version, n.PreviousID, n.ReleasedBy, n.ReleasedAt, n.ExpiresAt, n.CreatedAt, n.UpdatedAt = bizrec.NewID(), PackDraft, old.Version+1, old.ID, "", nil, &exp, now, now
	if err := s.putPack(ctx, org, n, []string{a.ID}); err != nil {
		return BoardPack{}, err
	}
	s.Log(ctx, org, a, "boardpack.revised", n.ID, map[string]any{"from": old.ID})
	return n, nil
}

// ListPacks returns the packs the person is named in (as secretary or, once released, as member). A pack of
// someone else never appears, not even by title.
func (s *Service) ListPacks(ctx context.Context, org string, a bizrec.Actor) ([]BoardPack, error) {
	rs, _, err := s.ListVisible(ctx, org, a, bizrec.KindBoardPack)
	if err != nil {
		return nil, err
	}
	out := make([]BoardPack, 0, len(rs))
	for _, r := range rs {
		out = append(out, packOf(r))
	}
	return out, nil
}

// GetPack returns one pack; one the person is not named in answers as missing.
func (s *Service) GetPack(ctx context.Context, org string, a bizrec.Actor, id string) (BoardPack, error) {
	r, _, err := s.Load(ctx, org, a, bizrec.KindBoardPack, id)
	if err != nil {
		return BoardPack{}, err
	}
	return packOf(r), nil
}

// PurgeDrafts erases the content of the drafts nobody released whose retention ended. The record stays (who, when,
// that it expired) so the audit trail has no hole; the sections and the one-pager are gone. A legal hold is honored by
// the caller: held(pack) true skips the pack. Returns how many were purged.
func (s *Service) PurgeDrafts(ctx context.Context, org string, held func(p BoardPack) bool) (int, error) {
	all, err := s.Store.List(ctx, org, bizrec.KindBoardPack)
	if err != nil {
		return 0, err
	}
	now := s.Clock()
	n := 0
	for _, r := range all {
		p := packOf(r)
		if p.Status != PackDraft || p.ExpiresAt == nil || now.Before(*p.ExpiresAt) || held != nil && held(p) {
			continue
		}
		p.Status, p.Sections, p.OnePager, p.UpdatedAt = PackExpired, nil, nil, now
		if err := s.putPack(ctx, org, p, r.Audience); err != nil {
			return n, err
		}
		s.Log(ctx, org, bizrec.Actor{ID: "system"}, "boardpack.purged", p.ID, nil)
		n++
	}
	return n, nil
}
