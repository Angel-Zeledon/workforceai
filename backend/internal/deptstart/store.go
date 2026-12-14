package deptstart

import (
	"context"
	"sort"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
)

// PracticeState says whether the department has its sample files installed.
type PracticeState struct {
	Office string    `json:"office"`
	On     bool      `json:"on"`
	Path   string    `json:"path"`
	Files  int       `json:"files"`
	By     string    `json:"by"`
	At     time.Time `json:"at"`
}

// Done is one quick win a person finished.
type Done struct {
	User string    `json:"user"`
	Win  string    `json:"win"`
	At   time.Time `json:"at"`
}

// Champion is a member flagged as the champion of ONE department.
type Champion struct {
	Office string    `json:"office"`
	User   string    `json:"user"`
	By     string    `json:"by"`
	At     time.Time `json:"at"`
}

// Override is what the leader changed of a default criterion of the department.
type Override struct {
	Target      float64    `json:"target"`
	Enabled     bool       `json:"enabled"`
	ManualValue *float64   `json:"manual_value,omitempty"`
	ManualAt    *time.Time `json:"manual_at,omitempty"`
	By          string     `json:"by"`
	At          time.Time  `json:"at"`
}

// Store keeps the data of the package, always scoped to one organization AND one department.
type Store interface {
	Profession(ctx context.Context, org, office string) (string, error) // "" = not set
	Professions(ctx context.Context, org string) (map[string]string, error)
	SetProfession(ctx context.Context, org, office, profession, by string, at time.Time) error

	Practice(ctx context.Context, org, office string) (PracticeState, error)
	SetPractice(ctx context.Context, org string, st PracticeState) error

	DoneOf(ctx context.Context, org, office string) ([]Done, error)
	SetDone(ctx context.Context, org, office, user, win string, done bool, at time.Time) error

	Champions(ctx context.Context, org, office string) ([]Champion, error)
	ChampionOffices(ctx context.Context, org, user string) ([]string, error)
	SetChampion(ctx context.Context, org, office, user, by string, on bool, at time.Time) error

	Overrides(ctx context.Context, org, office string) (map[string]Override, error)
	SetOverride(ctx context.Context, org, office, criterion string, o Override) error
}

// MemStore keeps everything in memory (tests and the demo without Postgres).
type MemStore struct {
	mu    sync.Mutex
	prof  map[string]string // org|office
	prac  map[string]PracticeState
	done  map[string]time.Time // org|office|user|win
	champ map[string]Champion  // org|office|user
	over  map[string]Override  // org|office|criterion
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore {
	return &MemStore{prof: map[string]string{}, prac: map[string]PracticeState{}, done: map[string]time.Time{}, champ: map[string]Champion{}, over: map[string]Override{}}
}

var _ Store = (*MemStore)(nil)

func k(parts ...string) string {
	out := ""
	for i, p := range parts {
		if i > 0 {
			out += "\x00"
		}
		out += p
	}
	return out
}

func (m *MemStore) Profession(_ context.Context, org, office string) (string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.prof[k(org, office)], nil
}

func (m *MemStore) Professions(_ context.Context, org string) (map[string]string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := map[string]string{}
	for key, v := range m.prof {
		var o, off string
		for i := 0; i < len(key); i++ {
			if key[i] == 0 {
				o, off = key[:i], key[i+1:]
				break
			}
		}
		if o == org {
			out[off] = v
		}
	}
	return out, nil
}

func (m *MemStore) SetProfession(_ context.Context, org, office, profession, _ string, _ time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.prof[k(org, office)] = profession
	return nil
}

func (m *MemStore) Practice(_ context.Context, org, office string) (PracticeState, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.prac[k(org, office)], nil
}

func (m *MemStore) SetPractice(_ context.Context, org string, st PracticeState) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.prac[k(org, st.Office)] = st
	return nil
}

