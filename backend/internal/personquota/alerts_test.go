package personquota

import (
	"context"
	"testing"
)

func TestQuotaAlertThresholds(t *testing.T) {
	s := &Service{Store: NewMemStore()}
	ctx := context.Background()
	if err := s.SetConfig(ctx, "o", Config{DefaultUSD: 100, AlertPcts: []int{100, 50, 50, 90}}); err != nil {
		t.Fatal(err)
	}
	sn, _ := s.Load(ctx, "o")
	if got := sn.Cfg.AlertPcts; len(got) != 3 || got[0] != 50 || got[2] != 100 {
		t.Fatalf("sorted and without duplicates: %v", got)
	}
	for spent, want := range map[float64]string{40: StateOK, 55: StateNear, 99: StateNear, 100: StateOver} {
		if st := sn.StatusOf("p", spent); st.State != want {
			t.Errorf("spent %v: %s want %s", spent, st.State, want)
		}
	}
	if st := sn.StatusOf("p", 95); st.ReachedPct != 90 {
		t.Errorf("reached: %+v", st)
	}
	// nobody configured it: 80 % as always
	if err := s.SetConfig(ctx, "o", Config{DefaultUSD: 100}); err != nil {
		t.Fatal(err)
	}
	sn, _ = s.Load(ctx, "o")
	if sn.StatusOf("p", 79).State != StateOK || sn.StatusOf("p", 80).State != StateNear {
		t.Fatal("the default notice is at 80 %")
	}
	for _, bad := range [][]int{{0}, {500}, {1, 2, 3, 4, 5, 6, 7, 8, 9}} {
		if err := s.SetConfig(ctx, "o", Config{DefaultUSD: 100, AlertPcts: bad}); err == nil {
			t.Errorf("%v must be rejected", bad)
		}
	}
}
