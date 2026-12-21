package application_test

import (
	"errors"
	"reflect"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

func TestNormalizeAccess(t *testing.T) {
	for _, bad := range []application.ModelAccessRule{
		{Mode: "list"}, {Mode: "list", Models: []string{"sin-barra"}}, {Mode: "list", Models: []string{"openai/"}},
		{Mode: "list", Models: []string{"/gpt"}}, {Mode: "deny"}, {Mode: "otra"}, {},
	} {
		if _, err := application.NormalizeAccess(bad); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%+v accepted: %v", bad, err)
		}
	}
	got, err := application.NormalizeAccess(application.ModelAccessRule{Mode: " List ", Models: []string{"OpenAI/gpt-4.1", " openai/gpt-4.1 ", "ollama/*"}})
	if err != nil || !reflect.DeepEqual(got, application.ModelAccessRule{Mode: "list", Models: []string{"openai/gpt-4.1", "ollama/*"}}) {
		t.Fatalf("list = %+v %v", got, err)
	}
	got, err = application.NormalizeAccess(application.ModelAccessRule{Mode: "local", Models: []string{"openai/x"}})
	if err != nil || !reflect.DeepEqual(got, application.ModelAccessRule{Mode: "local"}) {
		t.Fatalf("local = %+v %v", got, err)
	}
}

func TestBranchAccessKeepsEveryRuleOfTheBranch(t *testing.T) {
	rules := map[string]application.ModelAccessRule{
		"fin": {Mode: "local"}, "cxp": {Mode: "all"}, "prov": {Mode: "list", Models: []string{"ollama/*"}}, "ventas": {Mode: "list", Models: []string{"openai/*"}},
	}
	got := application.BranchAccess(rules, []string{"prov", "cxp", "fin"})
	want := []application.ModelAccessRule{{Mode: "list", Models: []string{"ollama/*"}}, {Mode: "local"}}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("got %+v want %+v", got, want)
	}
	rules["cxp"] = application.ModelAccessRule{Mode: "local"}
	if got := application.BranchAccess(rules, []string{"cxp", "fin"}); len(got) != 1 {
		t.Fatalf("a repeated rule was kept: %+v", got)
	}
	if got := application.BranchAccess(rules, []string{"rh"}); len(got) != 0 {
		t.Fatalf("no rule expected: %+v", got)
	}
}