func (m *MemStore) DoneOf(_ context.Context, org, office string) ([]Done, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Done
	prefix := k(org, office) + "\x00"
	for key, at := range m.done {
		if len(key) > len(prefix) && key[:len(prefix)] == prefix {
			rest := key[len(prefix):]
			for i := 0; i < len(rest); i++ {
				if rest[i] == 0 {
					out = append(out, Done{User: rest[:i], Win: rest[i+1:], At: at})
					break
				}
			}
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].At.Before(out[j].At) })
	return out, nil
}

func (m *MemStore) SetDone(_ context.Context, org, office, user, win string, done bool, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if done {
		m.done[k(org, office, user, win)] = at
	} else {
		delete(m.done, k(org, office, user, win))
	}
	return nil
}

func (m *MemStore) Champions(_ context.Context, org, office string) ([]Champion, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Champion
	prefix := k(org, office) + "\x00"
	for key, c := range m.champ {
		if len(key) > len(prefix) && key[:len(prefix)] == prefix {
			out = append(out, c)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].User < out[j].User })
	return out, nil
}

func (m *MemStore) ChampionOffices(_ context.Context, org, user string) ([]string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []string
	for key, c := range m.champ {
		if c.User == user && len(key) > len(org) && key[:len(org)+1] == org+"\x00" {
			out = append(out, c.Office)
		}
	}
	sort.Strings(out)
	return out, nil
}

func (m *MemStore) SetChampion(_ context.Context, org, office, user, by string, on bool, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if on {
		m.champ[k(org, office, user)] = Champion{Office: office, User: user, By: by, At: at}
	} else {
		delete(m.champ, k(org, office, user))
	}
	return nil
}

func (m *MemStore) Overrides(_ context.Context, org, office string) (map[string]Override, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := map[string]Override{}
	prefix := k(org, office) + "\x00"
	for key, o := range m.over {
		if len(key) > len(prefix) && key[:len(prefix)] == prefix {
			out[key[len(prefix):]] = o
		}
	}
	return out, nil
}

func (m *MemStore) SetOverride(_ context.Context, org, office, criterion string, o Override) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.over[k(org, office, criterion)] = o
	return nil
}

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore implements Store on Postgres (migration 1460).
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

func (s *PgStore) tx(ctx context.Context, org string, fn func(tx pgx.Tx) error) error {
	return s.DB.WithOrgTx(ctx, org, fn)
}

func (s *PgStore) Profession(ctx context.Context, org, office string) (string, error) {
	var p string
	err := s.tx(ctx, org, func(tx pgx.Tx) error {
		e := tx.QueryRow(ctx, `SELECT profession FROM dept_profiles WHERE org_id=$1 AND office_id=$2`, org, office).Scan(&p)
		if e == pgx.ErrNoRows {
			return nil
		}
		return e
	})
	return p, err
}

func (s *PgStore) Professions(ctx context.Context, org string) (map[string]string, error) {
	out := map[string]string{}
	err := s.tx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT office_id, profession FROM dept_profiles WHERE org_id=$1`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var o, p string
			if err := rows.Scan(&o, &p); err != nil {
				return err
			}
			out[o] = p
		}
		return rows.Err()
	})
	return out, err
}

func (s *PgStore) SetProfession(ctx context.Context, org, office, profession, by string, at time.Time) error {
	return s.tx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO dept_profiles (org_id, office_id, profession, set_by, set_at) VALUES ($1,$2,$3,$4,$5)
			ON CONFLICT (org_id, office_id) DO UPDATE SET profession=EXCLUDED.profession, set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`, org, office, profession, by, at)
		return err
	})
}

func (s *PgStore) Practice(ctx context.Context, org, office string) (PracticeState, error) {
	st := PracticeState{Office: office}
	err := s.tx(ctx, org, func(tx pgx.Tx) error {
		e := tx.QueryRow(ctx, `SELECT enabled, path, files, set_by, set_at FROM dept_practice WHERE org_id=$1 AND office_id=$2`, org, office).Scan(&st.On, &st.Path, &st.Files, &st.By, &st.At)
		if e == pgx.ErrNoRows {
			return nil
		}
		return e
	})
	return st, err
}

