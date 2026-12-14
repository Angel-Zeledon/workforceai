package hrlegal

import "testing"

func TestOnlyDirectionNamesWhoSeesTheBands(t *testing.T) {
	s, _, audits := hrSvc(t)
	if _, err := s.SetHRConfidential(ctx, org, leader, []string{"x"}); err == nil {
		t.Fatal("a department leader changed who sees the bands")
	}
	if _, err := s.SetHRConfidential(ctx, org, platform, []string{"x"}); err == nil {
		t.Fatal("the platform administrator changed who sees the bands")
	}
	if _, err := s.SetHRConfidential(ctx, org, business, []string{"hrc", "hr2", "hr2", " "}); err != nil {
		t.Fatal(err)
	}
	st, _ := s.Settings(ctx, org)
	if len(st.HRConfidential) != 2 || st.PayrollOwners[0] != "pay1" {
		t.Fatalf("%+v", st)
	}
	if _, err := s.SaveBand(ctx, org, Actor{ID: "hr2"}, goodBand()); err != nil {
		t.Fatal(err)
	}
	found := false
	for _, a := range *audits {
		if a.action == "hrlegal.hr_confidential" && a.d["added"] == 1 && a.d["total"] == 2 {
			found = true
		}
	}
	if !found {
		t.Fatalf("not audited: %+v", *audits)
	}
}
