package capkits

import (
	"errors"
	"fmt"
)

// Modes of a rule.
const (
	// ModeForbid locks the item off for the scope and everything below it: nothing below can turn it on, and the
	// strictest lock above always wins.
	ModeForbid = "forbid"
	// ModeOff turns the item off by default for the scope and below; a scope below may turn it on again unless it is locked.
	ModeOff = "off"
	// ModeOn turns an item on again that a scope above turned off (never one that is locked).
	ModeOn = "on"
)

// ValidMode reports whether m is a mode of a rule.
func ValidMode(m string) bool { return m == ModeForbid || m == ModeOff || m == ModeOn }

// Rule is one choice about one item.
type Rule struct {
	Ref    Ref    `json:"ref"`
	Mode   string `json:"mode"`
	Reason string `json:"reason,omitempty"`
}

// Layer is the rules of one scope: "company", "office:<id>" (a department of the tree) or "agent". Layers are applied
// from the top (company) to the agent.
type Layer struct {
	Scope string `json:"scope"`
	Name  string `json:"name,omitempty"`
	Rules []Rule `json:"rules"`
}

// State is where one item stands for one agent after every layer.
type State struct {
	Ref       Ref    `json:"ref"`
	Enabled   bool   `json:"enabled"`
	Forbidden bool   `json:"forbidden"`
	By        string `json:"by,omitempty"` // the scope that decided the state ("" = nobody: the default)
	ByName    string `json:"by_name,omitempty"`
	Reason    string `json:"reason,omitempty"`
}

// ErrLocked is a choice that goes against a lock of a scope above.
type ErrLocked struct {
	Ref Ref
	By  string
}

func (e *ErrLocked) Error() string {
	return fmt.Sprintf("capkits: %s is locked by %s", e.Ref.Key(), e.By)
}

// ErrInvalid is a choice that makes no sense (unknown kind, mode or item).
var ErrInvalid = errors.New("capkits: invalid choice")

// Resolve computes the state of each item for an agent: everything is on by default, a rule can turn it off or lock
// it, and a lock of any scope above is final (a rule below that turns a locked item on is ignored, so a rule written
// before the lock, or around a check, never opens it). Resolve only ever REMOVES: the items it returns as enabled are
// exactly the ones nothing has taken away; it grants nothing the agent did not already have.
func Resolve(items []Ref, layers []Layer) []State {
	out := make([]State, 0, len(items))
	for _, it := range items {
		st := State{Ref: it, Enabled: true}
		for _, l := range layers {
			for _, r := range l.Rules {
				if r.Ref != it {
					continue
				}
				switch r.Mode {
				case ModeForbid:
					if !st.Forbidden {
						st.Forbidden, st.By, st.ByName, st.Reason = true, l.Scope, l.Name, r.Reason
					}
					st.Enabled = false
				case ModeOff:
					if !st.Forbidden {
						st.Enabled, st.By, st.ByName, st.Reason = false, l.Scope, l.Name, r.Reason
					}
				case ModeOn:
					if !st.Forbidden {
						st.Enabled, st.By, st.ByName, st.Reason = true, l.Scope, l.Name, r.Reason
					}
				}
			}
		}
		out = append(out, st)
	}
	return out
}

// Locked returns the scope that locks ref in the layers above ("" when nobody does).
func Locked(above []Layer, ref Ref) (scope string, name string, reason string) {
	for _, l := range above {
		for _, r := range l.Rules {
			if r.Ref == ref && r.Mode == ModeForbid {
				return l.Scope, l.Name, r.Reason
			}
		}
	}
	return "", "", ""
}

// CheckChange validates a rule a scope wants to write, given the layers above it. A lock above can never be lifted or
// bypassed from below: only a stricter rule (another lock) is accepted for a locked item.
func CheckChange(above []Layer, r Rule) error {
	if !r.Ref.Valid() || !ValidMode(r.Mode) {
		return ErrInvalid
	}
	if by, _, _ := Locked(above, r.Ref); by != "" && r.Mode != ModeForbid {
		return &ErrLocked{Ref: r.Ref, By: by}
	}
	return nil
}

// Disabled returns the keys of the items that are not enabled (what the runtime must take away from the agent), each
// with the scope that decided it.
func Disabled(states []State) map[string]string {
	m := map[string]string{}
	for _, s := range states {
		if !s.Enabled {
			m[s.Ref.Key()] = s.By
		}
	}
	return m
}
