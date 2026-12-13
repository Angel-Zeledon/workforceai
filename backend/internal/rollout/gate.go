package rollout

import (
	"context"
	"time"
)

// GeneralID is the office of the whole company: never gated.
const GeneralID = "general"

const snapTTL = 5 * time.Second

// snap is what the gate needs, cached a few seconds (every chat turn asks).
type snap struct {
	at      time.Time
	enabled bool
	// status of the wave of every assigned department
	status map[string]string
}

func (s *Service) snapshot(ctx context.Context, org string) (*snap, error) {
	if v, ok := s.cache.Load(org); ok {
		if c := v.(*snap); time.Since(c.at) < snapTTL {
			return c, nil
		}
	}
	st, err := s.Store.Load(ctx, org)
	if err != nil {
		return nil, err
	}
	c := &snap{at: time.Now(), status: map[string]string{}}
	byWave := map[string]string{}
	for _, w := range st.Waves {
		byWave[w.ID] = w.Status
		if w.Status != WavePlanned {
			c.enabled = true
		}
	}
	for _, a := range st.Assignments {
		c.status[a.DeptID] = byWave[a.WaveID]
	}
	s.cache.Store(org, c)
	return c, nil
}

// deptState is "" when the department (or the branch above it) is usable, else why not.
func (s *Service) deptState(ctx context.Context, org string, c *snap, dept string) (state string, usable bool) {
	cur := dept
	for guard := 0; cur != "" && guard < 64; guard++ {
		if cur == GeneralID {
			return "", true
		}
		if st, ok := c.status[cur]; ok {
			if st == WaveActive || st == WaveCompleted {
				return "", true
			}
			return WavePlanned, false
		}
		_, parent, ok := s.Tree.Dept(ctx, org, cur)
		if !ok {
			break
		}
		cur = parent
	}
	return "not_included", false
}

func (s *Service) blocked(ctx context.Context, org, dept, state string) error {
	name, _, _ := s.Tree.Dept(ctx, org, dept)
	return &NotInWaveError{Dept: dept, Name: name, State: state}
}

// Check is the gate: whether the person may use the office. office is where the work is asked from ("" = not said).
// It answers nil (open) or a *NotInWaveError. A store failure opens the gate (never lock the company out because the
// plan could not be read) but the failure is returned to the caller's log through ok = false in GateErr.
func (s *Service) Check(ctx context.Context, org, person, office string) error {
	c, err := s.snapshot(ctx, org)
	if err != nil || !c.enabled {
		return nil
	}
	if person != "" && s.Tree.Direction(ctx, org, person) {
		return nil
	}
	if office != "" && office != GeneralID {
		if state, ok := s.deptState(ctx, org, c, office); !ok {
			return s.blocked(ctx, org, office, state)
		}
		return nil
	}
	if person == "" {
		return nil // a schedule, a token of the company or the system: no person, no department
	}
	mine := s.Tree.Offices(ctx, org, person)
	var first, firstState string
	for _, d := range mine {
		if d == GeneralID {
			continue
		}
		state, ok := s.deptState(ctx, org, c, d)
		if ok {
			return nil
		}
		if first == "" {
			first, firstState = d, state
		}
	}
	if first != "" {
		return s.blocked(ctx, org, first, firstState)
	}
	return nil // only in General
}
