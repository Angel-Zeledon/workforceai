package approvalsla

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/domain"
)

type tree map[string]string // dept -> parent

func (t tree) Chain(_ context.Context, _, d string) []string {
	var out []string
	for guard := 0; d != "" && guard < 64; guard++ {
		out = append(out, d)
		d = t[d]
	}
	return out
}
func (t tree) Exists(_ context.Context, _, d string) bool { _, ok := t[d]; return ok }

func TestStrictestPlazoWinsDownTheTree(t *testing.T) {
	s := &Service{Store: NewMem(), Tree: tree{"fin": "", "ap": "fin", "prov": "ap", "ven": ""}}
	ctx := context.Background()
	if l, r := s.Effective(ctx, "o", "prov"); l != 0 || r != 0 {
		t.Fatalf("nothing set: %d %d", l, r)
	}
	for _, c := range []Config{{LevelHours: 24, RemindHours: 12}, {DeptID: "fin", LevelHours: 8, RemindHours: 4}, {DeptID: "prov", LevelHours: 16}} {
		if err := s.Set(ctx, "o", c, "boss"); err != nil {
			t.Fatal(err)
		}
	}
	for dept, want := range map[string][2]int{"prov": {8, 4}, "ap": {8, 4}, "fin": {8, 4}, "ven": {24, 12}, "": {24, 12}} {
		if l, r := s.Effective(ctx, "o", dept); l != want[0] || r != want[1] {
			t.Errorf("%q: %d/%d, want %v", dept, l, r, want)
		}
	}
	// a sub-department cannot loosen what is above it
	if l, _ := s.Effective(ctx, "o", "prov"); l != 8 {
		t.Fatalf("a looser plazo below must not win: %d", l)
	}
	// another organization sees nothing
	if l, _ := s.Effective(ctx, "other", "prov"); l != 0 {
		t.Fatal("tenant leak")
	}
}

func TestPlazoValidation(t *testing.T) {
	s := &Service{Store: NewMem(), Tree: tree{"ven": ""}}
	ctx := context.Background()
	for name, c := range map[string]Config{
		"zero":                 {LevelHours: 0},
		"huge":                 {LevelHours: 721},
		"negative reminder":    {LevelHours: 8, RemindHours: -1},
		"reminder after plazo": {LevelHours: 8, RemindHours: 8},
	} {
		if err := s.Set(ctx, "o", c, "boss"); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	if err := s.Set(ctx, "o", Config{DeptID: "nope", LevelHours: 8}, "boss"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown department: %v", err)
	}
	if err := s.Set(ctx, "o", Config{DeptID: "ven", LevelHours: 8}, "boss"); err != nil {
		t.Fatal(err)
	}
	if err := s.Clear(ctx, "o", "ven", "boss"); err != nil {
		t.Fatal(err)
	}
	if l, _ := s.Effective(ctx, "o", "ven"); l != 0 {
		t.Fatal("cleared")
	}
}

func TestACycleInTheTreeCannotHangTheLookup(t *testing.T) {
	s := &Service{Store: NewMem(), Tree: tree{"a": "b", "b": "a"}}
	ctx := context.Background()
	_ = s.Set(ctx, "o", Config{DeptID: "a", LevelHours: 8}, "boss")
	if l, _ := s.Effective(ctx, "o", "b"); l != 8 {
		t.Fatalf("%d", l)
	}
}