func (s *PgStore) SetPractice(ctx context.Context, org string, st PracticeState) error {
	return s.tx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO dept_practice (org_id, office_id, enabled, path, files, set_by, set_at) VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, office_id) DO UPDATE SET enabled=EXCLUDED.enabled, path=EXCLUDED.path, files=EXCLUDED.files, set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`,
			org, st.Office, st.On, st.Path, st.Files, st.By, st.At)
		return err
	})
}

func (s *PgStore) DoneOf(ctx context.Context, org, office string) ([]Done, error) {
	var out []Done
	err := s.tx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT user_id, win_id, done_at FROM dept_week_one WHERE org_id=$1 AND office_id=$2 ORDER BY done_at`, org, office)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var d Done
			if err := rows.Scan(&d.User, &d.Win, &d.At); err != nil {
				return err
			}
			out = append(out, d)
		}
		return rows.Err()
	})
	return out, err
}

func (s *PgStore) SetDone(ctx context.Context, org, office, user, win string, done bool, at time.Time) error {
	return s.tx(ctx, org, func(tx pgx.Tx) error {
		if !done {
			_, err := tx.Exec(ctx, `DELETE FROM dept_week_one WHERE org_id=$1 AND office_id=$2 AND user_id=$3 AND win_id=$4`, org, office, user, win)
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO dept_week_one (org_id, office_id, user_id, win_id, done_at) VALUES ($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING`, org, office, user, win, at)
		return err
	})
}

func (s *PgStore) Champions(ctx context.Context, org, office string) ([]Champion, error) {
	var out []Champion
	err := s.tx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT office_id, user_id, set_by, set_at FROM dept_champions WHERE org_id=$1 AND office_id=$2 ORDER BY user_id`, org, office)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var c Champion
			if err := rows.Scan(&c.Office, &c.User, &c.By, &c.At); err != nil {
				return err
			}
			out = append(out, c)
		}
		return rows.Err()
	})
	return out, err
}

func (s *PgStore) ChampionOffices(ctx context.Context, org, user string) ([]string, error) {
	var out []string
	err := s.tx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT office_id FROM dept_champions WHERE org_id=$1 AND user_id=$2 ORDER BY office_id`, org, user)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var o string
			if err := rows.Scan(&o); err != nil {
				return err
			}
			out = append(out, o)
		}
		return rows.Err()
	})
	return out, err
}

func (s *PgStore) SetChampion(ctx context.Context, org, office, user, by string, on bool, at time.Time) error {
	return s.tx(ctx, org, func(tx pgx.Tx) error {
		if !on {
			_, err := tx.Exec(ctx, `DELETE FROM dept_champions WHERE org_id=$1 AND office_id=$2 AND user_id=$3`, org, office, user)
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO dept_champions (org_id, office_id, user_id, set_by, set_at) VALUES ($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING`, org, office, user, by, at)
		return err
	})
}

func (s *PgStore) Overrides(ctx context.Context, org, office string) (map[string]Override, error) {
	out := map[string]Override{}
	err := s.tx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT criterion_id, target, enabled, manual_value, manual_at, set_by, set_at FROM dept_success WHERE org_id=$1 AND office_id=$2`, org, office)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var id string
			var o Override
			if err := rows.Scan(&id, &o.Target, &o.Enabled, &o.ManualValue, &o.ManualAt, &o.By, &o.At); err != nil {
				return err
			}
			out[id] = o
		}
		return rows.Err()
	})
	return out, err
}

func (s *PgStore) SetOverride(ctx context.Context, org, office, criterion string, o Override) error {
	return s.tx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO dept_success (org_id, office_id, criterion_id, target, enabled, manual_value, manual_at, set_by, set_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
			ON CONFLICT (org_id, office_id, criterion_id) DO UPDATE SET target=EXCLUDED.target, enabled=EXCLUDED.enabled, manual_value=EXCLUDED.manual_value,
				manual_at=EXCLUDED.manual_at, set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`,
			org, office, criterion, o.Target, o.Enabled, o.ManualValue, o.ManualAt, o.By, o.At)
		return err
	})
}
